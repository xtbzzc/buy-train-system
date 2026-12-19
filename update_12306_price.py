# -*- coding: utf-8 -*-
"""从 12306 票价查询接口抓取各 OD 的票价，回写 train_seats / trip_seats 的 price 字段。

用法：
    python update_12306_price.py --limit 40          # 只抓前 40 个 OD（试跑）
    python update_12306_price.py                    # 全量抓取并写库
    python update_12306_price.py --apply            # 抓取后真正写库（默认只抓不写）
    python update_12306_price.py --apply --from-cache   # 用本地缓存直接写库（不重复爬）

设计要点：
  * 价格字段（swz/zy/ze/yz/yw/rw_price）为“元×10”的整数，除以 10 得到元；
  * 只接受 from/to 电报码与请求完全一致的行，避免把经停段票价当成全程票价；
  * 车次按 station_train_code 与库里 train_no 精确匹配，不做模糊匹配，避免错价；
  * 请求结果落地到 .cache/price_cache.jsonl，可断点续爬、可重复写库。
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import threading
import time

import pymysql
import requests

from config import DB_CONFIG

BASE = "https://kyfw.12306.cn/otn/leftTicketPrice/queryAllPublicPrice"
INIT = "https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
import datetime as _dt
# 票价随浮动定价按日变化。注意：查询「当天」时绝大多数车次已发车，接口会返回
# 空列表（status 仍为 true），所以默认取 T+2（仍在 15 天预售期内），可用 PRICE_DATE 覆盖。
DATE = os.environ.get("PRICE_DATE") or (_dt.date.today() + _dt.timedelta(days=2)).isoformat()
CACHE_DIR = ".cache"
CACHE = os.path.join(CACHE_DIR, "price_cache_%s.jsonl" % DATE)

# 12306 字段 -> 本系统 seat_type
# 注意：queryAllPublicPrice 只返回 swz/zy/ze 三个标量价格字段，
# 普速车的 硬座/硬卧/软卧 价格只存在于 infoAll_list 里（形如 `1001950000`，
# 首字符为席别码、中间 5 位是「角」为单位的票价）。历史上只读 FIELD_MAP
# 会让绿皮车票价全部落空，必须配合 parse_info_all 一起用。
FIELD_MAP = {
    "swz_price": "business",     # 商务座
    "zy_price": "first",         # 一等座
    "ze_price": "second",        # 二等座
}

# infoAll_list 席别码 -> 本系统 seat_type
SEAT_CODE = {
    "9": "business",      # 商务座
    "M": "first",         # 一等座
    "O": "second",        # 二等座
    "1": "hard_seat",     # 硬座
    "3": "hard_sleeper",  # 硬卧（上/中/下 三档）
    "4": "soft_sleeper",  # 软卧（上/下 两档）
}
BERTH_DOWN = "0001"       # 卧铺取「下铺」，与库内既有口径一致


def parse_info_all(info_all):
    """`9278200000#O007950000` -> {"business": 2782.0, "second": 795.0}"""
    best = {}
    for chunk in (info_all or "").split("#"):
        chunk = chunk.strip()
        if len(chunk) < 6:
            continue
        code, digits, tail = chunk[0], chunk[1:6], chunk[6:10]
        seat = SEAT_CODE.get(code)
        if not seat or not digits.isdigit():
            continue
        price = int(digits) / 10.0
        if price <= 0:
            continue
        # 卧铺优先取下次铺；非卧铺或没有下铺时取最高价
        rank = 0 if (tail == BERTH_DOWN or
                     seat not in ("hard_sleeper", "soft_sleeper")) else 1
        prev = best.get(seat)
        if prev is None or rank < prev[0] or (rank == prev[0] and price > prev[1]):
            best[seat] = (rank, price)
    return {k: round(v[1], 2) for k, v in best.items()}

_print_lock = threading.Lock()


def log(msg):
    with _print_lock:
        print(msg, flush=True)


def make_session():
    s = requests.Session()
    s.headers.update({
        "User-Agent": UA,
        "Referer": INIT,
        "Accept": "*/*",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    try:
        s.get(INIT, timeout=20)
    except Exception:
        pass
    return s


def parse_rows(rows, fcode, tcode):
    """返回 {train_no: {seat_type: 价格元, '_time': 出发时间, '_lishi': 历时}}"""
    out = {}
    for row in rows:
        dto = row.get("queryLeftNewDTO") or {}
        if dto.get("from_station_telecode") != fcode or dto.get("to_station_telecode") != tcode:
            continue
        code = (dto.get("station_train_code") or "").strip()
        if not code:
            continue
        prices = parse_info_all(dto.get("infoAll_list", ""))
        # 极少数车次没有 infoAll_list，退回标量字段
        for field, seat in FIELD_MAP.items():
            raw = dto.get(field)
            if not raw or seat in prices:
                continue
            try:
                yuan = int(str(raw).strip()) / 10.0
            except ValueError:
                continue
            if yuan > 0:
                prices[seat] = round(yuan, 2)
        if prices:
            out[code] = {"prices": prices, "time": dto.get("start_time"), "lishi": dto.get("lishi")}
    return out


def query(sess, fcode, tcode, retries=3):
    params = {
        "leftTicketDTO.train_date": DATE,
        "leftTicketDTO.from_station": fcode,
        "leftTicketDTO.to_station": tcode,
        "purpose_codes": "ADULT",
    }
    for attempt in range(retries):
        try:
            r = sess.get(BASE, params=params, timeout=25)
            if r.status_code != 200:
                time.sleep(1.5 + attempt * 2)
                continue
            data = r.json()
            if not data.get("status"):
                time.sleep(1.5 + attempt * 2)
                continue
            return parse_rows(data.get("data") or [], fcode, tcode)
        except Exception:
            time.sleep(1.5 + attempt * 2)
    return None


def load_station_codes(cur):
    """站名/电报码映射；库内 code 为空时用 12306 站名表补齐"""
    cur.execute("SELECT id, name, code FROM stations")
    rows = cur.fetchall()
    by_id = {}
    name2code = {}
    for r in rows:
        code = (r["code"] or "").strip()
        by_id[r["id"]] = code
        if code:
            name2code[r["name"]] = code
    missing = [r["name"] for r in rows if not (r["code"] or "").strip()]
    if missing:
        local = os.path.join(CACHE_DIR, "station_name.js")
        if not os.path.exists(local):
            os.makedirs(CACHE_DIR, exist_ok=True)
            sess = make_session()
            js = sess.get("https://kyfw.12306.cn/otn/resources/js/framework/station_name.js",
                          timeout=25).text
            open(local, "w", encoding="utf-8").write(js)
        js = open(local, encoding="utf-8").read()
        for item in js.split("@")[1:]:
            parts = item.split("|")
            if len(parts) >= 5:
                name, code = parts[1], parts[2]
                name2code.setdefault(name, code)
        filled = 0
        cur.execute("SELECT id, name, code FROM stations")
        for r in cur.fetchall():
            if not (r["code"] or "").strip():
                c = name2code.get(r["name"], "")
                if c:
                    by_id[r["id"]] = c
                    filled += 1
        log("站名表补齐电报码 %d 个（仅在内存使用，不改 stations 表）" % filled)
    return by_id


def load_ods(conn):
    with conn.cursor() as cur:
        code_by_id = load_station_codes(cur)
        cur.execute(
            "SELECT from_station_id f, to_station_id t, COUNT(*) n FROM trains "
            "GROUP BY 1,2 ORDER BY n DESC")
        ods = []
        skipped = 0
        for r in cur.fetchall():
            fc = code_by_id.get(r["f"], "")
            tc = code_by_id.get(r["t"], "")
            if not fc or not tc or fc == tc:
                skipped += 1
                continue
            ods.append((fc, tc, r["n"]))
        log("OD 总数 %d，缺电报码跳过 %d" % (len(ods), skipped))
        return ods


def load_cache():
    done = {}
    if os.path.exists(CACHE):
        with open(CACHE, encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                done[(rec["f"], rec["t"])] = rec["data"]
    return done


def append_cache(f, t, data):
    with open(CACHE, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"f": f, "t": t, "data": data, "date": DATE}, ensure_ascii=False) + "\n")


def crawl(ods, workers=4, delay=0.35):
    os.makedirs(CACHE_DIR, exist_ok=True)
    cached = load_cache()
    todo = [o for o in ods if (o[0], o[1]) not in cached]
    log("缓存已有 %d 个 OD，本次待抓 %d 个" % (len(cached), len(todo)))
    if not todo:
        return cached

    lock = threading.Lock()
    stats = {"ok": 0, "empty": 0, "fail": 0}
    idx = [0]
    t0 = time.time()

    def worker(wid):
        sess = make_session()
        fails_in_row = 0
        while True:
            with lock:
                if idx[0] >= len(todo):
                    return
                f, t, _n = todo[idx[0]]
                idx[0] += 1
                pos = idx[0]
            data = query(sess, f, t)
            if data is None:
                stats["fail"] += 1
                fails_in_row += 1
                if fails_in_row >= 5:
                    log("连续失败，重建会话并休眠 30s")
                    time.sleep(30)
                    sess = make_session()
                    fails_in_row = 0
                continue
            fails_in_row = 0
            if not data:
                stats["empty"] += 1
            else:
                stats["ok"] += 1
            append_cache(f, t, data)
            with lock:
                cached[(f, t)] = data
            if pos % 200 == 0:
                rate = pos / max(1, time.time() - t0)
                log("进度 %d/%d  成功 %d 空 %d 失败 %d  速度 %.1f/s"
                    % (pos, len(todo), stats["ok"], stats["empty"], stats["fail"], rate))
            time.sleep(delay + random.random() * 0.15)

    threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(workers)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    log("抓取完成：成功 %d，空 %d，失败 %d，耗时 %.1f 分钟"
        % (stats["ok"], stats["empty"], stats["fail"], (time.time() - t0) / 60))
    return cached


def apply_prices(conn, cached):
    """按“车次号 + 起终电报码”回写 train_seats 与 trip_seats 的 price

    关键：必须校验缓存记录所属 OD 与车次自身起终站一致，
    否则同一车次号在不同 OD 上的区间票价会互相覆盖，造成价格错乱。
    """
    with conn.cursor() as cur:
        code_by_id = load_station_codes(cur)
        cur.execute("SELECT id, train_no, from_station_id, to_station_id FROM trains")
        trains = cur.fetchall()
        train_by_od_code = {}
        for r in trains:
            f = code_by_id.get(r["from_station_id"], "")
            t = code_by_id.get(r["to_station_id"], "")
            if f and t:
                train_by_od_code[(f, t, r["train_no"].strip())] = r["id"]
        cur.execute("SELECT train_id, seat_type, price FROM train_seats")
        seat_rows = cur.fetchall()

    updates = []      # (train_id, seat_type, new_price)
    matched_train = set()
    for (f, t), data in cached.items():
        for code, info in (data or {}).items():
            tid = train_by_od_code.get((f, t, code.strip()))
            if not tid:
                continue
            matched_train.add(tid)
            for seat, price in info["prices"].items():
                updates.append((tid, seat, price))

    seat_map = {(r["train_id"], r["seat_type"]): r for r in seat_rows}
    real = []
    for tid, seat, price in updates:
        row = seat_map.get((tid, seat))
        if row is None:
            continue
        if abs(float(row["price"]) - price) >= 0.01:
            real.append((tid, seat, price, float(row["price"])))

    log("匹配车次 %d 个，票价可更新 %d 条（原价相同跳过 %d）"
        % (len(matched_train), len(real), len(updates) - len(real)))
    if not real:
        return 0, 0

    with conn.cursor() as cur:
        cur.executemany("UPDATE train_seats SET price=%s WHERE train_id=%s AND seat_type=%s",
                        [(p, tid, st) for tid, st, p, _o in real])
        conn.commit()
        # 用 train_seats 的最新价同步全部开行日期的库存价
        cur.execute(
            "UPDATE trip_seats ts "
            "JOIN trips tr ON tr.id = ts.trip_id "
            "JOIN train_seats cs ON cs.train_id = tr.train_id AND cs.seat_type = ts.seat_type "
            "SET ts.price = cs.price "
            "WHERE ts.price <> cs.price")
        synced = cur.rowcount
        conn.commit()
        return len(real), synced


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="只抓前 N 个 OD")
    ap.add_argument("--apply", action="store_true", help="写入数据库")
    ap.add_argument("--from-cache", action="store_true", help="不重新爬，直接用缓存写库")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--delay", type=float, default=0.35)
    args = ap.parse_args()

    conn = pymysql.connect(cursorclass=pymysql.cursors.DictCursor, autocommit=False, **DB_CONFIG)
    try:
        if args.from_cache:
            cached = load_cache()
        else:
            ods = load_ods(conn)
            if args.limit:
                ods = ods[:args.limit]
            cached = crawl(ods, workers=args.workers, delay=args.delay)
        if args.apply:
            n, rows = apply_prices(conn, cached)
            log("写库完成：train_seats 更新 %d 条，trip_seats 更新 %d 行" % (n, rows))
        else:
            log("未写库（加 --apply 才会修改数据库）")
    finally:
        conn.close()


if __name__ == "__main__":
    main()

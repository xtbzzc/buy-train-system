# -*- coding: utf-8 -*-
"""按 12306 余票查询接口(queryG)抓“执行票价”，并回写数据库

为什么换接口：queryAllPublicPrice 返回的是**公布票价**（无折扣），
而 12306 页面上展示的是**执行票价**（含浮动折扣）。两者差 10%~20%，
例如 武汉→黄冈东 G3271 商务座：公布价 94 元，页面执行价 78 元。

queryG 每行是 '|' 分隔的长字符串，票价藏在形如
`9007800009M004200020O002600021` 的字段里：
每 10 位一组 = 席别代码(1) + 票价整元(4) + 余票数(5)。

用法：
    python crawl_exec_price.py              # 全量抓取（断点续爬）
    python crawl_exec_price.py --limit 200  # 试跑
    python crawl_exec_price.py --apply      # 只把缓存写库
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

DATE = os.environ.get("PRICE_DATE") or time.strftime("%Y-%m-%d")
CACHE_DIR = ".cache"
CACHE = os.path.join(CACHE_DIR, "price_exec_%s.jsonl" % DATE)

QUERY = "https://kyfw.12306.cn/otn/leftTicket/queryG"
INIT = "https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

# 12306 席别代码 -> 本系统席别
SEAT_CODE = {
    "9": "business",       # 商务座
    "P": "first",         # 特等座（归入一等）
    "M": "first",         # 一等座
    "O": "second",        # 二等座
    "1": "hard_seat",     # 硬座
    "2": "hard_seat",     # 软座（本系统无独立软座，并入硬座）
    "3": "hard_sleeper",  # 硬卧上
    "4": "hard_sleeper",  # 硬卧中
    "5": "hard_sleeper",  # 硬卧下
    "6": "soft_sleeper",  # 软卧
    "W": "no_seat",       # 无座
}
PRICE_FIELD = re.compile(r'^((?:[0-9A-Za-z]\d{9}){2,})$')


def parse_prices(runs):
    out = {}
    for i in range(0, len(runs), 10):
        chunk = runs[i:i + 10]
        code = chunk[0].upper()
        try:
            price = int(chunk[1:5])
            _left = int(chunk[5:10])
        except ValueError:
            continue
        seat = SEAT_CODE.get(code)
        if not seat or price <= 0:
            continue
        out.setdefault(seat, float(price))
    if "second" not in out and "no_seat" in out:
        out["second"] = out.pop("no_seat")
    else:
        out.pop("no_seat", None)
    return out


def parse_rows(rows, fcode, tcode):
    """rows: queryG 的 result 字符串列表 -> {车次: {席别: 票价}}"""
    out = {}
    for raw in rows:
        if not isinstance(raw, str):
            continue
        f = raw.split("|")
        if len(f) < 12:
            continue
        if f[6] != fcode or f[7] != tcode:
            continue
        code = f[3].strip()
        if not code:
            continue
        prices = None
        for field in f:
            if not field or len(field) % 10 or len(field) < 20:
                continue
            if PRICE_FIELD.match(field):
                prices = parse_prices(field)
                if prices:
                    break
        if prices:
            out[code] = {"prices": prices}
    return out


class Session:
    def __init__(self):
        self.s = None
        self.lock = threading.Lock()
        self.build()

    def build(self):
        s = requests.Session()
        s.headers.update({"User-Agent": UA, "Referer": INIT,
                          "Accept": "application/json, text/javascript, */*; q=0.01"})
        try:
            s.get(INIT, timeout=20)
        except Exception:
            pass
        with self.lock:
            self.s = s

    def query(self, f, t, timeout=25, tries=4):
        params = {"leftTicketDTO.train_date": DATE,
                  "leftTicketDTO.from_station": f,
                  "leftTicketDTO.to_station": t,
                  "purpose_codes": "ADULT"}
        empty = 0
        for attempt in range(tries):
            try:
                with self.lock:
                    s = self.s
                r = s.get(QUERY, params=params, timeout=timeout)
                if r.status_code != 200:
                    raise RuntimeError("http %s" % r.status_code)
                payload = r.json()
                if not payload.get("status"):
                    raise RuntimeError("status false")
                data = (payload.get("data") or {}).get("result")
                if data is None:
                    raise RuntimeError("no result")
                if not data:
                    # 12306 偶尔对同一请求先返回空，隔一两秒再查才有数据
                    empty += 1
                    if empty >= 2:
                        return data
                    time.sleep(1.0 + random.random())
                    continue
                return data
            except Exception:
                if attempt == tries - 1:
                    return None
                time.sleep(0.8 + attempt * 1.0)
                self.build()
        return None


def db_conn():
    return pymysql.connect(cursorclass=pymysql.cursors.DictCursor, **DB_CONFIG)


def station_codes(cur):
    cur.execute("SELECT id, name, code FROM stations")
    by_id = {}
    name2code = {}
    for r in cur.fetchall():
        by_id[r["id"]] = (r["code"] or "").strip()
        if (r["code"] or "").strip():
            name2code[r["name"]] = r["code"].strip()
    if any(not v for v in by_id.values()):
        path = os.path.join(CACHE_DIR, "station_name.js")
        try:
            if os.path.exists(path):
                js = open(path, encoding="utf-8").read()
                for item in js.split("@")[1:]:
                    parts = item.split("|")
                    if len(parts) >= 3:
                        name2code.setdefault(parts[1], parts[2])
                cur.execute("SELECT id, name FROM stations WHERE code IS NULL OR code=''")
                for r in cur.fetchall():
                    if r["name"] in name2code:
                        by_id[r["id"]] = name2code[r["name"]]
        except Exception:
            pass
    return by_id


def load_ods(top=None):
    conn = db_conn()
    cur = conn.cursor()
    code_by_id = station_codes(cur)
    cur.execute("SELECT DISTINCT from_station_id f, to_station_id t FROM trains")
    pairs = []
    for r in cur.fetchall():
        f = code_by_id.get(r["f"], "")
        t = code_by_id.get(r["t"], "")
        if f and t:
            pairs.append((f, t))
    conn.close()
    pairs = list(dict.fromkeys(pairs))
    if top:
        # 按该 OD 的车次数量排序，优先抓“车次多、被查得多”的热门线路
        conn = db_conn()
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) n, from_station_id, to_station_id FROM trains"
                    " GROUP BY from_station_id, to_station_id ORDER BY n DESC")
        rank = {}
        code_by_id = station_codes(cur)
        for r in cur.fetchall():
            f = code_by_id.get(r["from_station_id"], "")
            t = code_by_id.get(r["to_station_id"], "")
            if f and t:
                rank.setdefault((f, t), len(rank))
        conn.close()
        pairs.sort(key=lambda p: rank.get(p, 10**6))
        pairs = pairs[:top]
    return pairs


def load_cache():
    done = {}
    if os.path.exists(CACHE):
        with open(CACHE, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                done[(rec["f"], rec["t"])] = rec.get("data")
    return done


def crawl(limit=None, workers=3, delay=0.45, top=None):
    os.makedirs(CACHE_DIR, exist_ok=True)
    pairs = load_ods(top=top)
    done = load_cache()
    todo = [p for p in pairs if p not in done]
    if limit:
        todo = todo[:limit]
    print("OD 总数 %d，已缓存 %d，待抓 %d" % (len(pairs), len(done), len(todo)), flush=True)
    if not todo:
        return

    sess = Session()
    lock = threading.Lock()
    stats = {"ok": 0, "empty": 0, "fail": 0}
    t0 = time.time()
    fh = open(CACHE, "a", encoding="utf-8")

    def work(pair):
        f, t = pair
        rows = sess.query(f, t)
        time.sleep(delay + random.random() * 0.25)
        if rows is None:
            with lock:
                stats["fail"] += 1
            return
        data = parse_rows(rows, f, t)
        with lock:
            fh.write(json.dumps({"f": f, "t": t, "date": DATE, "data": data},
                                ensure_ascii=False) + "\n")
            stats["ok" if data else "empty"] += 1
            n = stats["ok"] + stats["empty"] + stats["fail"]
            if n % 50 == 0:
                rate = n / max(time.time() - t0, 1)
                print("进度 %d/%d  成功率 %.1f%%  空 %.0f%%  失败 %d  %.1f 个/秒"
                      % (n, len(todo), 100.0 * stats["ok"] / n,
                         100.0 * stats["empty"] / n, stats["fail"], rate), flush=True)
            if n % 50 == 0:
                fh.flush()

    queue = list(todo)
    qlock = threading.Lock()

    def worker():
        while True:
            with qlock:
                if not queue:
                    return
                pair = queue.pop(0)
            work(pair)

    threads = [threading.Thread(target=worker) for _ in range(workers)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    fh.close()
    print("完成：成功 %d，空 %d，失败 %d，用时 %.0f 秒"
          % (stats["ok"], stats["empty"], stats["fail"], time.time() - t0), flush=True)


def apply_cache():
    conn = db_conn()
    cur = conn.cursor()
    code_by_id = station_codes(cur)
    cur.execute("SELECT id, train_no, from_station_id, to_station_id FROM trains")
    train_by_od = {}
    for r in cur.fetchall():
        f = code_by_id.get(r["from_station_id"], "")
        t = code_by_id.get(r["to_station_id"], "")
        if f and t:
            train_by_od[(f, t, r["train_no"].strip())] = r["id"]
    cur.execute("SELECT train_id, seat_type, price FROM train_seats")
    seat_rows = cur.fetchall()
    seat_map = {(r["train_id"], r["seat_type"]): r for r in seat_rows}

    cached = load_cache()
    updates = []
    matched = set()
    for (f, t), data in cached.items():
        for code, info in (data or {}).items():
            tid = train_by_od.get((f, t, code.strip()))
            if not tid:
                continue
            matched.add(tid)
            for seat, price in (info.get("prices") or {}).items():
                if (tid, seat) in seat_map:
                    updates.append((price, tid, seat))

    cur.executemany("UPDATE train_seats SET price=%s WHERE train_id=%s AND seat_type=%s", updates)
    cur.execute("""UPDATE trip_seats ts JOIN trips t ON t.id=ts.trip_id
    JOIN train_seats cs ON cs.train_id=t.train_id AND cs.seat_type=ts.seat_type
    SET ts.price=cs.price WHERE ts.price<>cs.price""")
    conn.commit()
    print("票价更新 %d 行，覆盖 %d 个车次，库存价同步 %d 行"
          % (len(updates), len(matched), cur.rowcount), flush=True)
    conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--delay", type=float, default=0.45)
    ap.add_argument("--top", type=int)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    if args.apply:
        apply_cache()
    else:
        crawl(limit=args.limit, workers=args.workers, delay=args.delay, top=args.top)


if __name__ == "__main__":
    main()

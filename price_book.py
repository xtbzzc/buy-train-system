# -*- coding: utf-8 -*-
"""区间票价真值表（od_prices）

为什么需要它：库里 train_seats 存的是“车次全程票价”，乘客在中间站上下车时
（例如 G3271 武汉→杭州西 的乘客只坐 武汉→黄冈东），票价并不是按运行时间
线性折算，而是 12306 按该区间里程单独定价，且带浮动折扣。按时间比例算会把
78 元算成 142.9 元，所以这里按「起点电报码 + 终点电报码 + 车次号 + 席别」
把 12306 公布的区间票价落库，展示与下单都取真值；查不到时才退回比例估算。
"""
from __future__ import annotations

import datetime
import json
import os
import threading
import time

import requests

import db

BASE = "https://kyfw.12306.cn/otn/leftTicketPrice/queryAllPublicPrice"
INIT = "https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
CACHE_DIR = ".cache"

FIELD_MAP = {
    "swz_price": "business",
    "zy_price": "first",
    "ze_price": "second",
    "yz_price": "hard_seat",
    "yw_price": "hard_sleeper",
    "rw_price": "soft_sleeper",
    "wz_price": "no_seat",
}

_lock = threading.Lock()
_code_by_station = {}
_mem = {}          # (train_no, fcode, tcode) -> (expire_ts, {seat: price})
_attempted = {}    # (fcode, tcode) -> expire_ts
_session = None


def price_date():
    """取票价用的日期。

    不能用「当天」：查询当天时绝大多数车次已发车，12306 会返回空列表
    （status 仍为 true），导致区间票价全部退化成「按时间比例估算」。
    这里取 T+2（仍在 15 天预售期内），拿到的是有数据的执行价。
    """
    return (datetime.date.today() + datetime.timedelta(days=2)).isoformat()


# ---------------- 表 ----------------
def ensure_table():
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS od_prices (
          `fcode` char(3) NOT NULL COMMENT '上车站电报码',
          `tcode` char(3) NOT NULL COMMENT '下车站电报码',
          `train_no` varchar(16) NOT NULL COMMENT '车次号',
          `seat_type` varchar(16) NOT NULL COMMENT '席别',
          `price` decimal(10,2) NOT NULL COMMENT '票价元',
          `src` varchar(8) NOT NULL DEFAULT 'exec' COMMENT 'public=公布价 exec=执行价',
          `updated_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
          PRIMARY KEY (`fcode`, `tcode`, `train_no`, `seat_type`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='12306 区间票价真值表'
        """
    )


# ---------------- 站码 ----------------
def station_codes():
    """station_id -> 电报码，内存缓存（库里 28 个空电报码用 12306 站名表补齐）"""
    if _code_by_station:
        return _code_by_station
    rows = db.query("SELECT id, name, code FROM stations")
    by_id = {}
    name2code = {}
    for r in rows:
        code = (r["code"] or "").strip()
        by_id[r["id"]] = code
        if code:
            name2code[r["name"]] = code
    missing = [r for r in rows if not (r["code"] or "").strip()]
    if missing:
        path = os.path.join(CACHE_DIR, "station_name.js")
        try:
            if not os.path.exists(path):
                os.makedirs(CACHE_DIR, exist_ok=True)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(requests.get(
                        "https://kyfw.12306.cn/otn/resources/js/framework/station_name.js",
                        headers={"User-Agent": UA}, timeout=20).text)
            with open(path, encoding="utf-8") as fh:
                js = fh.read()
            for item in js.split("@")[1:]:
                parts = item.split("|")
                if len(parts) >= 3:
                    name2code.setdefault(parts[1], parts[2])
            for r in missing:
                code = name2code.get(r["name"], "")
                if code:
                    by_id[r["id"]] = code
        except Exception:
            pass
    _code_by_station.update(by_id)
    return _code_by_station


def code_of(station_id):
    return station_codes().get(station_id, "")


# ---------------- 抓取 ----------------
def _get_session():
    global _session
    with _lock:
        if _session is None:
            s = requests.Session()
            s.headers.update({"User-Agent": UA, "Referer": INIT, "Accept": "*/*"})
            try:
                s.get(INIT, timeout=15)
            except Exception:
                pass
            _session = s
    return _session


SEAT_CODE = {
    "9": "business", "M": "first", "O": "second",
    "1": "hard_seat", "3": "hard_sleeper", "4": "soft_sleeper",
}


def _parse_info_all(info):
    """infoAll_list -> {seat_type: 价}（卧铺取最高，即下铺）"""
    out = {}
    for chunk in (info or "").split("#"):
        chunk = chunk.strip()
        if len(chunk) < 6:
            continue
        code, digits = chunk[0], chunk[1:6]
        seat = SEAT_CODE.get(code)
        if not seat or not digits.isdigit():
            continue
        p = int(digits) / 10.0
        if p > 0 and (seat not in out or p > out[seat]):
            out[seat] = round(p, 2)
    return out


def fetch_prices(fcode, tcode, timeout=8):
    """查 12306 单个 OD 的全部车次票价；失败返回 None

    用 queryAllPublicPrice 而不是 queryG：后者会被 12306 限流返回 HTML 错误页，
    解析必然失败，导致区间票价全部退化成按时间比例估算。
    """
    sess = _get_session()
    params = {
        "leftTicketDTO.train_date": price_date(),
        "leftTicketDTO.from_station": fcode,
        "leftTicketDTO.to_station": tcode,
        "purpose_codes": "ADULT",
    }
    rows = None
    for attempt in range(2):
        try:
            r = sess.get(BASE, params=params, timeout=timeout)
            if r.status_code != 200:
                raise RuntimeError("http %s" % r.status_code)
            if not r.headers.get("Content-Type", "").startswith("application/json"):
                raise RuntimeError("被限流(HTML)")
            payload = r.json()
            if not payload.get("status"):
                raise RuntimeError("status false")
            rows = payload.get("data") or []
            if rows:
                break
        except Exception:
            rows = None
        time.sleep(0.6)
    if not rows:
        return None

    out = {}
    for item in rows:
        dto = item.get("queryLeftNewDTO") or {}
        if dto.get("from_station_telecode") != fcode or dto.get("to_station_telecode") != tcode:
            continue
        code = (dto.get("station_train_code") or "").strip()
        if not code:
            continue
        prices = _parse_info_all(dto.get("infoAll_list"))
        for field, seat in (("swz_price", "business"), ("zy_price", "first"),
                            ("ze_price", "second")):
            v = dto.get(field)
            if v and seat not in prices:
                try:
                    pv = int(str(v).strip()) / 10.0
                except ValueError:
                    continue
                if pv > 0:
                    prices[seat] = round(pv, 2)
        if prices:
            out[code] = prices
    return out or None


def store_prices(fcode, tcode, data, src="exec"):
    rows = []
    for code, info in (data or {}).items():
        prices = info.get("prices") if isinstance(info, dict) and "prices" in info else info
        for seat, price in (prices or {}).items():
            rows.append((fcode, tcode, code, seat, price, src))
    if not rows:
        return 0
    db.executemany(
        "INSERT INTO od_prices (fcode, tcode, train_no, seat_type, price, src)"
        " VALUES (%s,%s,%s,%s,%s,%s)"
        " ON DUPLICATE KEY UPDATE price=VALUES(price), src=VALUES(src), updated_at=NOW()",
        rows,
    )
    with _lock:
        for code, prices in (data or {}).items():
            _mem[(code, fcode, tcode)] = (time.time() + 600, dict(prices))
    return len(rows)


def od_freshness(fcode, tcode, src="exec"):
    """返回 (行数, 最近更新时间戳秒)。用于判断该 OD 的真值价是否需要刷新。"""
    try:
        row = db.query(
            "SELECT COUNT(*) c, UNIX_TIMESTAMP(MAX(updated_at)) u FROM od_prices"
            " WHERE fcode=%s AND tcode=%s AND src=%s",
            (fcode, tcode, src), one=True)
        return (row or {}).get("c", 0), (row or {}).get("u") or 0
    except Exception:
        return 0, 0


def has_od(fcode, tcode, src="exec"):
    return od_freshness(fcode, tcode, src)[0] > 0


def expected_trains(fcode, tcode):
    """库里该 OD 实际有多少趟车（用于判断真值价覆盖是否完整）。"""
    key = ("expected", fcode, tcode)
    with _lock:
        hit = _mem.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
    try:
        row = db.query(
            """
            SELECT COUNT(DISTINCT s1.train_id) AS c
            FROM stations a
            JOIN train_stops s1 ON s1.station_id = a.id
            JOIN train_stops s2 ON s2.train_id = s1.train_id
                               AND s2.stop_order > s1.stop_order
            JOIN stations b ON b.id = s2.station_id
            WHERE a.code = %s AND b.code = %s
            """,
            (fcode, tcode), one=True)
        n = int((row or {}).get("c") or 0)
    except Exception:
        n = 0
    with _lock:
        _mem[key] = (time.time() + 600, n)
    return n


# 同一 OD 的真值价多久刷新一次（秒）。之前是「有任意一行就永不刷新」，
# 导致一次性抓到的 1 趟车把整个 OD 标记成「已覆盖」，其余车次永远走比例估算。
OD_TTL = 3600 * 6


def ensure_pair(fcode, tcode, timeout=8):
    """保证某 OD 的真值价覆盖完整且足够新；需要时现抓一次，失败返回 False"""
    if not fcode or not tcode or fcode == tcode:
        return False
    count, updated = od_freshness(fcode, tcode)
    if count > 0 and (time.time() - updated) < OD_TTL:
        # 覆盖完整才认为可复用：只抓到 1 趟车不能代表整个 OD
        need = expected_trains(fcode, tcode)
        if need <= count:
            return True
    with _lock:
        last = _attempted.get((fcode, tcode), 0)
        if last > time.time() - 60:      # 一分钟内不重复尝试，避免刷接口
            return False
        _attempted[(fcode, tcode)] = time.time()
    data = fetch_prices(fcode, tcode, timeout=timeout)
    if data is None:
        return False
    store_prices(fcode, tcode, data)
    return True


def sold_trains(fcode, tcode):
    """该站对在 12306 真实售票的车次集合；没抓过该站对则返回 None。

    用途：经停表来自 queryByTrainNo，包含「通过不停车」的站，会把车次算多；
    有真值数据时以真值为准，12306 不卖的车次就不展示。
    """
    if not fcode or not tcode:
        return None
    key = ("sold", fcode, tcode)
    with _lock:
        hit = _mem.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
    try:
        rows = db.query(
            "SELECT DISTINCT train_no FROM od_prices WHERE fcode=%s AND tcode=%s",
            (fcode, tcode))
        sold = {r["train_no"] for r in rows} if rows else None
    except Exception:
        return None
    with _lock:
        _mem[key] = (time.time() + 120, sold)
    return sold


def filter_sold(trips):
    """按 12306 真值过滤车次；未抓过的站对保持原样（不误伤）。"""
    out = []
    for t in trips:
        fc = code_of(t.get("board_id"))
        tc = code_of(t.get("alight_id"))
        sold = sold_trains(fc, tc)
        if sold is None or t.get("train_no") in sold:
            out.append(t)
    return out


def ensure_pairs(pairs, limit=10):
    """为本次查询涉及的站对补抓真值价；limit 控制单次请求量，避免拖慢响应。"""
    done = 0
    for fcode, tcode in list(dict.fromkeys(pairs))[:limit]:
        if ensure_pair(fcode, tcode):
            done += 1
    return done


def lookup(train_no, fcode, tcode):
    """取真值票价 {seat_type: Decimal}，没有返回 None"""
    if not train_no or not fcode or not tcode:
        return None
    key = (train_no, fcode, tcode)
    with _lock:
        hit = _mem.get(key)
        if hit and hit[0] > time.time():
            return dict(hit[1])
    try:
        rows = db.query(
            "SELECT seat_type, price, src FROM od_prices WHERE train_no=%s AND fcode=%s AND tcode=%s"
            " ORDER BY (src='exec') DESC",
            (train_no, fcode, tcode))
    except Exception:
        return None
    if not rows:
        return None
    prices = {}
    for r in rows:                      # 同一席别优先保留执行价
        prices.setdefault(r["seat_type"], r["price"])
    with _lock:
        _mem[key] = (time.time() + 600, dict(prices))
    return prices


def import_cache(path=None):
    """把爬虫落地文件里的 OD 票价导入 od_prices（离线、无网络）"""
    if path:
        pathes = [path]
    else:
        # 先导入公布价缓存、再导入执行价缓存（后者覆盖前者）
        names = [n for n in os.listdir(CACHE_DIR) if n.endswith(".jsonl")]
        pub = sorted(os.path.join(CACHE_DIR, n) for n in names if n.startswith("price_cache_"))
        exe = sorted(os.path.join(CACHE_DIR, n) for n in names if n.startswith("price_exec_"))
        pathes = pub + exe
    total = 0
    for p in pathes:
        with open(p, encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                data = rec.get("data") or {}
                if not data:
                    continue
                src = "exec" if os.path.basename(p).startswith("price_exec_") else "public"
                rows = [(rec["f"], rec["t"], code, seat, price, src)
                        for code, prices in data.items()
                        for seat, price in (prices.get("prices") or {}).items()]
                if rows:
                    db.executemany(
                        "INSERT INTO od_prices (fcode, tcode, train_no, seat_type, price, src)"
                        " VALUES (%s,%s,%s,%s,%s,%s)"
                        " ON DUPLICATE KEY UPDATE price=VALUES(price), src=VALUES(src), updated_at=NOW()",
                        rows)
                    total += len(rows)
    return total

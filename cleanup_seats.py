# -*- coding: utf-8 -*-
"""按 12306 实际公布的席别清理库存

规则（来自需求）：
1. 12306 没有某个席别（例如动车没有商务座、普速没有二等座）→ 该车次的这个席位库存直接删掉，
   避免“明明没有商务座，系统却能订”；
2. 二等座不公布价格但有无座价时，把无座价作为二等座票价保留（在抓价阶段已处理）；
3. 只对“车次号 + 起终站电报码”能对上 12306 的车次做清理，对不上的老时刻表车次不动。

用法：python cleanup_seats.py --dry-run   # 先看统计
     python cleanup_seats.py            # 实际删除
"""
from __future__ import annotations

import argparse
import os

import pymysql
from config import DB_CONFIG

CACHE_DIR = ".cache"
DATE = os.environ.get("PRICE_DATE") or __import__("time").strftime("%Y-%m-%d")
CACHE = os.path.join(CACHE_DIR, "price_exec_%s.jsonl" % DATE)
KNOWN = {"business", "first", "second", "hard_seat", "hard_sleeper", "soft_sleeper"}


def load_offered():
    """席别信息优先用执行价缓存，缺失的用公布价缓存补齐"""
    import glob
    import json
    offered = {}
    files = sorted(glob.glob(os.path.join(CACHE_DIR, "price_cache_*.jsonl"))) \
        + sorted(glob.glob(os.path.join(CACHE_DIR, "price_exec_*.jsonl")))
    if not files:
        raise SystemExit("找不到票价缓存，请先跑抓取脚本")
    for path in files:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                for code, info in (rec.get("data") or {}).items():
                    prices = info.get("prices") if isinstance(info, dict) else info
                    seats = set((prices or {}).keys()) & KNOWN
                    if seats:
                        offered[(rec["f"], rec["t"], code.strip())] = seats
    return offered


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    import crawl_exec_price as cep
    conn = pymysql.connect(cursorclass=pymysql.cursors.DictCursor, **DB_CONFIG)
    cur = conn.cursor()
    code_by_id = cep.station_codes(cur)
    cur.execute("SELECT id, train_no, from_station_id, to_station_id FROM trains")
    rows = cur.fetchall()
    offered = load_offered()

    matched = 0
    to_delete = []          # (train_id, seat)
    for r in rows:
        f = code_by_id.get(r["from_station_id"], "")
        t = code_by_id.get(r["to_station_id"], "")
        seats = offered.get((f, t, r["train_no"].strip()))
        if not seats:
            continue
        matched += 1
        cur.execute("SELECT seat_type FROM train_seats WHERE train_id=%s", (r["id"],))
        for s in cur.fetchall():
            if s["seat_type"] not in seats:
                to_delete.append((r["id"], s["seat_type"]))

    print("可对上 12306 的车次 %d 个，需删除的席位组合 %d 个" % (matched, len(to_delete)))
    if not to_delete:
        conn.close()
        return

    cur.execute("CREATE TABLE IF NOT EXISTS bak_seat_cleanup_%s LIKE train_seats" % "x") if False else None

    if args.dry_run:
        cur.execute("SELECT COUNT(*) n FROM trip_seats ts JOIN trips t ON t.id=ts.trip_id")
        print("（试运行，未删除）")
        conn.close()
        return

    # 备份被删的行（train_seats 与对应 trip_seats 价格），便于回滚
    cur.execute("DROP TABLE IF EXISTS bak_train_seats_deleted")
    cur.execute("CREATE TABLE bak_train_seats_deleted AS SELECT * FROM train_seats WHERE 1=0")
    cur.executemany(
        "INSERT INTO bak_train_seats_deleted SELECT * FROM train_seats WHERE train_id=%s AND seat_type=%s",
        to_delete)
    cur.execute("DROP TABLE IF EXISTS bak_trip_seats_deleted")
    cur.execute("CREATE TABLE bak_trip_seats_deleted AS SELECT * FROM trip_seats WHERE 1=0")

    deleted_ts = 0
    for tid, seat in to_delete:
        cur.execute("""INSERT INTO bak_trip_seats_deleted
                       SELECT ts.* FROM trip_seats ts JOIN trips t ON t.id=ts.trip_id
                       WHERE t.train_id=%s AND ts.seat_type=%s""", (tid, seat))
        deleted_ts += cur.rowcount

    cur.executemany("DELETE ts FROM trip_seats ts JOIN trips t ON t.id=ts.trip_id"
                    " WHERE t.train_id=%s AND ts.seat_type=%s", to_delete)
    cur.executemany("DELETE FROM train_seats WHERE train_id=%s AND seat_type=%s", to_delete)
    conn.commit()
    print("已删除 trip_seats %d 行、train_seats %d 行（原数据备份在 bak_*_deleted）"
          % (deleted_ts, len(to_delete)))
    conn.close()


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""全量导入 _dataset.json 到 train_ticket（重建库）。"""
import json
import os
import time
from datetime import date, timedelta
from decimal import Decimal

import pymysql
from werkzeug.security import generate_password_hash

from config import DB_CONFIG

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "_dataset.json")
START = date.fromisoformat(os.getenv("DATA_START") or date.today().isoformat())
END = START + timedelta(days=int(os.getenv("DATA_DAYS", "29")))
SEAT_TOTAL = {"business": 20, "first": 60, "second": 480,
              "soft_sleeper": 24, "hard_sleeper": 66, "hard_seat": 300}
CHUNK = 2000


def bulk(cur, table, cols, rows):
    if not rows:
        return
    col_sql = ",".join(cols)
    ph = "(" + ",".join(["%s"] * len(cols)) + ")"
    for i in range(0, len(rows), CHUNK):
        part = rows[i:i + CHUNK]
        sql = "INSERT INTO %s (%s) VALUES " % (table, col_sql) + ",".join([ph] * len(part))
        args = []
        for r in part:
            args.extend(r)
        cur.execute(sql, args)


def main():
    t0 = time.time()
    data = json.load(open(SRC, encoding="utf-8"))
    stations = data["stations"]
    trains = data["trains"]
    print("载入 车站%d 车次%d" % (len(stations), len(trains)), flush=True)

    for s in stations:
        if not s["city"]:
            s["city"] = s["name"]

    conn = pymysql.connect(cursorclass=pymysql.cursors.DictCursor, autocommit=False, **DB_CONFIG)
    cur = conn.cursor()
    cur.execute("SET FOREIGN_KEY_CHECKS=0")
    for t in ["orders", "station_history", "trip_seats", "trips", "train_stops",
              "train_seats", "trains", "stations", "users"]:
        cur.execute("TRUNCATE TABLE %s" % t)
    cur.execute("SET FOREIGN_KEY_CHECKS=0")
    cur.execute("SHOW COLUMNS FROM train_stops LIKE 'tag'")
    if not cur.fetchall():
        cur.execute("ALTER TABLE train_stops ADD COLUMN tag VARCHAR(16) NOT NULL DEFAULT ''"
                    " AFTER run_minutes")

    users = [
        ("admin", "admin123", "系统管理员", "", "13800000000", "admin", 0),
        ("zhangsan", "123456", "张三", "110101199003074514", "13900000001", "passenger", 1500),
        ("lisi", "123456", "李四", "310104199512010013", "13900000002", "passenger", 800),
    ]
    bulk(cur, "users", ["username", "password_hash", "real_name", "id_card", "phone", "role", "balance"],
         [(u[0], generate_password_hash(u[1]), u[2], u[3], u[4], u[5], Decimal(u[6])) for u in users])

    sid = {}
    rows = []
    for i, s in enumerate(stations, 1):
        sid[s["name"]] = i
        rows.append((i, s["name"], s["city"], s["code"]))
    bulk(cur, "stations", ["id", "name", "city", "code"], rows)
    print("车站写入 %d %.1fs" % (len(rows), time.time() - t0), flush=True)

    train_rows, stop_rows, seat_rows = [], [], []
    valid = []
    tid = 0
    stp = 0
    s0 = 0
    for t in trains:
        if t["from"] not in sid or t["to"] not in sid:
            continue
        names = [x[0] for x in t["stops"]]
        if any(n not in sid for n in names):
            continue
        tid += 1
        valid.append(t)
        train_rows.append((tid, t["no"], t["type"], sid[t["from"]], sid[t["to"]],
                           t["dep"], t["arr"], t["dur"]))
        for i, (name, arr, dep, stay, run, tag) in enumerate(t["stops"], 1):
            stp += 1
            stop_rows.append((stp, tid, sid[name], i, arr, dep, stay, run, tag))
        for code, price in t["prices"].items():
            s0 += 1
            seat_rows.append((s0, tid, code, Decimal(str(price)), SEAT_TOTAL[code]))
    bulk(cur, "trains", ["id", "train_no", "train_type", "from_station_id", "to_station_id",
                         "depart_time", "arrive_time", "duration_min"], train_rows)
    print("车次 %d %.1fs" % (len(train_rows), time.time() - t0), flush=True)
    bulk(cur, "train_stops", ["id", "train_id", "station_id", "stop_order",
                              "arrive_time", "depart_time", "stop_minutes", "run_minutes", "tag"], stop_rows)
    print("经停 %d %.1fs" % (len(stop_rows), time.time() - t0), flush=True)
    bulk(cur, "train_seats", ["id", "train_id", "seat_type", "price", "total"], seat_rows)
    print("席别 %d %.1fs" % (len(seat_rows), time.time() - t0), flush=True)

    seats_by_train = {}
    for _, train_id, code, price, total in seat_rows:
        seats_by_train.setdefault(train_id, []).append((code, price, total))

    days = (END - START).days + 1
    trip_id = 0
    inv_id = 0
    trip_buf, inv_buf = [], []
    for train_id, *_ in train_rows:
        seats = seats_by_train.get(train_id, [])
        for k in range(days):
            trip_id += 1
            trip_buf.append((trip_id, train_id, START + timedelta(days=k)))
            for code, price, total in seats:
                inv_id += 1
                inv_buf.append((inv_id, trip_id, code, price, total, total))
            if len(trip_buf) >= 4000:
                bulk(cur, "trips", ["id", "train_id", "travel_date"], trip_buf)
                trip_buf = []
            if len(inv_buf) >= 8000:
                bulk(cur, "trip_seats", ["id", "trip_id", "seat_type", "price", "total", "remaining"], inv_buf)
                inv_buf = []
                if inv_id % 400000 < 8000:
                    print("  余票 %d %.1fs" % (inv_id, time.time() - t0), flush=True)
    bulk(cur, "trips", ["id", "train_id", "travel_date"], trip_buf)
    bulk(cur, "trip_seats", ["id", "trip_id", "seat_type", "price", "total", "remaining"], inv_buf)
    conn.commit()
    print("开行 %d 余票行 %d %.1fs" % (trip_id, inv_id, time.time() - t0), flush=True)

    cur.execute("ALTER TABLE trains ADD INDEX idx_duration (duration_min)")
    cur.execute("ALTER TABLE train_stops ADD INDEX idx_station_order (station_id, stop_order)")
    cur.execute("ALTER TABLE trips ADD INDEX idx_date_train (travel_date, train_id)")
    cur.execute("ANALYZE TABLE stations, trains, train_stops, train_seats, trips, trip_seats")
    cur.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()
    cur.close()
    conn.close()
    print("完成 %.1f 分钟" % ((time.time() - t0) / 60), flush=True)


if __name__ == "__main__":
    main()

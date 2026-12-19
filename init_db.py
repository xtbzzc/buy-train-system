# -*- coding: utf-8 -*-
"""初始化数据库：建库建表 -> 写入演示数据 -> 生成未来 14 天车次与余票。

用法：python init_db.py            # 重建（会清空已有数据）
"""
import random
from datetime import date, datetime, timedelta
from decimal import Decimal

import pymysql
from werkzeug.security import generate_password_hash

from config import DB_CONFIG

SQL_FILE = "sql/schema.sql"

# 各车次的席别配置：(席别代码, 票价, 定员)
TRAIN_SEATS = {
    "G101":  [("business", 1748, 20), ("first", 933, 60), ("second", 553, 480)],
    "G7":    [("business", 1748, 20), ("first", 933, 60), ("second", 553, 480)],
    "G1331": [("business", 1748, 20), ("first", 933, 60), ("second", 553, 480)],
    "D311":  [("first", 559, 40), ("second", 349, 400)],
    "G79":   [("business", 2724, 18), ("first", 1380, 60), ("second", 862, 400)],
    "G1001": [("business", 199.5, 20), ("first", 99.5, 60), ("second", 74.5, 300)],
    "G81":   [("business", 1698, 20), ("first", 907, 60), ("second", 538, 400)],
    "G1712": [("business", 429.5, 20), ("first", 219.5, 60), ("second", 134.5, 300)],
    "G1005": [("business", 1698, 20), ("first", 861, 60), ("second", 538.5, 400)],
    "K117":  [("soft_sleeper", 630, 24), ("hard_sleeper", 400, 66), ("hard_seat", 231.5, 300)],
    "G1972": [("business", 969, 20), ("first", 516, 60), ("second", 306, 300)],
    "G6011": [("business", 519, 20), ("first", 249, 60), ("second", 155, 300)],
    "G302":  [("business", 529, 20), ("first", 264, 60), ("second", 164.5, 300)],
    "Z37":   [("soft_sleeper", 424, 24), ("hard_sleeper", 273, 66), ("hard_seat", 154, 300)],
    "C5601": [("first", 79, 40), ("second", 49, 300)],
    "C5602": [("first", 79, 40), ("second", 49, 300)],
    "D5251": [("first", 42, 40), ("second", 26, 300)],
    "D5252": [("first", 42, 40), ("second", 26, 300)],
}

DEMO_NAMES = ["王芳", "李强", "赵敏", "陈晨", "周涛", "吴倩", "孙鹏", "郑爽", "冯磊", "何静"]
DEMO_ID_PREFIX = "4201"


def connect(use_db=False):
    cfg = dict(DB_CONFIG)
    if not use_db:
        cfg.pop("database")
    return pymysql.connect(cursorclass=pymysql.cursors.DictCursor, autocommit=True, **cfg)


def run_schema():
    with open(SQL_FILE, encoding="utf-8") as f:
        sql = f.read()
    statements = [s.strip() for s in sql.split(";") if s.strip()]
    conn = connect(use_db=False)
    try:
        with conn.cursor() as cur:
            for stmt in statements:
                cur.execute(stmt)
    finally:
        conn.close()
    print(f"[1/4] 已执行 {len(statements)} 条建表语句，数据库 train_ticket 就绪")


def fake_id_card(seed):
    """生成格式合法的 18 位身份证（仅供演示数据）。"""
    rnd = random.Random(seed)
    body = DEMO_ID_PREFIX + "".join(str(rnd.randint(0, 9)) for _ in range(13))
    weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    codes = "10X98765432"
    total = sum(int(c) * w for c, w in zip(body, weights))
    return body + codes[total % 11]


def seed_users():
    conn = connect(use_db=True)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, username FROM users ORDER BY id")
            for row in cur.fetchall():
                pwd = "admin123" if row["username"] == "admin" else "123456"
                cur.execute(
                    "UPDATE users SET password_hash=%s WHERE id=%s",
                    (generate_password_hash(pwd), row["id"]),
                )
    finally:
        conn.close()
    print("[2/4] 已写入账号：admin/admin123，zhangsan、lisi 密码均为 123456")


def seed_seats_and_trips(days=14):
    conn = connect(use_db=True)
    today = date.today()
    seat_rows = trip_rows = inventory_rows = 0
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, train_no FROM trains")
            trains = {r["train_no"]: r["id"] for r in cur.fetchall()}

            for train_no, seats in TRAIN_SEATS.items():
                train_id = trains.get(train_no)
                if not train_id:
                    continue
                for seat_type, price, total in seats:
                    cur.execute(
                        "INSERT INTO train_seats (train_id, seat_type, price, total) VALUES (%s,%s,%s,%s)",
                        (train_id, seat_type, Decimal(str(price)), total),
                    )
                    seat_rows += 1

            for train_no, train_id in trains.items():
                seats = TRAIN_SEATS.get(train_no, [])
                for offset in range(days):
                    travel_date = today + timedelta(days=offset)
                    cur.execute(
                        "INSERT INTO trips (train_id, travel_date) VALUES (%s,%s)",
                        (train_id, travel_date),
                    )
                    trip_id = cur.lastrowid
                    trip_rows += 1
                    for seat_type, price, total in seats:
                        # 模拟已售比例：近两日卖得多，远期卖得少
                        base = 0.55 if offset <= 1 else 0.25
                        sold = int(total * random.uniform(0, base))
                        cur.execute(
                            "INSERT INTO trip_seats (trip_id, seat_type, price, total, remaining)"
                            " VALUES (%s,%s,%s,%s,%s)",
                            (trip_id, seat_type, Decimal(str(price)), total, total - sold),
                        )
                        inventory_rows += 1
    finally:
        conn.close()
    print(f"[3/4] 已生成 {seat_rows} 条席别配置、{trip_rows} 条开行记录、{inventory_rows} 条余票库存")


def seed_stops():
    """给主要演示车次补几条中间经停站，便于乘客端演示弹窗。"""
    stops_seed = [
        ("G101", [("济南西", "08:45", "08:47", 2), ("南京南", "11:15", "11:18", 3)]),
        ("G7",   [("南京南", "11:00", "11:02", 2)]),
        ("G79",  [("石家庄", "10:20", "10:22", 2), ("武汉", "15:00", "15:03", 3)]),
        ("G81",  [("南京南", "13:00", "13:03", 3), ("上海虹桥", "14:30", "14:33", 3)]),
        ("G1005",[("广州南", "08:50", "08:53", 3), ("长沙南", "11:20", "11:23", 3)]),
        ("G302", [("石家庄", "09:50", "09:53", 3)]),
        ("K117", [("石家庄", "20:10", "20:16", 6), ("郑州", "02:30", "02:36", 6)]),
        ("G1972",[("郑州东", "11:30", "11:33", 3)]),
    ]
    conn = connect(use_db=True)
    created = 0
    try:
        with conn.cursor() as cur:
            for train_no, stops in stops_seed:
                cur.execute("SELECT id FROM trains WHERE train_no=%s", (train_no,))
                row = cur.fetchone()
                if not row:
                    continue
                train_id = row["id"]
                for i, (station_name, a, d, m) in enumerate(stops, start=1):
                    cur.execute("SELECT id FROM stations WHERE name=%s", (station_name,))
                    srow = cur.fetchone()
                    if not srow:
                        continue
                    cur.execute(
                        "INSERT INTO train_stops (train_id, station_id, stop_order, arrive_time, depart_time, stop_minutes)"
                        " VALUES (%s,%s,%s,%s,%s,%s)",
                        (train_id, srow["id"], i, a, d, m),
                    )
                    created += 1
        conn.commit()
    finally:
        conn.close()
    print(f"[+] 已为 {len(stops_seed)} 个车次写入 {created} 条经停站")


def seed_orders():
    """补写历史订单，保证“余票 = 定员 - 已售票数”账实一致。"""
    conn = connect(use_db=True)
    created = 0
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE role='passenger'")
            users = cur.fetchall()
            cur.execute(
                "SELECT trip_id, seat_type, price, total, remaining FROM trip_seats "
                "WHERE remaining > 0 ORDER BY RAND() LIMIT 120"
            )
            rows = cur.fetchall()
            base_ts = datetime.now()
            for r in rows:
                sold = r["total"] - r["remaining"]
                if sold <= 0:
                    continue
                for i in range(min(sold, 3)):  # 每个席别最多补 3 张演示订单
                    created += 1
                    paid_at = base_ts - timedelta(hours=random.randint(1, 48))
                    order_no = paid_at.strftime("%Y%m%d%H%M%S") + f"{created:04d}"
                    name = random.choice(DEMO_NAMES)
                    seat_no = f"{random.randint(1,8):02d}车{random.randint(1,17):02d}{random.choice('ABCDF')}"
                    cur.execute(
                        "INSERT INTO orders (order_no, user_id, trip_id, seat_type, passenger_name,"
                        " passenger_id_card, passenger_phone, seat_no, price, status, created_at, paid_at)"
                        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'paid',%s,%s)",
                        (
                            order_no,
                            random.choice(users)["id"], r["trip_id"], r["seat_type"], name,
                            fake_id_card(name + str(i)), "1390000" + f"{random.randint(0,9999):04d}",
                            seat_no, r["price"], paid_at, paid_at,
                        ),
                    )
    finally:
        conn.close()
    print(f"[4/4] 已补写 {created} 条演示订单")


def main():
    run_schema()
    seed_users()
    seed_seats_and_trips()
    seed_stops()
    seed_orders()
    print("完成：python app.py 启动服务，浏览器访问 http://127.0.0.1:5000")


if __name__ == "__main__":
    main()

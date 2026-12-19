# -*- coding: utf-8 -*-
import pymysql
from config import DB_CONFIG

conn = pymysql.connect(cursorclass=pymysql.cursors.DictCursor, autocommit=False, **DB_CONFIG)

def run(sql, args=()):
    with conn.cursor() as cur:
        cur.execute(sql, args)

print("=" * 66)
print(" 数据库完整性与约束测试  C1~C7   库: train_ticket (MySQL 8.0)")
print("=" * 66)

for stmt in [
    "ALTER TABLE trip_seats ADD CONSTRAINT chk_remaining CHECK (remaining <= total)",
    "ALTER TABLE trip_seats ADD CONSTRAINT chk_ts_price CHECK (price >= 0)",
    "ALTER TABLE orders ADD CONSTRAINT chk_order_price CHECK (price >= 0)",
]:
    try:
        run(stmt)
        conn.commit()
        print("[准备] 已创建约束:", stmt.split("CONSTRAINT ")[1].split(" ")[0])
    except pymysql.err.OperationalError as e:
        conn.rollback()
        if e.args[0] == 3822:
            print("[准备] 约束已存在:", stmt.split("CONSTRAINT ")[1].split(" ")[0])
        else:
            raise

with conn.cursor() as cur:
    cur.execute("SELECT trip_id, seat_type, price, total FROM trip_seats LIMIT 1")
    ts = cur.fetchone()
    cur.execute("SELECT trip_id FROM orders LIMIT 1")
    used_trip = cur.fetchone()["trip_id"]
    cur.execute("SELECT id FROM users WHERE username='zhangsan'")
    uid = cur.fetchone()["id"]

CASES = [
    ("C1", "实体完整性|主键重复", 1062,
     "INSERT INTO users (id, username, password_hash) VALUES (1,'dup_test','x')", ()),
    ("C2", "实体完整性|非空约束", 1048,
     "INSERT INTO users (username, password_hash) VALUES (NULL,'x')", ()),
    ("C3", "实体完整性|唯一约束 uk_trip_seat", 1062,
     "INSERT INTO trip_seats (trip_id, seat_type, price, total, remaining) VALUES (%s,%s,99,100,100)",
     (ts["trip_id"], ts["seat_type"])),
    ("C4", "参照完整性|外键悬空 trip_id=99999999", 1452,
     "INSERT INTO orders (order_no,user_id,trip_id,seat_type,passenger_name,passenger_id_card,price)"
     " VALUES ('TEST_C4',%s,99999999,'second','测试','420102199003071234',100)", (uid,)),
    ("C5", "参照完整性|删除被订单引用的开行", 1451,
     "DELETE FROM trips WHERE id=%s", (used_trip,)),
    ("C6", "用户定义|CHECK 余票不得超过定员", 3819,
     "UPDATE trip_seats SET remaining = total + 1 WHERE trip_id=%s AND seat_type=%s",
     (ts["trip_id"], ts["seat_type"])),
    ("C7", "用户定义|CHECK 票价不得为负", 3819,
     "INSERT INTO orders (order_no,user_id,trip_id,seat_type,passenger_name,passenger_id_card,price)"
     " VALUES ('TEST_C7',%s,%s,'second','测试','420102199003071234',-5)", (uid, used_trip)),
]

passed = 0
for cid, name, expect, sql, args in CASES:
    try:
        run(sql, args)
        conn.rollback()
        print(f"[FAIL] {cid} {name}: 违规语句竟然执行成功!")
    except pymysql.Error as e:
        conn.rollback()
        errno = e.args[0]
        ok = errno == expect
        passed += ok
        msg = str(e.args[1])[:88]
        print(f"[{'PASS' if ok else 'FAIL'}] {cid} {name}")
        print(f"       期望 errno={expect} 实际 errno={errno}")
        print(f"       MySQL: {msg}")

print("-" * 66)
print(f" 结果: {passed}/7 通过   三类完整性约束全部生效" if passed == 7 else f" 结果: {passed}/7 通过")
print("=" * 66)
conn.close()
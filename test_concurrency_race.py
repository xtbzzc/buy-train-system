# -*- coding: utf-8 -*-
import threading
import requests
import pymysql
from config import DB_CONFIG

BASE = "http://127.0.0.1:5000"

def valid_id(body17):
    w = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    codes = "10X98765432"
    return body17 + codes[sum(int(c) * x for c, x in zip(body17, w)) % 11]

conn = pymysql.connect(cursorclass=pymysql.cursors.DictCursor, autocommit=True, **DB_CONFIG)
with conn.cursor() as cur:
    cur.execute(
        "SELECT t.id, ts.remaining, ts.total, t.travel_date FROM trips t"
        " JOIN trains tr ON tr.id=t.train_id"
        " JOIN trip_seats ts ON ts.trip_id=t.id"
        " WHERE tr.train_no='C5601' AND t.travel_date='2026-12-10' AND ts.seat_type='second'")
    trip = cur.fetchone()
    if not trip:
        cur.execute(
            "SELECT t.id, ts.remaining, ts.total, t.travel_date FROM trips t"
            " JOIN trip_seats ts ON ts.trip_id=t.id"
            " WHERE t.travel_date > CURDATE() AND ts.remaining > 5 LIMIT 1")
        trip = cur.fetchone()
    snap = trip["remaining"]
    cur.execute("UPDATE trip_seats SET remaining=1 WHERE trip_id=%s AND seat_type='second'", (trip["id"],))

print("=" * 62)
print(" 并发防超卖实验：余票置 1，两用户同一时刻抢票")
print(f" 目标: trip_id={trip['id']} (C5601 {trip['travel_date']}) 席别=二等座")
print(f" 初始 remaining=1  (原值 {snap} 已快照，测后还原)")
print("=" * 62)

users = [("zhangsan", "并发测试A", valid_id("42010219900307123")),
         ("lisi",     "并发测试B", valid_id("42010219951201456"))]
sessions = []
for u, _, _ in users:
    s = requests.Session()
    r = s.post(BASE + "/auth/login", data={"username": u, "password": "123456"}, timeout=10)
    sessions.append(s)

barrier = threading.Barrier(2)
results = {}

def grab(i):
    u, name, idc = users[i]
    barrier.wait()
    r = sessions[i].post(BASE + "/orders/create", data={
        "trip_id": trip["id"], "seat_type": "second",
        "passenger_name": name, "passenger_id_card": idc,
        "passenger_phone": "13900001234"}, timeout=60)
    html = r.text
    if "手慢了" in html or "售完" in html or "只剩" in html:
        results[u] = "失败：余票不足提示（未建订单）"
    elif "/pay" in r.url:
        results[u] = "成功：进入支付页（订单已创建）"
    else:
        results[u] = "其他：" + r.url

ts = [threading.Thread(target=grab, args=(i,)) for i in range(2)]
[t.start() for t in ts]
[t.join() for t in ts]

with conn.cursor() as cur:
    cur.execute("SELECT remaining FROM trip_seats WHERE trip_id=%s AND seat_type='second'", (trip["id"],))
    remain = cur.fetchone()["remaining"]
    cur.execute("SELECT order_no, passenger_name, status FROM orders WHERE passenger_name LIKE '并发测试%'")
    rows = cur.fetchall()

print(" 两个并发请求结果对比:")
for u, _, _ in users:
    print(f"   用户 {u:9s} -> {results.get(u)}")
print(f" 数据库最终 remaining = {remain}")
print(f" 实际生成订单数 = {len(rows)}")
for r in rows:
    print(f"   订单 {r['order_no']}  {r['passenger_name']}  状态 {r['status']}")
ok = remain == 0 and len(rows) == 1
print("-" * 62)
print(" 结论: " + ("通过 —— 仅 1 单成功，余票 1->0，零超卖，无无效订单" if ok else "异常，需检查!"))
print("=" * 62)

with conn.cursor() as cur:
    cur.execute("DELETE FROM orders WHERE passenger_name LIKE '并发测试%'")
    cur.execute("UPDATE trip_seats SET remaining=%s WHERE trip_id=%s AND seat_type='second'", (snap, trip["id"]))
print(f" [清理] 测试订单已删除，余票已还原为 {snap}")
conn.close()
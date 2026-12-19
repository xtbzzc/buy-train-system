# -*- coding: utf-8 -*-
"""v2 功能端到端回归：常用乘车人、多乘客下单、批次支付、改签、退票手续费、比价、后台图表、审计。

用法：venv\\Scripts\\python.exe test_e2e_v2.py
仅使用测试账号 zhangsan / admin，不会动其他用户的数据。
"""
import re
import sys
from datetime import date, timedelta

import requests

import db

BASE = "http://127.0.0.1:5000"
OUT = []


def q(sql, args=(), one=False):
    """每次查询前先结束当前事务，避免 RR 隔离级别读到旧快照。"""
    db.get_db().commit()
    return db.query(sql, args, one=one)


def rec(name, ok, detail=""):
    OUT.append((name, ok, detail))
    print(("[PASS] " if ok else "[FAIL] ") + name + (" :: " + detail if detail else ""))


def id_card(prefix17):
    weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    codes = "10X98765432"
    s = sum(int(prefix17[i]) * weights[i] for i in range(17))
    return prefix17 + codes[s % 11]


def login(username, password):
    s = requests.Session()
    r = s.post(BASE + "/auth/login", data={"username": username, "password": password},
               allow_redirects=False, timeout=20)
    return s, r


def main():
    # ---------- 乘客端 ----------
    s, r = login("zhangsan", "123456")
    rec("登录 zhangsan", r.status_code in (302, 303), "status=%s" % r.status_code)
    if r.status_code not in (302, 303):
        return finish()

    uid = q("SELECT id, balance FROM users WHERE username='zhangsan'", one=True)
    if float(uid["balance"]) < 500:
        s.post(BASE + "/auth/wallet/recharge", data={"amount": "1000"}, timeout=20)
        rec("余额充值", True, "原余额 %.2f" % float(uid["balance"]))

    # 常用乘车人
    r = s.get(BASE + "/passengers/", timeout=20)
    rec("常用乘车人页面", r.status_code == 200 and "常用乘车人" in r.text, "status=%s" % r.status_code)

    p1 = id_card("42110219900101123")
    p2 = id_card("42110219920202234")
    for name, card, phone in (("测试甲", p1, "13800000001"), ("测试乙", p2, "13800000002")):
        r = s.post(BASE + "/passengers/add", data={"name": name, "id_card": card, "phone": phone},
                   allow_redirects=False, timeout=20)
        rec("新增乘车人 %s" % name, r.status_code in (302, 303), "status=%s" % r.status_code)
    rows = q("SELECT id, name FROM passengers WHERE user_id=%s AND name LIKE '测试%%'", (uid["id"],))
    rec("乘车人入库", len(rows) >= 2, "count=%d" % len(rows))
    if len(rows) < 2:
        return finish()
    pids = [rows[0]["id"], rows[1]["id"]]

    # 查票
    d = (date.today() + timedelta(days=2)).isoformat()
    r = s.get(BASE + "/search", params={"from_city": "黄冈", "to_city": "武汉", "date": d}, timeout=30)
    rec("查票页", r.status_code == 200, "status=%s date=%s" % (r.status_code, d))
    m = re.search(r"/train/(\d+)\?fs=(\d+)&(?:amp;)?ts=(\d+)", r.text)
    if not m:
        rec("解析车次链接", False, r.text[:200])
        return finish()
    trip_id, fs, ts = int(m.group(1)), int(m.group(2)), int(m.group(3))

    # 车次详情 -> 选座
    r = s.get(BASE + "/train/%d" % trip_id, params={"fs": fs, "ts": ts}, timeout=20)
    m2 = re.search(r"/orders/checkout/%d\?seat_type=([^&\"']+)(?:&(?:amp;)?fs=(\d+))?(?:&(?:amp;)?ts=(\d+))?" % trip_id, r.text)
    rec("车次详情页", r.status_code == 200 and bool(m2), "status=%s" % r.status_code)
    if not m2:
        return finish()
    seat_type = m2.group(1)
    r = s.get(BASE + "/orders/checkout/%d" % trip_id,
              params={"seat_type": seat_type, "fs": fs, "ts": ts}, timeout=20)
    rec("确认订单页", r.status_code == 200 and "passenger_ids" in r.text, "status=%s seat=%s" % (r.status_code, seat_type))

    # 多乘客下单
    r = s.post(BASE + "/orders/create",
               data={"trip_id": trip_id, "seat_type": seat_type, "fs": fs, "ts": ts,
                     "passenger_ids": pids, "passenger_name": "", "passenger_id_card": "",
                     "passenger_phone": ""},
               allow_redirects=False, timeout=30)
    loc = r.headers.get("Location", "")
    rec("多乘客下单", r.status_code in (302, 303) and "/orders/booking/" in loc, "status=%s loc=%s" % (r.status_code, loc))
    if "/orders/booking/" not in loc:
        return finish()
    booking_no = loc.rstrip("/").split("/")[-2]

    batch = q("SELECT id, status, seat_no, price FROM orders WHERE booking_no=%s ORDER BY id", (booking_no,))
    rec("批次生成 2 张票", len(batch) == 2 and all(b["status"] == "pending" for b in batch),
        "n=%d seats=%s" % (len(batch), [b["seat_no"] for b in batch]))

    r = s.get(BASE + loc if loc.startswith("http") else BASE + loc, timeout=20)
    rec("批次支付页", r.status_code == 200 and ("整批支付" in r.text or "支付" in r.text), "status=%s" % r.status_code)

    r = s.post(BASE + "/orders/booking/%s/pay" % booking_no, allow_redirects=False, timeout=30)
    paid = q("SELECT status FROM orders WHERE booking_no=%s", (booking_no,))
    rec("批次支付", r.status_code in (302, 303) and all(x["status"] == "paid" for x in paid),
        "status=%s db=%s" % (r.status_code, [x["status"] for x in paid]))

    oid = batch[0]["id"]
    r = s.get(BASE + "/orders/%d" % oid, timeout=20)
    rec("订单详情页", r.status_code == 200 and booking_no in r.text, "status=%s" % r.status_code)

    # 比价条 API
    r = s.get(BASE + "/api/price-calendar", params={"from_city": "黄冈", "to_city": "武汉", "date": d}, timeout=30)
    ok = r.status_code == 200 and r.headers.get("Content-Type", "").startswith("application/json")
    days = r.json().get("days", []) if ok else []
    rec("前后三天比价 API", ok and len(days) in (6, 7), "status=%s days=%d" % (r.status_code, len(days)))

    # 改签
    r = s.get(BASE + "/orders/%d/change" % oid, timeout=30)
    rec("改签页", r.status_code == 200, "status=%s" % r.status_code)
    m3 = re.search(r'name="trip_id" value="(\d+)"[\s\S]{0,600}?name="seat_type" value="([^"]+)"', r.text)
    if m3:
        new_trip, new_seat = int(m3.group(1)), m3.group(2)
        r = s.post(BASE + "/orders/%d/change" % oid,
                   data={"trip_id": new_trip, "seat_type": new_seat}, allow_redirects=False, timeout=30)
        row = q("SELECT change_count, trip_id FROM orders WHERE id=%s", (oid,), one=True)
        rec("提交改签", r.status_code in (302, 303) and row["change_count"] == 1,
            "status=%s change_count=%s" % (r.status_code, row["change_count"]))
    else:
        rec("解析改签候选", False, "页面上没有候选车次（可能当日无同区间余票）")

    # 退票（退第二张）
    oid2 = batch[1]["id"]
    r = s.get(BASE + "/orders/%d/refund" % oid2, timeout=20)
    rec("退票确认页", r.status_code == 200 and "手续费" in r.text, "status=%s" % r.status_code)
    r = s.post(BASE + "/orders/%d/refund" % oid2, allow_redirects=False, timeout=30)
    row = q("SELECT status, refund_fee FROM orders WHERE id=%s", (oid2,), one=True)
    rec("执行退票", row["status"] == "refunded" and float(row["refund_fee"] or 0) > 0,
        "db_status=%s fee=%s" % (row["status"], row["refund_fee"]))

    # ---------- 后台 ----------
    a, r = login("admin", "admin123")
    rec("登录 admin", r.status_code in (302, 303), "status=%s" % r.status_code)
    r = a.get(BASE + "/admin/", timeout=30)
    rec("后台首页+图表", r.status_code == 200 and "echarts" in r.text and "/admin/stats.json" in r.text,
        "status=%s" % r.status_code)
    r = a.get(BASE + "/admin/stats.json", timeout=30)
    try:
        js = r.json()
        ok = r.status_code == 200 and "days" in js and "hours" in js and "seats" in js and "routes" in js
    except Exception:
        ok, js = False, {}
    rec("统计 JSON", ok, "status=%s keys=%s" % (r.status_code, list(js)[:6]))
    r = a.get(BASE + "/admin/audit", timeout=20)
    n = q("SELECT COUNT(*) AS n FROM audit_log", one=True)["n"]
    rec("审计页", r.status_code == 200 and "审计" in r.text, "status=%s rows=%s" % (r.status_code, n))

    finish()


def finish():
    print("\n==== 汇总 ====")
    bad = [x for x in OUT if not x[1]]
    print("共 %d 项，通过 %d，失败 %d" % (len(OUT), len(OUT) - len(bad), len(bad)))
    for name, ok, detail in bad:
        print("FAIL:", name, detail)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()



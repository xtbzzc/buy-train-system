# -*- coding: utf-8 -*-
"""端到端冒烟测试（真实数据 + 区间售票）。用法：python smoke_test.py"""
import re
import sys
import time
from datetime import date, datetime, timedelta

import requests

BASE = "http://127.0.0.1:5000"
FAILS = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" -> {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def valid_id(prefix="4201021990030"):
    weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    codes = "10X98765432"
    body = prefix + "1234"
    return body + codes[sum(int(c) * w for c, w in zip(body, weights)) % 11]


def db_conn():
    import pymysql
    from config import DB_CONFIG
    return pymysql.connect(cursorclass=pymysql.cursors.DictCursor, autocommit=True, **DB_CONFIG)


def station_id(name):
    conn = db_conn()
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM stations WHERE name=%s", (name,))
        row = cur.fetchone()
    conn.close()
    return row["id"] if row else None


def cleanup_train(train_no):
    try:
        conn = db_conn()
        with conn.cursor() as cur:
            cur.execute("DELETE FROM trains WHERE train_no=%s", (train_no,))
        conn.close()
        print(f"[INFO] 已清理测试车次 {train_no}")
    except Exception as exc:
        print(f"[INFO] 测试车次 {train_no} 清理失败：{exc}")


def summary():
    print("\n" + "=" * 46)
    if FAILS:
        print(f"失败 {len(FAILS)} 项：{', '.join(FAILS)}")
        sys.exit(1)
    print("全部检查通过")


def main():
    s = requests.Session()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    print(f"[INFO] 测试日期 {tomorrow}")

    r = s.get(f"{BASE}/", timeout=15)
    check("首页", r.status_code == 200 and "铁路畅行" in r.text, f"HTTP {r.status_code}")

    r = s.get(f"{BASE}/healthz", timeout=15)
    check("健康检查", r.status_code == 200 and r.json().get("status") == "ok")

    r = s.get(f"{BASE}/station", timeout=15)
    check("选站页", r.status_code == 200 and "station-search" in r.text, f"HTTP {r.status_code}")

    r = s.get(f"{BASE}/api/station-search", params={"q": "武汉"}, timeout=15)
    check("选站搜索接口", r.status_code == 200 and "武汉" in r.text, f"HTTP {r.status_code}")

    wuhan, shanghai = station_id("武汉"), station_id("上海虹桥")
    check("车站数据存在", bool(wuhan and shanghai), f"武汉={wuhan} 上海虹桥={shanghai}")
    if not (wuhan and shanghai):
        summary()
        return

    r = s.get(f"{BASE}/search", params={"from": wuhan, "to": shanghai, "date": tomorrow}, timeout=25)
    cards = re.findall(r"/train/(\d+)\?fs=\d+&(?:amp;)?ts=\d+", r.text)
    check("区间查票", r.status_code == 200 and len(cards) > 0, f"{len(cards)} 趟")
    if not cards:
        print(r.text[:800])
        summary()
        return

    m = re.search(r"/train/(\d+)\?fs=(\d+)&(?:amp;)?ts=(\d+)", r.text)
    trip_id, fs, ts = m.group(1), m.group(2), m.group(3)

    # ---- 同城车站互查（武汉 → 汉口）+ 只返回未发车 ----
    hankou = station_id("汉口")
    r = s.get(f"{BASE}/search", params={"from": wuhan, "to": hankou, "date": tomorrow}, timeout=25)
    same = re.findall(r"/train/\d+\?fs=\d+&(?:amp;)?ts=\d+", r.text)
    check("同城车站可查（武汉→汉口）", r.status_code == 200 and len(same) > 0, f"{len(same)} 趟")

    wuhandong = station_id("武汉东")
    r = s.get(f"{BASE}/search", params={"from": wuhandong, "to": wuhandong, "date": tomorrow}, timeout=25)
    check(
        "环线查询（武汉东→武汉东）",
        r.status_code == 200 and "同站查询只匹配环线车次" in r.text and "环线" in r.text,
    )

    r = s.get(
        f"{BASE}/search",
        params={"from": wuhan, "to": hankou, "date": date.today().isoformat()},
        timeout=25,
    )
    now_hm = datetime.now().strftime("%H:%M")
    times = re.findall(
        r'class="train-no">[^<]+<[\s\S]{0,240}?<strong>(\d{2}:\d{2})</strong>', r.text
    )
    check(
        "今天的车次只显示未发车",
        r.status_code == 200 and all(t >= now_hm for t in times),
        f"现在 {now_hm}，最早 {times[0] if times else '无'}",
    )

    r = s.get(f"{BASE}/train/{trip_id}", params={"fs": fs, "ts": ts}, timeout=15)
    check("区间车次详情", r.status_code == 200 and "区间票" in r.text and "stops-toggle" in r.text,
          f"HTTP {r.status_code}")
    seat_types = re.findall(r'seat_type=(\w+)', r.text)
    check("详情含可售席别", bool(seat_types), f"{len(seat_types)} 个")
    seat_type = seat_types[-1] if seat_types else "second"

    r = s.get(f"{BASE}/orders/", allow_redirects=False, timeout=15)
    check("未登录拦截", r.status_code in (301, 302) and "/auth/login" in r.headers.get("Location", ""))

    r = s.post(f"{BASE}/auth/login", data={"username": "zhangsan", "password": "123456"},
               allow_redirects=True, timeout=15)
    check("乘客登录", r.status_code == 200 and "张三" in r.text, f"HTTP {r.status_code}")

    r = s.get(f"{BASE}/orders/checkout/{trip_id}",
              params={"seat_type": seat_type, "fs": fs, "ts": ts}, timeout=15)
    check("确认订单页", r.status_code == 200 and "乘车人信息" in r.text, f"HTTP {r.status_code}")

    r = s.post(f"{BASE}/orders/create", data={
        "trip_id": trip_id, "seat_type": seat_type, "fs": fs, "ts": ts,
        "passenger_name": "张三", "passenger_id_card": valid_id(), "passenger_phone": "13900000001",
    }, allow_redirects=True, timeout=20)
    order_ids = re.findall(r"/orders/(\d+)/pay", r.text)
    check("提交区间订单", r.status_code == 200 and bool(order_ids), f"HTTP {r.status_code}")
    if not order_ids:
        print(r.text[:800])
        summary()
        return
    order_id = order_ids[0]

    r = s.post(f"{BASE}/orders/{order_id}/pay", allow_redirects=True, timeout=15)
    check("支付订单", "已支付" in r.text or "支付成功" in r.text, f"HTTP {r.status_code}")

    r = s.get(f"{BASE}/orders/{order_id}", timeout=15)
    conn = db_conn()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT ofs.name AS fname, ots.name AS tname FROM orders o"
            " LEFT JOIN stations ofs ON ofs.id=o.from_station_id"
            " LEFT JOIN stations ots ON ots.id=o.to_station_id WHERE o.id=%s",
            (order_id,),
        )
        segnames = cur.fetchone()
    conn.close()
    r = s.get(f"{BASE}/orders/{order_id}", timeout=15)
    check(
        "订单详情显示区间站",
        r.status_code == 200
        and bool(segnames)
        and segnames["fname"] in r.text
        and segnames["tname"] in r.text,
        f"{segnames}",
    )

    r = s.post(f"{BASE}/orders/{order_id}/refund", allow_redirects=True, timeout=15)
    check("申请退票", "已退款" in r.text, f"HTTP {r.status_code}")

    r = s.get(f"{BASE}/orders/", timeout=15)
    check("我的订单列表", r.status_code == 200 and "我的车票" in r.text)

    r = s.get(f"{BASE}/auth/profile", timeout=15)
    check("个人中心", r.status_code == 200 and "实名信息" in r.text)

    a = requests.Session()
    r = a.post(f"{BASE}/auth/login", data={"username": "admin", "password": "admin123"},
               allow_redirects=True, timeout=15)
    check("管理员登录", r.status_code == 200)

    for path, keyword in [("/admin/", "管理后台"), ("/admin/trains", "车次管理"),
                          ("/admin/trips", "开行日期"), ("/admin/orders", "订单管理"),
                          ("/admin/stations", "车站管理")]:
        r = a.get(f"{BASE}{path}", timeout=30)
        check(f"后台页面 {path}", r.status_code == 200 and keyword in r.text, f"HTTP {r.status_code}")

    p1 = a.get(f"{BASE}/admin/trains", timeout=30)
    p2 = a.get(f"{BASE}/admin/trains", params={"page": 2}, timeout=30)
    n1 = set(re.findall(r"/admin/trains/(\d+)/edit", p1.text))
    n2 = set(re.findall(r"/admin/trains/(\d+)/edit", p2.text))
    check("车次分页生效", bool(n1) and bool(n2) and not (n1 & n2), f"第1页{len(n1)}条 第2页{len(n2)}条")
    check("车次分页控件", "pager" in p1.text and "共 " in p1.text)

    r = a.get(f"{BASE}/admin/trains", params={"q": "G1"}, timeout=30)
    check("车次搜索", r.status_code == 200 and "关键词「G1」" in r.text, f"HTTP {r.status_code}")

    r = a.get(f"{BASE}/admin/stations", params={"q": "武汉"}, timeout=30)
    check("车站搜索", r.status_code == 200 and "武汉" in r.text, f"HTTP {r.status_code}")

    r = a.get(f"{BASE}/admin/trips", params={"date": "2026-12-05", "page": 2}, timeout=30)
    check("开行页按日期翻页", r.status_code == 200 and "2026-12-05" in r.text, f"HTTP {r.status_code}")

    r = s.get(f"{BASE}/admin/", allow_redirects=True, timeout=15)
    check("乘客访问后台被拦截", "该页面仅管理员可访问" in r.text)

    new_no = "T" + str(int(time.time()) % 100000)
    mid = station_id("南京南")
    r = a.post(f"{BASE}/admin/trains/new", data={
        "train_no": new_no, "train_type": "高铁",
        "from_station_id": wuhan, "to_station_id": shanghai,
        "depart_time": "07:30", "arrive_time": "13:10",
        "price_second": "520", "total_second": "200",
        "stop_station_id[]": [str(mid or "")], "stop_arrive[]": ["10:20"],
        "stop_depart[]": ["10:24"], "stop_minutes[]": ["4"],
    }, allow_redirects=True, timeout=25)
    check("后台新增车次", r.status_code == 200 and "车次已保存" in r.text, f"HTTP {r.status_code}")

    r = a.post(f"{BASE}/admin/trips/generate", data={"start_date": tomorrow, "days": 1},
               allow_redirects=True, timeout=90)
    check("后台生成开行记录", r.status_code == 200, f"HTTP {r.status_code}")

    # 结果分页后新车次可能不在第一页，逐页找
    found = ""
    for pg in range(1, 11):
        rp = requests.get(f"{BASE}/search",
                          params={"from": wuhan, "to": shanghai, "date": tomorrow, "page": pg},
                          timeout=25)
        if new_no in rp.text:
            found = rp.text
            break
        if "pager-info" not in rp.text:
            break
    check("新车次出现在区间结果", bool(found))

    block = found.split(new_no)[1] if found else ""
    trip_match = re.search(r"/train/(\d+)", block)
    if trip_match:
        a.post(f"{BASE}/admin/trips/{trip_match.group(1)}/toggle", allow_redirects=True, timeout=15)
        still = False
        for pg in range(1, 11):
            r2 = requests.get(f"{BASE}/search",
                             params={"from": wuhan, "to": shanghai, "date": tomorrow, "page": pg},
                             timeout=25)
            if new_no in r2.text:
                still = True
                break
            if "pager-info" not in r2.text:
                break
        check("停售后不再出现", not still)
    else:
        check("定位新车次 trip_id", False, "未在结果中找到链接")

    cleanup_train(new_no)
    summary()


if __name__ == "__main__":
    main()
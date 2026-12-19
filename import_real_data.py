# -*- coding: utf-8 -*-
"""把 crecc.com 抓取的真实车次数据导入 train_ticket。

用法：python import_real_data.py
数据来源：_trains_detail.json（由 _scrape2_all.py 生成）
会重建数据库，写入：车站、车次、经停站、席别票价、12/1-12/30 每日开行与余票、演示账号。
"""
import json
import random
import re
from datetime import date, timedelta
from decimal import Decimal

import pymysql
from werkzeug.security import generate_password_hash

from config import DB_CONFIG

SRC = "_trains_detail.json"
SQL_FILE = "sql/schema.sql"
START = date(2026, 12, 1)
END = date(2027, 1, 31)

# 站点票价名称 -> 系统席别代码
SEAT_MAP = {
    "商务座": "business",
    "一等座": "first",
    "二等座": "second",
    "软卧": "soft_sleeper",
    "高级软卧": "soft_sleeper",
    "硬卧": "hard_sleeper",
    "硬座": "hard_seat",
}
SEAT_TOTAL = {"business": 20, "first": 60, "second": 480,
              "soft_sleeper": 24, "hard_sleeper": 66, "hard_seat": 300}
TYPE_MAP = {"高铁": "高铁", "动车": "动车", "城际动车": "动车",
            "快速": "普快", "直达特快": "普快", "特快": "普快", "旅游列车": "普快"}

# 站名 -> 城市（多站城市与特殊命名）
CITY_FIX = {
    "武汉": "武汉", "汉口": "武汉", "武昌": "武汉", "武汉东": "武汉", "武汉天河机场": "武汉",
    "上海虹桥": "上海", "上海南": "上海", "上海西": "上海", "上海": "上海",
    "广州白云": "广州", "广州东": "广州", "广州南": "广州", "广州北": "广州", "广州": "广州",
    "北京南": "北京", "北京西": "北京", "北京北": "北京", "北京朝阳": "北京",
    "北京丰台": "北京", "北京大兴": "北京", "北京": "北京", "北京城市副中心": "北京",
    "深圳北": "深圳", "深圳东": "深圳", "深圳西": "深圳", "深圳坪山": "深圳", "深圳机场北": "深圳",
    "成都东": "成都", "成都南": "成都", "成都西": "成都", "成都龙泉驿": "成都", "成都天府": "成都",
    "重庆北": "重庆", "重庆西": "重庆", "重庆东": "重庆", "重庆沙坪坝": "重庆", "重庆": "重庆",
    "天津南": "天津", "天津西": "天津", "天津": "天津",
    "南京南": "南京", "南京": "南京", "南京北": "南京",
    "杭州东": "杭州", "杭州南": "杭州", "杭州西": "杭州", "杭州": "杭州",
    "西安北": "西安", "西安": "西安", "西安南": "西安",
    "郑州东": "郑州", "郑州": "郑州", "郑州航空港": "郑州",
    "长沙南": "长沙", "长沙": "长沙", "长沙西": "长沙",
    "济南西": "济南", "济南": "济南", "济南东": "济南",
    "青岛北": "青岛", "青岛": "青岛", "青岛西": "青岛",
    "合肥南": "合肥", "合肥": "合肥", "合肥北城": "合肥",
    "南昌西": "南昌", "南昌": "南昌", "南昌东": "南昌",
    "福州南": "福州", "福州": "福州",
    "厦门北": "厦门", "厦门": "厦门",
    "昆明南": "昆明", "昆明": "昆明",
    "贵阳北": "贵阳", "贵阳": "贵阳", "贵阳东": "贵阳",
    "南宁东": "南宁", "南宁": "南宁",
    "哈尔滨西": "哈尔滨", "哈尔滨": "哈尔滨", "哈尔滨东": "哈尔滨", "哈尔滨北": "哈尔滨",
    "长春西": "长春", "长春": "长春",
    "沈阳北": "沈阳", "沈阳": "沈阳", "沈阳南": "沈阳",
    "大连北": "大连", "大连": "大连",
    "石家庄": "石家庄", "石家庄北": "石家庄",
    "太原南": "太原", "太原": "太原",
    "呼和浩特东": "呼和浩特", "呼和浩特": "呼和浩特",
    "兰州西": "兰州", "兰州": "兰州",
    "西宁": "西宁",
    "银川": "银川",
    "乌鲁木齐": "乌鲁木齐",
    "拉萨": "拉萨",
    "海口东": "海口", "海口": "海口", "美兰": "海口",
    "三亚": "三亚",
    "苏州北": "苏州", "苏州": "苏州", "苏州园区": "苏州", "苏州新区": "苏州",
    "无锡东": "无锡", "无锡": "无锡", "无锡新区": "无锡",
    "常州北": "常州", "常州": "常州",
    "徐州东": "徐州", "徐州": "徐州",
    "宁波": "宁波", "宁波东": "宁波",
    "温州南": "温州", "温州": "温州",
    "义乌": "金华", "金华南": "金华", "金华": "金华",
    "洛阳龙门": "洛阳", "洛阳": "洛阳", "洛阳东": "洛阳",
    "开封北": "开封", "开封": "开封",
    "南阳东": "南阳", "南阳": "南阳",
    "襄阳东": "襄阳", "襄阳": "襄阳",
    "宜昌东": "宜昌", "宜昌": "宜昌", "宜昌北": "宜昌",
    "荆州": "荆州",
    "黄冈东": "黄冈", "黄冈西": "黄冈", "黄冈": "黄冈", "黄冈站": "黄冈",
    "黄石北": "黄石", "黄石": "黄石", "黄石东": "黄石",
    "鄂州": "鄂州", "鄂州东": "鄂州", "鄂州站": "鄂州",
    "咸宁北": "咸宁", "咸宁": "咸宁",
    "孝感北": "孝感", "孝感": "孝感", "孝感东": "孝感",
    "十堰东": "十堰", "十堰": "十堰",
    "恩施": "恩施",
    "随州": "随州", "随州南": "随州",
    "岳阳东": "岳阳", "岳阳": "岳阳",
    "株洲西": "株洲", "株洲": "株洲",
    "湘潭北": "湘潭", "湘潭": "湘潭",
    "衡阳东": "衡阳", "衡阳": "衡阳",
    "郴州西": "郴州", "郴州": "郴州",
    "常德": "常德",
    "怀化南": "怀化", "怀化": "怀化",
    "深圳": "深圳",
    "珠海": "珠海",
    "佛山": "佛山", "佛山西": "佛山",
    "东莞": "东莞", "东莞东": "东莞", "虎门": "东莞",
    "中山": "中山", "中山北": "中山",
    "惠州": "惠州", "惠州南": "惠州", "惠州北": "惠州",
    "江门": "江门", "江门东": "江门",
    "湛江": "湛江", "湛江西": "湛江",
    "茂名": "茂名",
    "肇庆": "肇庆", "肇庆东": "肇庆",
    "汕头": "汕头",
    "桂林北": "桂林", "桂林": "桂林", "桂林西": "桂林",
    "柳州": "柳州",
    "北海": "北海",
    "绵阳": "绵阳",
    "德阳": "德阳",
    "南充": "南充", "南充北": "南充",
    "宜宾": "宜宾", "宜宾西": "宜宾",
    "泸州": "泸州",
    "乐山": "乐山",
    "遵义": "遵义", "遵义南": "遵义",
    "大理": "大理",
    "丽江": "丽江",
    "曲靖": "曲靖", "曲靖北": "曲靖",
    "宝鸡": "宝鸡", "宝鸡南": "宝鸡",
    "咸阳": "咸阳", "咸阳秦都": "咸阳",
    "汉中": "汉中",
    "安康": "安康",
    "天水": "天水", "天水南": "天水",
    "嘉峪关": "嘉峪关", "嘉峪关南": "嘉峪关",
    "包头": "包头", "包头东": "包头",
    "鄂尔多斯": "鄂尔多斯",
    "大同": "大同", "大同南": "大同",
    "临汾": "临汾", "临汾西": "临汾",
    "运城": "运城", "运城北": "运城",
    "长治": "长治", "长治东": "长治",
    "晋城": "晋城", "晋城东": "晋城",
    "唐山": "唐山", "唐山北": "唐山",
    "保定": "保定", "保定东": "保定",
    "廊坊": "廊坊", "廊坊北": "廊坊",
    "沧州": "沧州", "沧州西": "沧州",
    "邯郸": "邯郸", "邯郸东": "邯郸",
    "邢台": "邢台", "邢台东": "邢台",
    "秦皇岛": "秦皇岛",
    "张家口": "张家口", "张家口南": "张家口",
    "承德": "承德", "承德南": "承德",
    "衡水": "衡水", "衡水北": "衡水",
    "淄博": "淄博", "淄博北": "淄博",
    "潍坊": "潍坊", "潍坊北": "潍坊",
    "烟台": "烟台", "烟台南": "烟台",
    "威海": "威海", "威海北": "威海",
    "临沂": "临沂", "临沂北": "临沂",
    "济宁": "济宁", "济宁北": "济宁",
    "泰安": "泰安",
    "德州": "德州", "德州东": "德州",
    "聊城": "聊城", "聊城西": "聊城",
    "滨州": "滨州",
    "菏泽": "菏泽", "菏泽东": "菏泽",
    "枣庄": "枣庄", "枣庄西": "枣庄",
    "日照": "日照", "日照西": "日照",
    "东营": "东营",
    "鞍山": "鞍山", "鞍山西": "鞍山",
    "抚顺": "抚顺", "抚顺北": "抚顺",
    "本溪": "本溪",
    "丹东": "丹东",
    "锦州": "锦州", "锦州南": "锦州",
    "营口": "营口", "营口东": "营口",
    "阜新": "阜新",
    "辽阳": "辽阳",
    "盘锦": "盘锦", "盘锦北": "盘锦",
    "铁岭": "铁岭", "铁岭西": "铁岭",
    "朝阳": "朝阳", "朝阳南": "朝阳",
    "葫芦岛": "葫芦岛", "葫芦岛北": "葫芦岛",
    "吉林": "吉林",
    "四平": "四平", "四平东": "四平",
    "通化": "通化",
    "白山": "白山",
    "松原": "松原",
    "白城": "白城",
    "延吉": "延边", "延吉西": "延边",
    "齐齐哈尔": "齐齐哈尔", "齐齐哈尔南": "齐齐哈尔",
    "牡丹江": "牡丹江",
    "佳木斯": "佳木斯",
    "大庆": "大庆", "大庆西": "大庆",
    "伊春": "伊春",
    "鸡西": "鸡西",
    "鹤岗": "鹤岗",
    "双鸭山": "双鸭山",
    "七台河": "七台河",
    "绥化": "绥化",
    "黑河": "黑河",
    "芜湖": "芜湖",
    "蚌埠": "蚌埠", "蚌埠南": "蚌埠",
    "阜阳": "阜阳", "阜阳西": "阜阳",
    "安庆": "安庆", "安庆西": "安庆",
    "黄山": "黄山", "黄山北": "黄山",
    "六安": "六安",
    "九江": "九江",
    "赣州": "赣州", "赣州西": "赣州",
    "上饶": "上饶",
    "宜春": "宜春", "宜春西": "宜春",
    "吉安": "吉安", "吉安西": "吉安",
    "莆田": "莆田",
    "泉州": "泉州", "泉州东": "泉州",
    "漳州": "漳州",
    "龙岩": "龙岩",
    "三明": "三明", "三明北": "三明",
    "南平": "南平", "南平北": "南平",
    "宁德": "宁德",
    "襄阳": "襄阳",
    "南通": "南通", "南通西": "南通",
    "扬州": "扬州", "扬州东": "扬州",
    "镇江": "镇江", "镇江南": "镇江",
    "盐城": "盐城", "盐城北": "盐城",
    "淮安": "淮安", "淮安东": "淮安",
    "连云港": "连云港", "连云港东": "连云港",
    "泰州": "泰州",
    "宿迁": "宿迁",
    "嘉兴": "嘉兴", "嘉兴南": "嘉兴",
    "湖州": "湖州",
    "绍兴": "绍兴", "绍兴北": "绍兴",
    "台州": "台州", "台州西": "台州",
    "金华": "金华",
    "衢州": "衢州",
    "丽水": "丽水",
    "舟山": "舟山",
}

STRIP = ("东南西北", "站")


def station_city(name):
    if name in CITY_FIX:
        return CITY_FIX[name]
    base = name
    for _ in range(2):
        if base and base[-1] in "东南西北":
            base = base[:-1]
    if base.endswith("站"):
        base = base[:-1]
    return base or name


def parse_minutes(s):
    if not s:
        return None
    h = re.search(r"(\d+)\s*小时", s)
    m = re.search(r"(\d+)\s*分钟?", s)
    total = 0
    if h:
        total += int(h.group(1)) * 60
    if m:
        total += int(m.group(1))
    return total or None


def parse_hhmm(s):
    m = re.search(r"(\d{1,2}):(\d{2})", s or "")
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


def hhmm_min(s):
    m = re.search(r"(\d{1,2}):(\d{2})", s or "")
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def bulk(cur, table, cols, rows, chunk=1500):
    if not rows:
        return
    col_sql = ",".join(cols)
    ph = "(" + ",".join(["%s"] * len(cols)) + ")"
    for i in range(0, len(rows), chunk):
        part = rows[i:i + chunk]
        sql = f"INSERT INTO {table} ({col_sql}) VALUES " + ",".join([ph] * len(part))
        args = []
        for r in part:
            args.extend(r)
        cur.execute(sql, args)


def run_schema():
    with open(SQL_FILE, encoding="utf-8") as f:
        sql = f.read()
    stmts = [s.strip() for s in sql.split(";") if s.strip()]
    conn = pymysql.connect(cursorclass=pymysql.cursors.DictCursor, autocommit=True,
                           **{k: v for k, v in DB_CONFIG.items() if k != "database"})
    try:
        with conn.cursor() as cur:
            for s in stmts:
                cur.execute(s)
    finally:
        conn.close()


def clear_demo_data(conn):
    """schema.sql 里带了演示车站/车次，导入真实数据前先清空。"""
    tables = ["orders", "station_history", "trip_seats", "trips", "train_stops",
              "train_seats", "trains", "stations", "users"]
    with conn.cursor() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for t in tables:
            cur.execute(f"TRUNCATE TABLE {t}")
        cur.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()


def main():
    raw = json.load(open(SRC, encoding="utf-8"))
    run_schema()
    print("[1/5] 建表完成")

    conn = pymysql.connect(cursorclass=pymysql.cursors.DictCursor, autocommit=False, **DB_CONFIG)
    clear_demo_data(conn)
    cur = conn.cursor()

    # ---------- 账号 ----------
    users = [
        ("admin", "admin123", "系统管理员", "", "13800000000", "admin", 0),
        ("zhangsan", "123456", "张三", "110101199003074519", "13900000001", "passenger", 1500),
        ("lisi", "123456", "李四", "310104199512010017", "13900000002", "passenger", 800),
    ]
    bulk(cur, "users", ["username", "password_hash", "real_name", "id_card", "phone", "role", "balance"],
         [(u[0], generate_password_hash(u[1]), u[2], u[3], u[4], u[5], Decimal(u[6])) for u in users])
    print("[2/5] 账号写入完成")

    # ---------- 车站 ----------
    names = set()
    for t in raw.values():
        names.add(t["from_station"])
        names.add(t["to_station"])
        for s in t["stops"]:
            names.add(s["station"])
    names.discard("")
    station_names = sorted(names)
    station_id = {n: i + 1 for i, n in enumerate(station_names)}
    bulk(cur, "stations", ["id", "name", "city", "code"],
         [(station_id[n], n, station_city(n), "") for n in station_names])
    print(f"[3/5] 车站 {len(station_names)} 个")

    # ---------- 车次 / 经停 / 席别 ----------
    train_rows, stop_rows, seat_rows = [], [], []
    train_id = 0
    stop_id = 0
    seat_id = 0
    skipped_no_price = 0
    for no in sorted(raw):
        d = raw[no]
        prices = {}
        for label, value in d["prices"].items():
            code = SEAT_MAP.get(label)
            if code and code not in prices:
                prices[code] = value
        if not prices:
            skipped_no_price += 1
            continue
        stops = d["stops"]
        if len(stops) < 2:
            continue
        duration = parse_minutes(d["duration_text"])
        if not duration:
            last = stops[-1]["run_minutes"]
            duration = last if last else 60

        train_id += 1
        train_rows.append((
            train_id, no, TYPE_MAP.get(d["train_type"].split(" ")[0], "普快"),
            station_id[d["from_station"]], station_id[d["to_station"]],
            parse_hhmm(d["from_time"]) or "00:00",
            parse_hhmm(d["to_time"]) or "00:00",
            duration,
        ))
        prev_run = 0
        for i, s in enumerate(stops, 1):
            run = 0 if i == 1 else (s["run_minutes"] if s["run_minutes"] is not None else prev_run + 20)
            if i > 1 and run <= prev_run:
                run = prev_run + 5
            prev_run = run
            stop_id += 1
            stay = 0
            if s["arrive"] and s["depart"]:
                delta = (hhmm_min(s["depart"]) or 0) - (hhmm_min(s["arrive"]) or 0)
                stay = delta if delta >= 0 else delta + 1440
            stop_rows.append((
                stop_id, train_id, station_id[s["station"]], i,
                s["arrive"] or None, s["depart"] or None,
                stay,
                run,
            ))
        for code, price in prices.items():
            seat_id += 1
            seat_rows.append((seat_id, train_id, code, Decimal(str(price)), SEAT_TOTAL[code]))

    bulk(cur, "trains", ["id", "train_no", "train_type", "from_station_id", "to_station_id",
                         "depart_time", "arrive_time", "duration_min"], train_rows)
    bulk(cur, "train_stops", ["id", "train_id", "station_id", "stop_order",
                              "arrive_time", "depart_time", "stop_minutes", "run_minutes"], stop_rows)
    bulk(cur, "train_seats", ["id", "train_id", "seat_type", "price", "total"], seat_rows)
    print(f"[4/5] 车次 {len(train_rows)}，经停 {len(stop_rows)}，席别 {len(seat_rows)}，"
          f"跳过无票价车次 {skipped_no_price}")

    # ---------- 开行记录 + 余票 ----------
    days = (END - START).days + 1
    trip_rows, inv_rows = [], []
    trip_id = 0
    inv_id = 0
    seat_by_train = {}
    for sid, tid, code, price, total in seat_rows:
        seat_by_train.setdefault(tid, []).append((code, price, total))
    rnd = random.Random(20261201)
    for tid, _, _, _, _, _, _, _ in train_rows:
        seats = seat_by_train.get(tid, [])
        for k in range(days):
            trip_id += 1
            trip_rows.append((trip_id, tid, START + timedelta(days=k)))
            for code, price, total in seats:
                inv_id += 1
                inv_rows.append((inv_id, trip_id, code, price, total, total))
    bulk(cur, "trips", ["id", "train_id", "travel_date"], trip_rows)
    bulk(cur, "trip_seats", ["id", "trip_id", "seat_type", "price", "total", "remaining"], inv_rows)
    print(f"[5/5] 开行记录 {len(trip_rows)}（{START}~{END}），余票行 {len(inv_rows)}")

    conn.commit()
    cur.close()
    conn.close()
    print("完成。启动：python wsgi.py  访问 http://127.0.0.1:5000")


if __name__ == "__main__":
    main()

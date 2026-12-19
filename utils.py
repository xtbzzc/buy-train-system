# -*- coding: utf-8 -*-
"""通用工具：权限装饰器、车次时刻计算、座位号生成、模板过滤器。"""
import random
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from functools import wraps

from flask import flash, redirect, request, session, url_for

from config import QUIET_CAR, SEAT_COLUMNS, SLEEPER_BERTHS


# ---------------- 权限 ----------------
def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            flash("请先登录后再继续操作", "warning")
            nxt = request.full_path if request.method == "GET" else None
            return redirect(url_for("auth.login", next=nxt))
        return view(*args, **kwargs)

    return wrapper


def admin_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            flash("请先登录", "warning")
            return redirect(url_for("auth.login"))
        if session.get("role") != "admin":
            flash("该页面仅管理员可访问", "error")
            return redirect(url_for("main.index"))
        return view(*args, **kwargs)

    return wrapper


# ---------------- 时间 ----------------
def minutes_between(depart, arrive):
    """按 HH:MM 字符串计算历时（分钟），跨零点按次日到达处理。"""
    d = datetime.strptime(depart, "%H:%M")
    a = datetime.strptime(arrive, "%H:%M")
    diff = int((a - d).total_seconds() // 60)
    if diff <= 0:
        diff += 24 * 60
    return diff


def add_minutes(hhmm, minutes):
    """在 HH:MM 基础上加分钟，返回 HH:MM（跨天自动回绕）。"""
    base = datetime.strptime(hhmm, "%H:%M") + timedelta(minutes=minutes)
    return base.strftime("%H:%M")


def fmt_duration(minutes):
    """历时展示：超过一天显示「N天H小时MM分」，跨零点不再被压成几分钟。"""
    if minutes is None:
        return "-"
    m = int(minutes)
    if m >= 1440:
        days, rest = divmod(m, 1440)
        if _is_en():
            return f"{days}d {rest // 60}h {rest % 60:02d}m"
        return f"{days}天{rest // 60}小时{rest % 60:02d}分"
    if _is_en():
        return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m}m"
    return f"{m // 60}小时{m % 60:02d}分" if m >= 60 else f"{m}分"


MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
             "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
WEEKDAYS_EN = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _is_en():
    """当前是否处于外籍版（英文界面）。"""
    try:
        from flask import session
        return session.get("variant") == "foreign"
    except Exception:
        return False


def time_to_seconds(value):
    """把 MySQL TIME 值（datetime.time 或 timedelta）转成当天的秒数。"""
    if isinstance(value, timedelta):
        return value.seconds
    if hasattr(value, "hour"):
        return value.hour * 3600 + value.minute * 60 + value.second
    parts = str(value).split(":")
    return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2] if len(parts) > 2 else 0)


def departure_dt(travel_date, depart_time):
    """乘车日期 + 发车时刻 -> 完整发车时间点。"""
    if isinstance(travel_date, str):
        travel_date = datetime.strptime(travel_date, "%Y-%m-%d").date()
    sec = time_to_seconds(depart_time)
    return datetime.combine(travel_date, datetime.min.time()) + timedelta(seconds=sec)


def crosses_midnight(depart_time, arrive_time):
    """到达时刻不晚于发车时刻 => 次日到达。"""
    return time_to_seconds(arrive_time) <= time_to_seconds(depart_time)


# ---------------- 区间（经停站）票价 ----------------
def segment_ratio(seg_minutes, full_minutes):
    """区间运行时间 / 全程运行时间，用于票价折算。"""
    if not seg_minutes or not full_minutes or full_minutes <= 0:
        return Decimal("1")
    return Decimal(int(seg_minutes)) / Decimal(int(full_minutes))


def segment_price(full_price, ratio, train_type=None):
    """全程票价 × 区间占比。

    取整口径与 12306 展示保持一致：
      * 高铁/动车：取整到元（不出现小数，如 60.8 -> 61）
      * 普快（绿皮）：取到 0.5 元（如 40.8 -> 41.0、40.2 -> 40.0）
    最低 1 元。
    """
    if full_price is None:
        return None
    price = Decimal(str(full_price)) * ratio
    if train_type == "普快":
        # 普快（绿皮）取到 0.5 的整倍数
        price = (price * 2).quantize(Decimal("1"), rounding=ROUND_HALF_UP) / 2
    else:
        # 高铁/动车，以及未知车种：一律取整到元，避免出现 60.8 这类小数
        price = price.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return max(price, Decimal("1"))


def day_label(board_run, alight_run):
    """区间到达相对上车的天数标签：'' / '次日' / '第三日'。"""
    if board_run is None or alight_run is None:
        return ""
    diff = int(alight_run) // 1440 - int(board_run) // 1440
    return {0: "", 1: "次日", 2: "第三日", 3: "第四日"}.get(diff, "")


def available_dates(days=14):
    """可选乘车日期：今天起 N 天。"""
    today = date.today()
    return [
        {
            "value": (today + timedelta(days=i)).isoformat(),
            "label": (today + timedelta(days=i)).strftime("%m-%d"),
            "week": "周" + "一二三四五六日"[(today + timedelta(days=i)).weekday()],
        }
        for i in range(days)
    ]


def dates_until(end_date, min_days=14):
    """可选乘车日期：今天到指定结束日期，至少保留 min_days 天。"""
    today = date.today()
    if isinstance(end_date, str):
        end_date = datetime.strptime(end_date, "%Y-%m-%d").date()
    days = (end_date - today).days + 1
    return available_dates(max(days, min_days))

def weekday_cn(d):
    if isinstance(d, str):
        d = datetime.strptime(d, "%Y-%m-%d").date()
    return "周" + "一二三四五六日"[d.weekday()]


# ---------------- 订单与座位 ----------------
def make_order_no():
    now = datetime.now()
    return now.strftime("%Y%m%d%H%M%S") + f"{now.microsecond // 1000:03d}" + f"{random.randint(100, 999)}"


# 各席别的车厢数（用于随机选车厢）
CAR_RANGE = {
    "business": 2,
    "first": 4,
    "second": 8,
    "hard_seat": 8,
    "hard_sleeper": 6,
    "soft_sleeper": 4,
}


def allocate_seat(seat_type, sold_index=None, car_no=None, quiet=False):
    """随机生成座位号，形如 06车12F 或 08车05号下铺。

    座位不再按售出顺序排（01车01A、01车01B…），而是在该席别的
    车厢/排/列范围内随机取；quiet=True 时落在静音车厢。
    唯一性由调用方查库重试保证。
    """
    cars = CAR_RANGE.get(seat_type, 8)
    if seat_type in ("soft_sleeper", "hard_sleeper"):
        per_car = 24 if seat_type == "soft_sleeper" else 66
        rows = per_car // (2 if seat_type == "soft_sleeper" else 3)
        car = QUIET_CAR if quiet else random.randint(1, cars)
        row = random.randint(1, rows)
        berth = random.choice(SLEEPER_BERTHS)
        return f"{car:02d}车{row:02d}号{berth}"
    cols = SEAT_COLUMNS.get(seat_type, SEAT_COLUMNS["second"])
    car = QUIET_CAR if quiet else random.randint(1, cars)
    row = random.randint(1, 17)
    col = random.choice(cols)
    return f"{car:02d}车{row:02d}{col}"


def mask_id_card(id_card):
    if not id_card or len(id_card) < 8:
        return id_card or ""
    return f"{id_card[:4]}********{id_card[-4:]}"


def mask_phone(phone):
    if not phone or len(phone) < 7:
        return phone or ""
    return f"{phone[:3]}****{phone[-4:]}"


def validate_id_card(id_card):
    """18 位身份证校验（含校验位）。"""
    if not id_card or len(id_card) != 18:
        return False
    weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    codes = "10X98765432"
    if not id_card[:17].isdigit():
        return False
    total = sum(int(c) * w for c, w in zip(id_card[:17], weights))
    return codes[total % 11] == id_card[17].upper()


# ---------------- 模板过滤器 ----------------
def money(value):
    """金额展示：整数元不显示小数（12306 票价口径），有角分才保留 1 位。"""
    if value is None:
        return "0"
    d = Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if d == d.to_integral_value():
        return f"{int(d)}"
    return f"{d:.1f}"


def hhmm(value):
    if value is None:
        return "--:--"
    if isinstance(value, timedelta):
        total = int(value.total_seconds())
        return f"{total // 3600:02d}:{total % 3600 // 60:02d}"
    if isinstance(value, (datetime,)):
        return value.strftime("%H:%M")
    return str(value)[:5]


def date_cn(value):
    if not value:
        return "-"
    if isinstance(value, str):
        value = datetime.strptime(value, "%Y-%m-%d").date()
    if _is_en():
        return f"{MONTHS_EN[value.month - 1]} {value.day} {WEEKDAYS_EN[value.weekday()]}"
    return f"{value.month}月{value.day}日 {weekday_cn(value)}"

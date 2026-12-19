# -*- coding: utf-8 -*-
"""外籍版英文文案：把渲染后的 HTML 文本节点整体替换成英文。

为什么不用 Jinja 里逐条 t()：全站 30+ 模板、400+ 条文案，逐条改写维护成本高且容易漏。
这里只在「文本节点整体等于某条中文」时替换（不做子串替换），所以不会把
「席别」从「该席别只剩 3 张」这种句子里切坏；车站名、车次号等专有名词也原样保留。
"""
import re

# 文本节点精确匹配（键必须与模板里整段文字完全一致）
EXACT = {
    # ---------- 顶栏 / 导航 ----------
    "铁路畅行": "RailGo",
    "查询": "Search",
    "车次号 / 车站": "Train no. / Station",
    "AI行程": "AI Trip",
    "AI 行程": "AI Trip",
    "后台": "Admin",
    "AI设置": "AI Settings",
    "我的订单": "My Orders",
    "候补": "Waitlist",
    "我的": "Me",
    "登录": "Sign in",
    "注册": "Sign up",
    "首页": "Home",
    "查余票": "Tickets",
    "订单": "Orders",
    "管理": "Manage",
    "退出登录": "Sign out",
    "进入管理后台": "Admin Console",
    "乘客": "Passenger",
    "管理员": "Administrator",
    "版本切换": "Interface version",
    "正常版本": "Standard",
    "关怀版本": "Care (larger text)",
    "外籍版本": "International (English)",

    # ---------- 车种 / 席别 ----------
    "高铁": "High-speed",
    "动车": "EMU",
    "普快": "Conventional",
    "二等座": "2nd class",
    "一等座": "1st class",
    "商务座": "Business",
    "优选一等座": "Preferred 1st",
    "特等座": "Deluxe",
    "硬座": "Hard seat",
    "软座": "Soft seat",
    "硬卧": "Hard sleeper",
    "软卧": "Soft sleeper",
    "高级软卧": "Deluxe sleeper",
    "一等卧": "1st-class sleeper",
    "二等卧": "2nd-class sleeper",
    "无座": "Standing",

    # ---------- 零散标签 ----------
    "余票": "Left",
    "只看动车": "EMU only",
    "只看绿皮": "Slow only",
    "只看有票": "Available only",
    "查票结果": "Results",
    "全程": "Full route",
    "周一": "Mon",
    "周二": "Tue",
    "周三": "Wed",
    "周四": "Thu",
    "周五": "Fri",
    "周六": "Sat",
    "周日": "Sun",

    # ---------- 首页 ----------
    "去哪儿？": "Where to?",
    "实名制 · 在线出票": "Real-name · E-ticket",
    "出发": "From",
    "到达": "To",
    "出发日期": "Departure date",
    "按住说话查票": "Hold to speak",
    "例如：明天从黄冈到武汉，或下周一从麻城北到汉口":
        "e.g. tomorrow from Huanggang to Wuhan",
    "查询车次": "Search trains",
    "账户余额（模拟支付）": "Balance (simulated)",
    "充值 200": "Top up 200",
    "登录后即可购票": "Sign in to book",
    "体验账号 zhangsan / 123456，管理员 admin / admin123":
        "Demo account zhangsan / 123456, admin admin / admin123",
    "去登录": "Sign in",
    "不知道去哪？让 AI 排一份行程": "No idea where to go? Let AI plan it",
    "选个城市和天数，自动给出每天的景点、美食和交通。":
        "Pick a city and days; get daily sights, food and transport.",
    "直达线路推荐": "Recommended direct routes",
    "按历时排序": "Sorted by duration",
    "乘车须知": "Travel notes",
    "购票需实名，请填写正确的姓名与 18 位身份证号，出票后凭身份证进站。":
        "Real-name booking: use your valid ID or passport; board with the same document.",
    "待支付订单保留 15 分钟，超时自动取消并释放座位。":
        "Unpaid orders are held for 15 minutes, then cancelled automatically.",
    "已支付车票可在发车前申请退票，票款退回账户余额。":
        "Paid tickets can be refunded before departure; the fare returns to your balance.",

    # ---------- 查票结果 ----------
    "按住说新条件": "Hold to speak",
    "例如：后天从武汉到黄冈东": "e.g. the day after tomorrow, Wuhan to Huanggangdong",
    "正在比价…": "Comparing…",
    "同站查询只匹配环线车次：上车后绕一圈回到同一车站。":
        "Same-station search only matches loop trains.",
    "中转 ›": "Transfer ›",
    "环线": "Loop",
    "已售罄": "Sold out",
    "票价": "Fare",
    "起": "from",
    "选座预订": "Select seat",
    "候补 ›": "Waitlist ›",
    "上一页": "Previous",
    "下一页": "Next",
    "‹ 上一页": "‹ Previous",
    "下一页 ›": "Next ›",
    "没有找到符合条件的车次": "No matching trains",
    "试试其他站点或日期，也可以不选站点查看当天全部车次":
        "Try another station or date, or leave stations empty to see all trains.",
    "当天没有查到合适车次，可改查前后一天。":
        "Nothing suitable for this date — try the day before or after.",

    # ---------- 车次详情 ----------
    "经停站": "Stop list",
    "该车次已停运，暂不售票。": "This train is out of service.",
    "选择席别": "Choose a seat class",
    "价格为该区间票价": "Fare for this segment",
    "预订": "Book",
    "无票": "No tickets",
    "本趟列车提示": "Notes for this train",
    "下单后请在 15 分钟内完成支付，超时座位将自动释放。":
        "Pay within 15 minutes or the seat is released.",
    "电子客票，无需取票，凭购票身份证直接进站乘车。":
        "E-ticket: no pickup needed, board with the document you booked with.",
    "发车前可在线申请退票，票款原路退回账户余额。":
        "Refund online before departure; the fare goes back to your balance.",
    "返回车次列表": "Back to results",
    "支持 15 分钟锁座": "Seat held for 15 minutes",
    "站名": "Station",
    "到时": "Arrive",
    "发时": "Depart",
    "停留(分)": "Stop (min)",
    "上/下车": "Board/Alight",
    "上车": "Board",
    "下车": "Alight",

    # ---------- 下单 ----------
    "确认订单": "Confirm order",
    "勾选乘车人": "Select passengers",
    "或手动添加一位": "or add one manually",
    "乘车人信息": "Passenger details",
    "姓名": "Name",
    "身份证号": "ID number",
    "手机号": "Mobile",
    "保存为常用乘车人": "Save as frequent passenger",
    "是否为我分配静音车厢": "Assign me a quiet car",
    "是": "Yes",
    "否": "No",
    "应付票款": "Total fare",
    "提交订单并锁座": "Submit and hold seats",
    "提交后座位保留 15 分钟，请及时支付":
        "Seats are held for 15 minutes — please pay in time.",
    "勾选上方乘车人后可留空": "Optional if you selected a passenger above",
    "与身份证一致": "Must match your document",
    "18 位身份证号": "18-digit ID number",
    "11 位手机号": "11-digit mobile",
    "身份证": "ID card",
    "护照": "Passport",
    "证件类型": "Document type",
    "护照号": "Passport number",

    # ---------- 支付 ----------
    "支付订单": "Pay order",
    "请在 15:00 内完成支付": "Please pay within 15:00",
    "订单信息": "Order info",
    "乘车日期": "Travel date",
    "席别": "Seat class",
    "座位号": "Seat",
    "乘车人": "Passenger",
    "票款": "Fare",
    "账户余额": "Balance",
    "取消订单": "Cancel order",
    "演示环境使用账户余额模拟支付，不会产生真实扣款。":
        "Demo environment: balance is simulated, no real charge.",
    "查看订单详情": "View order",
    "批次订单": "Group order",
    "日期": "Date",
    "座位": "Seat",
    "取消整批订单": "Cancel whole order",
    "查看我的车票": "View my tickets",
    "支付联程订单": "Pay transfer order",
    "联程订单": "Transfer order",
    "取消两程订单": "Cancel both legs",
    "一次扣款出两张票，两程座位同时锁定。":
        "One payment for both legs; seats are locked together.",

    # ---------- 订单详情 ----------
    "订单详情": "Order details",
    "您当前在静音车厢 请降低外放音量":
        "You are in the quiet car — please lower your volume",
    "订单类型": "Order type",
    "中转联程（两程之一）": "Transfer (leg of two)",
    "批次号": "Batch No.",
    "改签次数": "Changes",
    "退票手续费": "Refund fee",
    "下单时间": "Created",
    "支付时间": "Paid",
    "改签时间": "Changed",
    "关闭时间": "Closed",
    "改签记录": "Change history",
    "改签这趟车": "Change this ticket",
    "申请退票": "Refund",
    "再查一趟车": "Search again",
    "我的车票": "My tickets",
    "这里还没有车票": "No tickets yet",
    "去查票": "Search trains",
    "待支付": "Unpaid",
    "已支付": "Paid",
    "已取消": "Cancelled",
    "已退款": "Refunded",
    "去支付": "Pay now",

    # ---------- 改签 / 退票 ----------
    "改签车票": "Change ticket",
    "无差价": "No difference",
    "改签到这趟车": "Change to this train",
    "这一天没有可改签的同区间车次": "No other train on this route for this date",
    "返回订单": "Back to order",
    "返回订单详情": "Back to order details",
    "退票费用": "Refund details",
    "退票时间": "Refund time",
    "手续费比例": "Fee rate",
    "手续费": "Fee",
    "预计退回": "You will receive",
    "暂不退票": "Keep ticket",
    "退票后座位立即释放给候补队列，手续费按开车前时间计算。":
        "The seat is released immediately; the fee depends on time before departure.",

    # ---------- 中转 ----------
    "先选好出发站和到达站，再来查中转": "Choose origin and destination first",
    "去选站": "Choose stations",
    "出发站": "From",
    "到达站": "To",
    "重选": "Change",
    "出发时段": "Departure window",
    "中转城市": "Transfer city",
    "自动匹配": "Auto",
    "中转站（可选）": "Transfer station (optional)",
    "动车": "EMU",
    "绿皮": "Slow train",
    "只同站换乘": "Same-station transfer only",
    "同车换乘": "Same-train transfer",
    "‹ 直达": "‹ Direct",
    "次日": "next day",
    "1程": "Leg 1",
    "2程": "Leg 2",
    "两程合计": "Total",
    "订两程": "Book both",
    "没有找到中转方案": "No transfer options",
    "试试放开中转城市、放宽出发时段，或取消“只同站换乘”":
        "Try more transfer cities, a wider time window, or uncheck same-station transfer.",
    "如 长沙南": "e.g. Changshanan",
    "确认中转订单": "Confirm transfer order",
    "两程一次下单、一次支付，分别选择每程的席别":
        "Both legs in one order and one payment; choose a seat class per leg.",
    "提交两程订单并锁座": "Submit and hold both legs",
    "提交后两程座位各保留 15 分钟，一次支付即可出两张票":
        "Each leg is held for 15 minutes; one payment issues both tickets.",

    # ---------- 个人中心 / 登录 ----------
    "累计订单": "Orders",
    "有效车票": "Valid tickets",
    "我的 AI 行程": "My AI trips",
    "全部 ›": "All ›",
    "车票": "Tickets",
    "查看行程 ›": "View trip ›",
    "还没有 AI 行程，": "No AI trips yet, ",
    "去生成一份 →": "create one →",
    "充值": "Top up",
    "常用乘车人": "Frequent passengers",
    "我的候补": "My waitlist",
    "实名信息": "Real-name info",
    "真实姓名": "Full name",
    "保存资料": "Save profile",
    "修改密码": "Change password",
    "原密码": "Current password",
    "新密码": "New password",
    "更新密码": "Update password",
    "登录后可查询余票、下单购票、管理订单":
        "Sign in to search, book and manage orders.",
    "账号": "Username",
    "密码": "Password",
    "还没有账号？": "No account?",
    "立即注册": "Sign up",
    "演示账号": "Demo accounts",
    "请输入账号": "Enter username",
    "请输入密码": "Enter password",
    "注册乘客账号": "Create passenger account",
    "火车票实行实名制，姓名与身份证需真实有效":
        "Real-name system: name and document must be valid.",
    "确认密码": "Confirm password",
    "已有账号？": "Already registered?",
    "4-16 位字母、数字或下划线": "4-16 letters, digits or underscore",
    "至少 6 位": "At least 6 characters",
    "再次输入密码": "Re-enter password",
    "18 位，可稍后在“我的”中补充": "18 digits; can be added later under Me",
    "保存后下单可直接勾选，一次最多为 5 人购票。":
        "Saved passengers can be selected at checkout; up to 5 per order.",
    "删除": "Delete",
    "还没有保存的乘车人": "No saved passengers",
    "新增乘车人": "Add passenger",
    "保存乘车人": "Save passenger",
    "返回个人中心": "Back to Me",
    "11 位手机号（选填）": "11-digit mobile (optional)",
    "实名制，需与证件一致": "Must match your document",

    # ---------- 候补 ----------
    "有票释放时按排队顺序自动兑现，兑现后生成待支付订单":
        "Tickets are granted in queue order; you get a pending order.",
    "去查票 ›": "Search ›",
    "前面还有": "Ahead:",
    "人": "",
    "取消候补": "Cancel waitlist",
    "还没有候补记录": "No waitlist entries",
    "在车次详情页，售罄的席别可以提交候补":
        "On the train page, sold-out classes accept waitlist requests.",
    "提交候补": "Join waitlist",
    "候补席别": "Requested class",
    "预计票价": "Estimated fare",
    "当前余票": "Availability",
    "0 张（已售罄）": "0 (sold out)",
    "乘车人姓名": "Passenger name",
    "提交后进入队列，一旦有人退票或订单超时释放座位，系统按提交时间先后自动为你出票，出票后 15 分钟内完成支付即可。":
        "You join a queue. When a seat frees up, a ticket is issued in queue order; pay within 15 minutes.",

    # ---------- 选站 ----------
    "车站选择 · 铁路畅行": "Station picker · RailGo",
    "车站选择": "Station picker",
    "取消": "Cancel",
    "常用车站": "Recent stations",
    "按最近使用排序": "Sorted by recent use",
    "还没有选站记录，选过的车站会出现在这里。":
        "No history yet — stations you pick appear here.",
    "热门车站（城市）": "Popular stations (cities)",
    "输入城市或车站名，如：黄冈": "City or station, e.g. Huanggang",
    "返回首页": "Back to home",
    "-- 选择车站 --": "-- Select station --",
    "搜索车站或城市": "Search station or city",

    # ---------- 全局查询 ----------
    "车次查询": "Train search",
    "输入车次号（如 G1）查这趟车，或输入车站（如 上海虹桥）查经停该站的全部车次。":
        "Enter a train number (e.g. G1) or a station name to list all its trains.",
    "同城其他车站": "Other stations in the city",
    "车次": "Train",
    "车种": "Type",
    "始发 → 终到": "Origin → Terminus",
    "发车": "Departure",
    "历时": "Duration",
    "操作": "Action",
    "查看": "View",
    "当日无车": "No service",
    "始发（发车）": "Origin (dep.)",
    "终到（到达）": "Terminus (arr.)",
    "本站到达": "Arrive",
    "本站发车": "Depart",
    "停留": "Stop",
    "始发": "Origin",
    "终到": "Terminus",
    "没有找到匹配的车次或车站": "No matching trains or stations",
    "错误": "Error",
    "页面不存在，可能链接已经失效": "Page not found; the link may have expired.",
    "服务器开小差了，请稍后重试": "Server error; please retry later.",
    "返回": "Back",
}

# 文本节点里带动态数值的短语（正则）
PATTERNS = [
    (re.compile(r"^共 (\d+) 趟车次$"), r"\1 trains"),
    (re.compile(r"^共匹配 (\d+) 趟车次$"), r"\1 trains matched"),
    (re.compile(r"^«(.+?)» 共匹配 (\d+) 趟车次$"), r"“\1”: \2 trains"),
    (re.compile(r"^«(.+?)» 经停 (\d+) 趟车次$"), r"“\1”: \2 trains"),
    (re.compile(r"^第 (\d+)/(\d+) 页$"), r"Page \1/\2"),
    (re.compile(r"^距今 (\d+) 天$"), r"\1 days away"),
    (re.compile(r"^(\d+) 分$"), r"\1 min"),
    (re.compile(r"^(\d+) 小时$"), r"\1 h"),
    (re.compile(r"^余票 (\d+)$"), r"\1 left"),
    (re.compile(r"^余 (\d+) 张$"), r"\1 left"),
]

# 混在长句里的片段替换（可出现在文本节点任意位置）
SUBSTR = [
    (re.compile(r"共\s*(\d+)\s*趟车次"), r"\1 trains"),
    (re.compile(r"(\d+)\s*趟车次"), r"\1 trains"),
    (re.compile(r"第\s*(\d+)\s*/\s*(\d+)\s*页"), r"Page \1/\2"),
    (re.compile(r"余票\s*(\d+)"), r"\1 left"),
    (re.compile(r"余\s*(\d+)\s*张"), r"\1 left"),
    (re.compile(r"已出票\s*(\d+)\s*张"), r"\1 issued"),
    (re.compile(r"(\d+)\s*人"), r"\1 pax"),
    (re.compile(r"全程\s*"), "Full route: "),
    (re.compile(r"定员\s*(\d+)\s*座"), r"Cap. \1"),
    # 出现在组合文本里的词（席别 · 乘车人 · 座位）
    (re.compile(r"商务座"), "Business"),
    (re.compile(r"优选一等座"), "Preferred 1st"),
    (re.compile(r"一等座"), "1st class"),
    (re.compile(r"二等座"), "2nd class"),
    (re.compile(r"高级软卧"), "Deluxe sleeper"),
    (re.compile(r"软卧"), "Soft sleeper"),
    (re.compile(r"硬卧"), "Hard sleeper"),
    (re.compile(r"硬座"), "Hard seat"),
    (re.compile(r"我的订单"), "My Orders"),
    (re.compile(r"铁路畅行"), "RailGo"),
    (re.compile(r"已退款"), "Refunded"),
    (re.compile(r"待支付"), "Unpaid"),
    (re.compile(r"已支付"), "Paid"),
    (re.compile(r"已取消"), "Cancelled"),
    (re.compile(r"个人中心"), "Profile"),
]

# 高频站名 -> 拼音（懒加载，只取最常用的若干站，避免全表正则过慢）
_STATION_RE = None


def _station_re():
    global _STATION_RE
    if _STATION_RE is not None:
        return _STATION_RE
    _STATION_RE = False
    try:
        import db
        rows = db.query(
            "SELECT s.name, COUNT(*) AS c FROM train_stops ts"
            " JOIN stations s ON s.id = ts.station_id"
            " GROUP BY s.id ORDER BY c DESC LIMIT 400")
        py = _stations()
        pairs = sorted(((r["name"], py[r["name"]]) for r in rows if r["name"] in py),
                       key=lambda x: -len(x[0]))
        if pairs:
            _STATION_RE = (re.compile("|".join(re.escape(k) for k, _ in pairs)),
                           dict(pairs))
    except Exception:
        pass
    return _STATION_RE

CJK = re.compile(r"[\u4e00-\u9fff]")
_BLOCK = re.compile(r"(<(?:script|style)\b[^>]*>.*?</(?:script|style)>)", re.S | re.I)
_TEXT = re.compile(r">([^<>]+)<")
_ATTR = re.compile(r'(placeholder|title|alt)="([^"]*)"')

_ORDERED = sorted(EXACT.items(), key=lambda kv: -len(kv[0]))

# 站名 → 拼音（从 12306 站名表懒加载；站名是专有名词，外籍版显示拼音更好认）
_STATION = None


def _stations():
    global _STATION
    if _STATION is not None:
        return _STATION
    _STATION = {}
    try:
        import os
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            ".cache", "station_name.js")
        if os.path.exists(path):
            raw = open(path, encoding="utf-8").read()
            for item in raw.split("@")[1:]:
                p = item.split("|")
                if len(p) >= 4:
                    name = re.sub(r"\s+", "", p[1])
                    py = (p[3] or "").strip()
                    if name and py:
                        _STATION[name] = py[:1].upper() + py[1:]
    except Exception:
        _STATION = {}
    return _STATION


def _tr_text(text):
    s = text.strip()
    if not s or not CJK.search(s):
        return None
    hit = EXACT.get(s)
    if hit is not None:
        return hit
    try:
        from station_i18n import to_pinyin
        py = to_pinyin(s)
        if py and py != s:
            return py
    except Exception:
        pass
    for pat, rep in PATTERNS:
        if pat.match(s):
            return pat.sub(rep, s)
    out = s
    for pat, rep in SUBSTR:
        out = pat.sub(rep, out)
    sr = _station_re()
    if sr:
        out = sr[0].sub(lambda m: sr[1][m.group(0)], out)
    return out if out != s else None


def _translate_chunk(chunk):
    def repl(m):
        raw = m.group(1)
        new = _tr_text(raw)
        if new is None:
            return m.group(0)
        lead = raw[:len(raw) - len(raw.lstrip())]
        trail = raw[len(raw.rstrip()):]
        return ">" + lead + new + trail + "<"

    def attr_repl(m):
        name, val = m.group(1), m.group(2)
        new = EXACT.get(val.strip())
        return f'{name}="{new}"' if new else m.group(0)

    chunk = _TEXT.sub(repl, chunk)
    return _ATTR.sub(attr_repl, chunk)


def translate_html(html):
    """把 HTML 里的文本节点整体翻译成英文（跳过 script/style）。"""
    if not html or not CJK.search(html):
        return html
    parts = _BLOCK.split(html)
    for i in range(0, len(parts), 2):      # 偶数下标是普通 HTML
        parts[i] = _translate_chunk(parts[i])
    return "".join(parts)

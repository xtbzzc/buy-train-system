# -*- coding: utf-8 -*-
"""全局配置：数据库连接参数、密钥、业务常量。

数据库口令等敏感项从同目录下的 .env 读取（首次运行 bootstrap.py 会自动生成模板），
环境变量优先级高于 .env，便于在服务器上直接注入。
"""
import os

_ENV_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")


def _load_env(path=_ENV_FILE):
    """解析 KEY=VALUE 形式的 .env；已存在的环境变量优先，不会被覆盖。"""
    if not os.path.exists(path):
        return
    try:
        with open(path, encoding="utf-8") as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key:
                    os.environ.setdefault(key, val)
    except OSError:
        pass


_load_env()

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "127.0.0.1"),
    "port": int(os.getenv("DB_PORT", "3306")),
    "user": os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", ""),
    "database": os.getenv("DB_NAME", "train_ticket"),
    "charset": "utf8mb4",
    "connect_timeout": 5,
}

SECRET_KEY = os.getenv("SECRET_KEY", "train-ticket-dev-key-please-change")

# 未支付订单保留时长（分钟），超时自动取消并释放座位
PENDING_MINUTES = 15

# 退票手续费：按开车前剩余小时数的下限从高到低匹配，最后一项兜底
REFUND_RULES = [
    (192, 0.05, "开车前 8 天以上"),
    (48, 0.10, "开车前 48 小时以上"),
    (24, 0.20, "开车前 24 小时以上"),
    (0, 0.20, "开车前不足 24 小时"),
]
REFUND_FEE_MIN = 2.00

# 一张订单最多买几张票（勾选常用乘车人）
MAX_PASSENGERS_PER_ORDER = 5

# 下单入口同时处理的最大请求数，超出提示排队（多进程部署时按 线程数×进程数 的 3 倍左右设置）
ORDER_ADMISSION_LIMIT = int(os.getenv("ORDER_ADMISSION_LIMIT", "150"))

# 登录失败锁定：同一账号连续失败次数与锁定时长
LOGIN_FAIL_LIMIT = 5
LOGIN_LOCK_MINUTES = 10

# 允许的车票席别（英文代码 -> 中文名称）
SEAT_TYPES = {
    "business": "商务座",
    "first": "一等座",
    "second": "二等座",
    "soft_sleeper": "软卧",
    "hard_sleeper": "硬卧",
    "hard_seat": "硬座",
}

# 不同席别在车厢内的座位排列（决定出票时的座位号）
SEAT_COLUMNS = {
    "business": ["A", "C", "F"],
    "first": ["A", "C", "D", "F"],
    "second": ["A", "B", "C", "D", "F"],
    "hard_seat": ["A", "B", "C", "D", "F"],
}
# 卧铺铺位
SLEEPER_BERTHS = ["上铺", "中铺", "下铺"]

# 静音车厢：每趟车固定一节车厢作为静音车厢
QUIET_CAR = 5

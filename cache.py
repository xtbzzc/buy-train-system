# -*- coding: utf-8 -*-
"""共享缓存客户端（RESP 协议，可直接对接真 Redis）。

调用方式：
    import cache
    cache.set_obj("k", obj, ex=10)
    obj = cache.get_obj("k")
    cache.incr("counter", ex=60)

缓存服务不可用时全部降级为「未命中 / 放行」，不影响业务。
"""
import os
import pickle
import socket
import threading
import time

HOST = os.getenv("CACHE_HOST", "127.0.0.1")
PORT = int(os.getenv("CACHE_PORT", "6379"))
ENABLED = os.getenv("CACHE_ENABLED", "1") != "0"

_local = threading.local()
_down_until = [0.0]
PREFIX = "tt:"


class CacheError(Exception):
    pass


def _connect():
    sock = socket.create_connection((HOST, PORT), timeout=0.8)
    sock.settimeout(0.8)
    return sock


def _read_line(fp):
    line = fp.readline()
    if not line:
        raise CacheError("connection closed")
    return line


def _read_reply(fp):
    line = _read_line(fp)
    kind = line[:1]
    if kind == b"+":
        return line[1:-2].decode("utf-8", "ignore")
    if kind == b"-":
        raise CacheError(line[1:-2].decode("utf-8", "ignore"))
    if kind == b":":
        return int(line[1:-2])
    if kind == b"$":
        length = int(line[1:-2])
        if length < 0:
            return None
        return fp.read(length + 2)[:-2]
    if kind == b"*":
        count = int(line[1:-2])
        if count < 0:
            return None
        return [_read_reply(fp) for _ in range(count)]
    raise CacheError("bad reply: %r" % line[:20])


def _encode(parts):
    buf = [b"*%d\r\n" % len(parts)]
    for part in parts:
        if isinstance(part, str):
            part = part.encode("utf-8")
        elif isinstance(part, int):
            part = str(part).encode()
        buf.append(b"$%d\r\n%s\r\n" % (len(part), part))
    return b"".join(buf)


def _call(*parts):
    """发一条命令；连接异常时标记降级并返回 None。"""
    if not ENABLED:
        return None
    now = time.time()
    if now < _down_until[0]:
        return None
    sock = getattr(_local, "sock", None)
    if sock is None:
        try:
            sock = _connect()
            _local.sock = sock
            _local.fp = sock.makefile("rb")
        except Exception:
            _down_until[0] = now + 3
            return None
    try:
        sock.sendall(_encode(parts))
        return _read_reply(_local.fp)
    except Exception:
        try:
            sock.close()
        except Exception:
            pass
        _local.sock = None
        _local.fp = None
        _down_until[0] = time.time() + 3
        return None


# ---------------- 基础 KV ----------------
def get(key):
    return _call("GET", PREFIX + key)


def set(key, value, ex=None):
    args = ["SET", PREFIX + key, value]
    if ex:
        args += ["EX", int(ex)]
    return _call(*args) is not None


def delete(*keys):
    if not keys:
        return 0
    return _call("DEL", *[PREFIX + k for k in keys]) or 0


def incr(key, amount=1, ex=None):
    value = _call("INCRBY", PREFIX + key, int(amount))
    if value is not None and ex:
        _call("EXPIRE", PREFIX + key, int(ex))
    return value


def expire(key, seconds):
    return _call("EXPIRE", PREFIX + key, int(seconds))


def ttl(key):
    value = _call("TTL", PREFIX + key)
    return -1 if value is None else value


def get_obj(key):
    raw = get(key)
    if not raw:
        return None
    try:
        return pickle.loads(raw)
    except Exception:
        return None


def set_obj(key, obj, ex=30):
    try:
        payload = pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL)
    except Exception:
        return False
    return set(key, payload, ex=ex)


def available():
    return _call("PING") is not None


# ---------------- 版本号：座位变动后整批失效 ----------------
def version(namespace):
    raw = get("ver:" + namespace)
    if raw is None:
        set("ver:" + namespace, b"0", ex=None)
        return "0"
    try:
        return raw.decode()
    except Exception:
        return "0"


def bump(namespace):
    return incr("ver:" + namespace, 1)


def make_key(*parts):
    return "|".join(str(p) for p in parts)


# ---------------- 限流 / 排队 ----------------
def hit_limit(key, limit, window):
    """窗口内计数，超过 limit 返回 (False, 已计数值)。"""
    value = incr("rl:" + key, 1, ex=window)
    if value is None:
        return True, 0
    return value <= limit, value


def clear(key):
    delete("rl:" + key)


# ---------------- 下单入场控制 ----------------
def acquire(name, limit, ttl=60):
    """同时处理数超过 limit 时返回 False；缓存不可用时一律放行。"""
    value = incr("admit:" + name, 1, ex=ttl)
    if value is None:
        return True
    if value > limit:
        incr("admit:" + name, -1)
        return False
    return True


def release(name):
    value = incr("admit:" + name, -1)
    if value is not None and value < 0:
        set("admit:" + name, b"0", ex=60)

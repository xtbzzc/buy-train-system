# -*- coding: utf-8 -*-
"""共享缓存服务（RESP 协议，兼容 Redis 客户端命令子集）。

为什么不用现成 Redis：Windows 上没有官方 Redis，装 Memurai / WSL 都要额外环境。
这里用纯 Python 起一个内存 KV 服务，命令按 Redis RESP 协议实现，
代码里的客户端换成 redis-py 指向真 Redis 也能直接用。

启动：venv\\Scripts\\pythonw.exe cachesrv.py   （或 python cachesrv.py 看日志）
默认监听 127.0.0.1:6379。
"""
import os
import socketserver
import sys
import threading
import time

HOST = os.getenv("CACHE_HOST", "127.0.0.1")
PORT = int(os.getenv("CACHE_PORT", "6379"))
MAX_KEYS = int(os.getenv("CACHE_MAX_KEYS", "300000"))
MAX_BYTES = int(os.getenv("CACHE_MAX_BYTES", str(256 * 1024 * 1024)))

_lock = threading.Lock()
_store = {}          # key(bytes) -> [value(bytes), expire_at(float|None)]
_bytes = [0]
_started = time.time()
_hits = [0]
_misses = [0]


def _now():
    return time.time()


def _expired(item):
    return item[1] is not None and item[1] <= _now()


def _drop(key):
    item = _store.pop(key, None)
    if item:
        _bytes[0] -= len(item[0]) + len(key)


def _sweep():
    """过期清理 + 容量保护，返回删除数量。"""
    removed = 0
    for key in [k for k, v in list(_store.items()) if _expired(v)]:
        _drop(key)
        removed += 1
    while (_bytes[0] > MAX_BYTES or len(_store) > MAX_KEYS) and _store:
        oldest = min(_store.items(), key=lambda kv: kv[1][1] or 1e18)[0]
        _drop(oldest)
        removed += 1
    return removed


def _bulk(value):
    if value is None:
        return b"$-1\r\n"
    return b"$%d\r\n%s\r\n" % (len(value), value)


def _simple(text):
    return b"+" + text.encode() + b"\r\n"


def _error(text):
    return b"-" + text.encode() + b"\r\n"


def _int(value):
    return b":%d\r\n" % int(value)


def _arg(args, index, default=None):
    return args[index] if len(args) > index else default


def dispatch(args):
    if not args:
        return _error("ERR empty command")
    cmd = args[0].decode("utf-8", "ignore").upper()
    try:
        if cmd in ("PING",):
            return _simple("PONG")
        if cmd in ("AUTH", "SELECT", "CLIENT", "SETINFO"):
            return _simple("OK")
        if cmd == "COMMAND":
            return b"*0\r\n"
        if cmd == "HELLO":
            return _error("NOPROTO unsupported protocol version")
        if cmd == "GET":
            key = args[1]
            with _lock:
                item = _store.get(key)
                if item is None or _expired(item):
                    if item is not None:
                        _drop(key)
                    _misses[0] += 1
                    return _bulk(None)
                _hits[0] += 1
                return _bulk(item[0])
        if cmd == "SET":
            key, value = args[1], args[2]
            ex = None
            nx = False
            xx = False
            i = 3
            while i < len(args):
                opt = args[i].decode("utf-8", "ignore").upper()
                if opt in ("EX", "PX"):
                    raw = float(args[i + 1])
                    ex = _now() + (raw if opt == "EX" else raw / 1000.0)
                    i += 2
                elif opt == "NX":
                    nx = True
                    i += 1
                elif opt == "XX":
                    xx = True
                    i += 1
                else:
                    i += 1
            with _lock:
                item = _store.get(key)
                exists = item is not None and not _expired(item)
                if nx and exists:
                    return _bulk(None)
                if xx and not exists:
                    return _bulk(None)
                if item is not None:
                    _drop(key)
                _store[key] = [value, ex]
                _bytes[0] += len(key) + len(value)
                _sweep()
            return _simple("OK")
        if cmd in ("DEL", "UNLINK"):
            removed = 0
            with _lock:
                for key in args[1:]:
                    if key in _store:
                        _drop(key)
                        removed += 1
            return _int(removed)
        if cmd == "EXISTS":
            found = 0
            with _lock:
                for key in args[1:]:
                    item = _store.get(key)
                    if item is not None and not _expired(item):
                        found += 1
            return _int(found)
        if cmd in ("INCR", "DECR", "INCRBY", "DECRBY"):
            key = args[1]
            step = 1
            if cmd in ("INCRBY", "DECRBY"):
                step = int(args[2])
            if cmd == "DECR":
                step = -1
            elif cmd == "DECRBY":
                step = -step
            with _lock:
                item = _store.get(key)
                if item is None or _expired(item):
                    if item is not None:
                        _drop(key)
                    current = 0
                    ttl = None
                else:
                    current = int(item[0] or b"0")
                    ttl = item[1]
                current += step
                if item is not None:
                    _drop(key)
                _store[key] = [str(current).encode(), ttl]
                _bytes[0] += len(key) + len(str(current)) + 1
            return _int(current)
        if cmd in ("EXPIRE", "PEXPIRE"):
            key = args[1]
            raw = float(args[2])
            when = _now() + (raw if cmd == "EXPIRE" else raw / 1000.0)
            with _lock:
                item = _store.get(key)
                if item is None or _expired(item):
                    return _int(0)
                item[1] = when
            return _int(1)
        if cmd in ("TTL", "PTTL"):
            key = args[1]
            with _lock:
                item = _store.get(key)
                if item is None:
                    return _int(-2)
                if item[1] is None:
                    return _int(-1)
                left = item[1] - _now()
                if left <= 0:
                    _drop(key)
                    return _int(-2)
            return _int(left if cmd == "TTL" else int(left * 1000))
        if cmd == "DBSIZE":
            with _lock:
                _sweep()
                return _int(len(_store))
        if cmd == "FLUSHDB":
            with _lock:
                _store.clear()
                _bytes[0] = 0
            return _simple("OK")
        if cmd == "INFO":
            with _lock:
                _sweep()
                text = (
                    "# Cache\r\n"
                    "uptime_in_seconds:%d\r\n"
                    "keys:%d\r\n"
                    "bytes:%d\r\n"
                    "hits:%d\r\n"
                    "misses:%d\r\n"
                    "version:python-resp-1.0\r\n"
                ) % (int(_now() - _started), len(_store), _bytes[0], _hits[0], _misses[0])
            return _bulk(text.encode())
        if cmd == "CONFIG":
            return _bulk(b"")
        return _error("ERR unknown command '%s'" % cmd)
    except Exception as exc:
        return _error("ERR %s" % exc)


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            self._serve()
        except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
            pass

    def _serve(self):
        while True:
            line = self.rfile.readline()
            if not line:
                return
            if not line.startswith(b"*"):
                if line.strip():
                    self.wfile.write(dispatch(line.strip().split()))
                continue
            try:
                count = int(line[1:-2])
            except ValueError:
                return
            args = []
            for _ in range(count):
                header = self.rfile.readline()
                if not header.startswith(b"$"):
                    return
                length = int(header[1:-2])
                args.append(self.rfile.read(length + 2)[:-2])
            self.wfile.write(dispatch(args))


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    server = Server((HOST, PORT), Handler)
    print("cache server listening on %s:%d" % (HOST, PORT), flush=True)
    server.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)

# -*- coding: utf-8 -*-
import argparse
import asyncio
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable


def parse_backends(spec):
    out = []
    for part in (spec or "").split(","):
        part = part.strip()
        if not part:
            continue
        host, _, ports = part.rpartition(":")
        if "-" in ports:
            a, b = ports.split("-", 1)
            out.extend((host, p) for p in range(int(a), int(b) + 1))
        elif "+" in ports:
            a, n = ports.split("+", 1)
            out.extend((host, p) for p in range(int(a), int(a) + int(n)))
        else:
            out.append((host, int(ports)))
    return out


class Backend:
    def __init__(self, host, port):
        self.host = host
        self.port = port
        self.alive = True
        self.down_until = 0.0
        self.fails = 0

    def usable(self):
        return time.time() >= self.down_until

    def mark_down(self, seconds=20):
        self.fails += 1
        self.down_until = time.time() + seconds

    async def probe(self):
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), timeout=2
            )
            writer.close()
            self.alive = True
            self.down_until = 0.0
        except Exception:
            self.alive = False


class Worker:
    def __init__(self, port, threads, connection_limit, backlog, logdir, host="0.0.0.0"):
        self.port = port
        self.threads = threads
        self.connection_limit = connection_limit
        self.backlog = backlog
        self.logdir = logdir
        self.host = host
        self.proc = None
        self.errors = 0

    def start(self):
        env = os.environ.copy()
        env.update(
            PORT=str(self.port),
            HOST=self.host,
            WAITRESS_THREADS=str(self.threads),
            WAITRESS_BACKLOG=str(self.backlog),
            WAITRESS_CONNECTION_LIMIT=str(self.connection_limit),
        )
        out = open(os.path.join(self.logdir, f"worker_{self.port}.log"), "ab", buffering=0)
        self.proc = subprocess.Popen(
            [PY, os.path.join(HERE, "wsgi.py")],
            cwd=HERE,
            env=env,
            stdout=out,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        print(f"[worker] {self.port} pid={self.proc.pid}", flush=True)

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()


async def pump(reader, writer):
    try:
        while True:
            data = await reader.read(65536)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError):
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


class Proxy:
    def __init__(self, backends, host, port, logdir, backlog):
        self.backends = backends
        self.host = host
        self.port = port
        self.logdir = logdir
        self.backlog = backlog
        self.index = 0
        self.fails = 0
        self.accepted = 0
        self.active = 0
        self.peak = 0
        self.log = open(os.path.join(logdir, "proxy.log"), "a", encoding="utf-8", buffering=1)

    def pick(self):
        n = len(self.backends)
        for _ in range(n):
            b = self.backends[self.index % n]
            self.index += 1
            if b.usable():
                return b
        return None

    async def handle(self, reader, writer):
        upstream = None
        for _ in range(3):
            b = self.pick()
            if b is None:
                break
            try:
                reader2, writer2 = await asyncio.wait_for(
                    asyncio.open_connection(b.host, b.port), timeout=5
                )
                upstream = (reader2, writer2)
                break
            except Exception as exc:
                b.mark_down()
                self.fails += 1
                self.log.write(f"{time.strftime('%H:%M:%S')} 转发失败 {b.host}:{b.port} {exc}\n")
        if upstream is None:
            self.fails += 1
            try:
                writer.close()
            except Exception:
                pass
            return
        self.accepted += 1
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.gather(
                pump(reader, upstream[1]), pump(upstream[0], writer)
            )
        finally:
            self.active -= 1

    async def probe_loop(self, interval=5):
        while True:
            await asyncio.gather(*(b.probe() for b in self.backends))
            await asyncio.sleep(interval)

    async def stats_loop(self, interval=10):
        while True:
            await asyncio.sleep(interval)
            down = [f"{b.host}:{b.port}" for b in self.backends if not b.alive]
            print(
                f"[proxy] 累计 {self.accepted} 当前 {self.active} 峰值 {self.peak} "
                f"转发失败 {self.fails} 后端 {len(self.backends)} 掉线 {len(down)}",
                flush=True,
            )

    async def serve(self):
        server = await asyncio.start_server(self.handle, self.host, self.port, backlog=self.backlog)
        print(f"[proxy] 监听 {self.host}:{self.port} 后端 {len(self.backends)} 个", flush=True)
        async with server:
            await asyncio.gather(server.serve_forever(), self.probe_loop(), self.stats_loop())


async def supervisor(workers, interval=5):
    while True:
        await asyncio.sleep(interval)
        for w in workers:
            if not w.alive():
                w.errors += 1
                print(f"[worker] {w.port} 退出，重启第 {w.errors} 次", flush=True)
                w.start()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["all", "proxy", "worker"], default="all")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--start-port", type=int, default=5001)
    ap.add_argument("--backends", default="")
    ap.add_argument("--connection-limit", type=int, default=400)
    ap.add_argument("--backlog", type=int, default=8192)
    ap.add_argument("--logdir", default=os.path.join(HERE, "logs"))
    args = ap.parse_args()

    os.makedirs(args.logdir, exist_ok=True)
    workers = []

    if args.mode in ("all", "worker"):
        bind = "0.0.0.0" if args.mode == "worker" else "127.0.0.1"
        workers = [
            Worker(args.start_port + i, args.threads, args.connection_limit, args.backlog, args.logdir, bind)
            for i in range(args.workers)
        ]
        for w in workers:
            w.start()
        time.sleep(3)

    if args.mode == "worker":
        print(f"[worker] {len(workers)} 个进程 端口 {args.start_port}-{args.start_port + len(workers) - 1}", flush=True)
        try:
            asyncio.run(supervisor(workers))
        except KeyboardInterrupt:
            pass
        finally:
            for w in workers:
                w.stop()
        return

    if args.backends:
        pairs = parse_backends(args.backends)
    elif args.mode == "all":
        pairs = [("127.0.0.1", w.port) for w in workers]
    else:
        print("proxy 模式必须用 --backends 指定计算节点，例如 10.0.0.11:5001-5016,10.0.0.12:5001-5016")
        return

    backends = [Backend(h, p) for h, p in pairs]
    proxy = Proxy(backends, "0.0.0.0", args.port, args.logdir, args.backlog)

    async def runner():
        await asyncio.gather(proxy.serve(), supervisor(workers) if workers else asyncio.sleep(0))

    try:
        asyncio.run(runner())
    except KeyboardInterrupt:
        print("正在退出…", flush=True)
    finally:
        for w in workers:
            w.stop()


if __name__ == "__main__":
    main()

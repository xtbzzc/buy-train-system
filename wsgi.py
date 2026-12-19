# -*- coding: utf-8 -*-
"""生产部署入口。

Windows 本地：python wsgi.py（waitress）
  WAITRESS_THREADS       工作线程数，默认 8，压测可调 48
  WAITRESS_BACKLOG       监听队列长度，默认 1024
  WAITRESS_CONNECTION_LIMIT  单连接最大请求数，默认 1000
Linux 服务器：gunicorn -k gevent -w 4 wsgi:app -b 0.0.0.0:5000
"""
import os

from app import app


def _int(name, default):
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    port = _int("PORT", 5000)
    threads = _int("WAITRESS_THREADS", 8)
    backlog = _int("WAITRESS_BACKLOG", 1024)
    conn_limit = _int("WAITRESS_CONNECTION_LIMIT", 1000)
    try:
        from waitress import serve

        print(f"waitress 已启动：http://127.0.0.1:{port}  threads={threads} backlog={backlog}")
        serve(
            app,
            host=host,
            port=port,
            threads=threads,
            backlog=backlog,
            connection_limit=conn_limit,
            channel_timeout=120,
        )
    except ImportError:
        print("未安装 waitress，回退到 Flask 开发服务器（pip install waitress 可启用生产模式）")
        app.run(host=host, port=port, debug=False)

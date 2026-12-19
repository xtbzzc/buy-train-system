#!/usr/bin/env bash
# 火车票订票系统 一键启动（Linux / macOS）
set -e
cd "$(dirname "$0")"
if command -v python3 >/dev/null 2>&1; then
    exec python3 bootstrap.py "$@"
else
    echo "未找到 python3，请先安装 Python 3.9+"
    exit 1
fi
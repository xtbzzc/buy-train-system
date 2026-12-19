#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一键启动脚本：环境自检 → 创建虚拟环境 → 安装依赖 → 检查 MySQL →
自动建库建表并写入演示数据 → 启动 Web 服务。

用法：
    python bootstrap.py                # 自动准备并启动
    python bootstrap.py --prepare-only # 只准备环境，不启动服务
    python bootstrap.py --reset        # 强制重建数据库（会清空数据）

Windows 可直接双击 start.bat，Linux/macOS 用 ./start.sh
"""
import argparse
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
IS_WIN = os.name == "nt"
VENV_DIR = os.path.join(ROOT, "venv")


def venv_python():
    sub = "Scripts" if IS_WIN else "bin"
    exe = "python.exe" if IS_WIN else "python"
    return os.path.join(VENV_DIR, sub, exe)


def step(title):
    print(f"\n== {title} ==")


def in_venv():
    return os.path.abspath(sys.prefix) != os.path.abspath(sys.base_prefix)


def ensure_env_file():
    """没有 .env 时按模板生成，并提示用户填写口令。"""
    env = os.path.join(ROOT, ".env")
    if os.path.exists(env):
        return True
    example = os.path.join(ROOT, ".env.example")
    if os.path.exists(example):
        shutil.copyfile(example, env)
        print("首次运行：已根据 .env.example 生成 .env")
    else:
        with open(env, "w", encoding="utf-8") as fh:
            fh.write("DB_HOST=127.0.0.1\nDB_PORT=3306\nDB_USER=root\n"
                     "DB_PASSWORD=\nDB_NAME=train_ticket\nPORT=5000\n")
        print("首次运行：已生成空的 .env")
    print("请打开 .env 填写 DB_PASSWORD（MySQL 口令），然后重新运行本脚本。")
    return False


def ensure_venv():
    if os.path.exists(venv_python()):
        return True
    step("创建虚拟环境 venv")
    try:
        subprocess.check_call([sys.executable, "-m", "venv", VENV_DIR], cwd=ROOT)
    except subprocess.CalledProcessError:
        print("创建虚拟环境失败：请确认已安装 Python 3.9+ 并加入 PATH。")
        return False
    return True


def ensure_deps():
    code = "import flask, pymysql, waitress, requests"
    quiet = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if subprocess.call([venv_python(), "-c", code], cwd=ROOT, **quiet) == 0:
        print("依赖已就绪")
        return True
    step("安装依赖（首次运行需要联网）")
    try:
        subprocess.check_call([venv_python(), "-m", "pip", "install", "-q", "--upgrade", "pip"],
                              cwd=ROOT)
        subprocess.check_call([venv_python(), "-m", "pip", "install", "-q",
                               "-r", os.path.join(ROOT, "requirements.txt")], cwd=ROOT)
    except subprocess.CalledProcessError:
        print("依赖安装失败，请检查网络后重试，或手动执行：")
        print(f"  {venv_python()} -m pip install -r requirements.txt")
        return False
    return True


def check_mysql():
    """返回 'ready' / 'need-init' / 'no-server'。"""
    sys.path.insert(0, ROOT)
    import pymysql
    try:
        from config import DB_CONFIG
    except Exception as exc:                       # 配置写错时给出明确提示
        print("读取配置失败：", exc)
        return "bad-config"

    cfg = dict(DB_CONFIG)
    dbname = cfg.pop("database", "train_ticket")
    try:
        conn = pymysql.connect(**cfg)
    except pymysql.err.OperationalError as exc:
        code = exc.args[0] if exc.args else ""
        if code == 1045:
            print("MySQL 连接被拒绝（账号或口令错误）。请检查 .env 中的 DB_USER / DB_PASSWORD。")
        else:
            print("连不上 MySQL 服务：", exc.args[-1] if exc.args else exc)
            print("\n请先启动 MySQL：")
            if IS_WIN:
                print("  方式一：Win+R 输入 services.msc，启动 MySQL80")
                print("  方式二：以管理员身份运行  net start MySQL80")
            else:
                print("  sudo systemctl start mysql")
            print("并确认 .env 中的 DB_HOST / DB_PORT 正确。")
        return "no-server"
    except Exception as exc:
        print("连接 MySQL 出错：", type(exc).__name__, exc)
        return "no-server"

    try:
        cur = conn.cursor()
        cur.execute("SHOW DATABASES LIKE %s", (dbname,))
        if cur.fetchone() is None:
            print(f"数据库 {dbname} 尚不存在，将自动创建")
            return "need-init"
        cur.execute(
            "SELECT COUNT(*) FROM information_schema.tables "
            "WHERE table_schema=%s AND table_name='users'", (dbname,))
        if not cur.fetchone()[0]:
            print(f"数据库 {dbname} 中没有表，将自动建表并写入演示数据")
            return "need-init"
        cur.execute(f"SELECT COUNT(*) FROM `{dbname}`.users")
        print(f"数据库 {dbname} 已就绪，用户数 {cur.fetchone()[0]}")
        return "ready"
    finally:
        conn.close()


def init_database():
    step("初始化数据库（建库、建表、写入演示数据）")
    code = (
        "import sys; sys.path.insert(0, %r);"
        "import init_db; init_db.main()" % ROOT
    )
    if subprocess.call([venv_python(), "-c", code], cwd=ROOT) != 0:
        print("\n数据库初始化失败。常见原因：")
        print("  1) MySQL 未启动或 .env 口令错误")
        print("  2) 当前账号没有建库权限")
        return False
    return True


def start_server():
    step("启动服务")
    port = os.getenv("PORT", "5000")
    print(f"访问地址： http://127.0.0.1:{port}   （Ctrl+C 停止）\n")
    return subprocess.call([venv_python(), os.path.join(ROOT, "wsgi.py")], cwd=ROOT)


def main():
    parser = argparse.ArgumentParser(description="火车票订票系统一键启动")
    parser.add_argument("--prepare-only", action="store_true", help="只准备环境，不启动服务")
    parser.add_argument("--reset", action="store_true", help="强制重建数据库（会清空数据）")
    args = parser.parse_args()

    print("火车票订票系统 · 启动引导")
    print("项目目录：", ROOT)

    if not ensure_env_file():
        return 2
    if not ensure_venv() or not ensure_deps():
        return 3

    # 依赖装好后切换到 venv 的解释器，保证后续步骤与运行时一致
    if not in_venv() and os.path.exists(venv_python()):
        return subprocess.call([venv_python(), os.path.abspath(__file__)] + sys.argv[1:], cwd=ROOT)

    state = check_mysql()
    if state == "no-server":
        return 4
    if state == "bad-config":
        return 5

    if args.reset:
        print("按 --reset 要求，重建数据库…")
        state = "need-init"
    if state == "need-init":
        if not init_database():
            return 6
    else:
        print("跳过初始化（库表已存在；如需重建请加 --reset）")

    if args.prepare_only:
        print("\n环境准备完成。启动命令：")
        print(f"  {venv_python()} wsgi.py")
        return 0

    return start_server()


if __name__ == "__main__":
    sys.exit(main())


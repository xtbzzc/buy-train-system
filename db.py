# -*- coding: utf-8 -*-
"""数据库访问层：按线程复用连接。

压测时每个请求新建连接会把 MySQL 打满（Threads_created 飙升），
这里改成 threading.local 保存连接：同一线程内的请求共用一条，
请求结束只回滚不关闭，连接断了自动重连。
"""
import threading

import pymysql

from config import DB_CONFIG

_local = threading.local()


def connect():
    """新建一条数据库连接，返回行结果为字典。"""
    return pymysql.connect(
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=False,
        **DB_CONFIG,
    )


def get_db():
    """取得当前线程绑定的连接，失效时自动重连。"""
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = connect()
        _local.conn = conn
        return conn
    try:
        conn.ping(reconnect=True)
    except Exception:
        try:
            conn.close()
        except Exception:
            pass
        conn = connect()
        _local.conn = conn
    return conn


def close_db(_exc=None):
    """请求结束：回滚未提交事务，连接保留给该线程的下一个请求。"""
    conn = getattr(_local, "conn", None)
    if conn is None:
        return
    try:
        conn.rollback()
    except Exception:
        try:
            conn.close()
        except Exception:
            pass
        _local.conn = None


def query(sql, args=(), one=False):
    """执行查询。one=True 时返回单行（dict）或 None。"""
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(sql, args)
        rows = cur.fetchall()
    if one:
        return rows[0] if rows else None
    return rows


def execute(sql, args=()):
    """执行写操作并立即提交，返回受影响行数。"""
    conn = get_db()
    with conn.cursor() as cur:
        affected = cur.execute(sql, args)
    conn.commit()
    return affected


def executemany(sql, seq):
    conn = get_db()
    with conn.cursor() as cur:
        affected = cur.executemany(sql, seq)
    conn.commit()
    return affected

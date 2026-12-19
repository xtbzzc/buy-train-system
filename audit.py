# -*- coding: utf-8 -*-
"""操作审计：记录管理员与用户的关键动作。

用独立连接写入，避免在业务事务中途 commit 打断事务。
"""
from flask import request, session

import db


def _client_ip():
    forwarded = request.headers.get("CF-Connecting-IP") or ""
    if not forwarded:
        forwarded = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    return (forwarded or request.remote_addr or "")[:64]


def log(action, target="", detail="", user_id=None, username=None, role=None):
    try:
        if user_id is None:
            user_id = session.get("user_id")
        if username is None:
            username = session.get("username") or ""
        if role is None:
            role = session.get("role") or ""
        conn = db.connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO audit_log (user_id, username, role, action, target, detail, ip)"
                    " VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (user_id, str(username)[:64], str(role)[:16], action[:40],
                     str(target)[:64], str(detail)[:500], _client_ip()),
                )
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


def recent(limit=100, action=None):
    sql = "SELECT * FROM audit_log"
    args = []
    if action:
        sql += " WHERE action=%s"
        args.append(action)
    sql += " ORDER BY id DESC LIMIT %s"
    args.append(limit)
    return db.query(sql, tuple(args), one=False)


def stats(days=7):
    return db.query(
        "SELECT action, COUNT(*) AS n FROM audit_log"
        " WHERE created_at >= NOW() - INTERVAL %s DAY GROUP BY action ORDER BY n DESC",
        (days,),
    )

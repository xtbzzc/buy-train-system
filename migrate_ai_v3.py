# -*- coding: utf-8 -*-
"""AI 行程 v3：增加请求复用键。"""
import db

cols = db.query("SHOW COLUMNS FROM ai_plans LIKE 'request_key'")
if not cols:
    db.execute("ALTER TABLE ai_plans ADD COLUMN request_key CHAR(40) NULL AFTER plan_json")
    print("added request_key")
else:
    print("request_key exists")

idx = db.query("SHOW INDEX FROM ai_plans WHERE Key_name='idx_request_key'")
if not idx:
    db.execute("ALTER TABLE ai_plans ADD INDEX idx_request_key (user_id, request_key)")
    print("added idx_request_key")
else:
    print("idx_request_key exists")

# -*- coding: utf-8 -*-
"""AI 一句话行程回归：模拟外部大模型，验证意图解析、真实车次、结果页与后台配置。"""
import json
import os
import re
import sys
import threading
import time
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

os.environ["AI_IMAGE"] = "off"

import requests

import ai_service
import db

BASE = "http://127.0.0.1:5000"
MOCK_PORT = 8099
DEPART = (date.today() + timedelta(days=5)).isoformat()
ok = 0
fail = 0
state = {"intent_calls": 0, "plan_calls": 0}


def check(name, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print("  PASS  %s %s" % (name, extra))
    else:
        fail += 1
        print("  FAIL  %s %s" % (name, extra))


def intent_payload():
    return {
        "city": "武汉", "origin": "黄冈", "days": 2, "date": DEPART,
        "companions": "朋友", "budget": "舒适", "pace": "适中",
        "interests": ["人文历史", "美食"], "notes": "想看黄鹤楼和东湖，预算1500",
    }


def plan_payload():
    return {
        "city": "武汉", "title": "武汉两日：黄鹤楼与东湖",
        "summary": "第一天看黄鹤楼、户部巷，第二天东湖和江汉路，坐高铁往返。",
        "best_time": "春秋两季", "ticket_advice": "建议坐上午的高铁，到武汉后先放行李再去黄鹤楼。",
        "days": [
            {"day": 1, "date": DEPART, "theme": "黄鹤楼与老城小吃",
             "spots": [
                 {"name": "黄鹤楼", "name_en": "Yellow Crane Tower", "type": "人文",
                  "time": "上午", "duration": "2小时", "ticket": "约70元", "reason": "武汉地标，登楼看长江。"},
                 {"name": "户部巷", "name_en": "Hubu Alley", "type": "美食",
                  "time": "中午", "duration": "1.5小时", "ticket": "免费", "reason": "热干面、豆皮一条街。"},
             ],
             "meals": [{"name": "户部巷", "dish": "热干面"}],
             "transport": "地铁 5 号线到司门口黄鹤楼站", "tips": "周末人多，早点去"},
            {"day": 2, "date": DEPART, "theme": "东湖绿道与江汉路",
             "spots": [
                 {"name": "东湖", "name_en": "East Lake Wuhan", "type": "自然",
                  "time": "上午", "duration": "3小时", "ticket": "免费", "reason": "绿道骑行，湖景开阔。"},
                 {"name": "江汉路", "name_en": "Jianghan Road", "type": "休闲",
                  "time": "下午", "duration": "2小时", "ticket": "免费", "reason": "老建筑和商业街。"},
             ],
             "meals": [{"name": "江汉路", "dish": "小龙虾"}],
             "transport": "地铁 8 号线转 2 号线", "tips": "返程预留 1 小时到站"},
        ],
        "budget": {"level": "舒适", "total": "1200-1600元/人",
                   "breakdown": [{"item": "住宿", "amount": "400-600元"},
                                 {"item": "餐饮", "amount": "300-400元"}]},
        "packing": ["身份证", "充电宝"], "notes": ["提前 30 分钟进站"],
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        messages = body.get("messages") or []
        system = messages[0].get("content", "") if messages else ""
        if "旅行需求解析器" in system:
            state["intent_calls"] += 1
            content = json.dumps(intent_payload(), ensure_ascii=False)
        else:
            state["plan_calls"] += 1
            content = json.dumps(plan_payload(), ensure_ascii=False)
        data = {
            "id": "mock", "object": "chat.completion",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        }
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def login(username, password):
    sess = requests.Session()
    r = sess.post(BASE + "/auth/login", data={"username": username, "password": password},
                  timeout=20, allow_redirects=True)
    check("登录 " + username, r.status_code == 200 and "我的订单" in r.text)
    return sess


def main():
    server = HTTPServer(("127.0.0.1", MOCK_PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    original = db.query("SELECT * FROM ai_settings WHERE id=1", one=True)
    try:
        ai_service.save_settings("cloud", "http://127.0.0.1:%d/v1" % MOCK_PORT, "test-key", "mock")
        ai_service._settings_cache.update(ts=0.0, data=None)
        time.sleep(1.3)
        print("  web status:", requests.get(BASE + "/ai/status", timeout=20).text[:220])

        print("[1] 页面")
        r = requests.get(BASE + "/ai/", timeout=20)
        check("AI 首页 200", r.status_code == 200)
        check("一句话输入框", 'name="prompt"' in r.text and "textarea" in r.text)

        print("[2] 后台配置")
        admin = login("admin", "admin123")
        r = admin.get(BASE + "/ai/settings", timeout=20)
        check("AI 设置页", r.status_code == 200 and "外部 AI 接口" in r.text)
        r = admin.post(BASE + "/ai/settings/test", json={
            "api_base": "http://127.0.0.1:%d/v1" % MOCK_PORT,
            "api_key": "test-key", "api_model": "mock"}, timeout=30)
        data = r.json()
        check("测试连接", r.status_code == 200 and data.get("ok") is True, str(data.get("latency")))

        print("[3] 一句话生成")
        user = login("zhangsan", "123456")
        user.headers["X-Forwarded-For"] = "10.%d.%d.%d" % (
            int(time.time()) % 250, (os.getpid() + 7) % 250, 9)
        prompt = "下周六从黄冈去武汉玩两天，两个人，想看黄鹤楼和东湖，预算1500"
        r = user.post(BASE + "/ai/plan", data={"prompt": prompt}, timeout=120, allow_redirects=True)
        print("  debug url:", r.url)
        print("  debug toast:", re.findall(r'toast[^>]*>([^<]{1,200})', r.text)[:4])
        check("跳到结果页", r.status_code == 200 and "/ai/plan/" in r.url)
        check("结果页有需求原文", prompt in r.text)
        check("结果页有每日安排", r.text.count('class="ai-day"') == 2)
        check("结果页有购票方案", "购票方案" in r.text)
        check("结果页有景点", "黄鹤楼" in r.text and "东湖" in r.text)
        check("调用两次模型", state["intent_calls"] >= 1 and state["plan_calls"] >= 1,
              "intent=%d plan=%d" % (state["intent_calls"], state["plan_calls"]))

        db.get_db().rollback()  # 结束旧快照，确保读到 Web 进程刚写入的行
        m = re.search(r"/ai/plan/([A-Za-z0-9_\-]+)", r.url)
        token = m.group(1) if m else ""
        row = db.query("SELECT * FROM ai_plans WHERE share_token=%s", (token,), one=True) if token else None
        check("写入数据库", bool(row))
        if row:
            plan = json.loads(row["plan_json"])
            check("保存原话", row["prompt"] == prompt)
            check("两天行程", len(plan["days"]) == 2)
            check("购票建议", bool(plan.get("ticket_advice")))
            print("  trains:", json.dumps(plan.get("trains"), ensure_ascii=False)[:200])
            check("真实车次字段", isinstance(plan.get("trains"), list))
        h = user.get(BASE + "/ai/history", timeout=20)
        check("历史页", h.status_code == 200 and "武汉" in h.text)
        if token:
            d = user.post(BASE + "/ai/plan/%s/delete" % token, timeout=20, allow_redirects=True)
            check("删除行程", d.status_code == 200 and "行程已删除" in d.text)
    finally:
        if original:
            ai_service.save_settings(
                original.get("provider") or "cloud", original.get("api_base") or "",
                original.get("api_key") or "", original.get("api_model") or "deepseek-chat",
            )
        ai_service._settings_cache.update(ts=0.0, data=None)
        server.shutdown()

    print("RESULT ok=%d fail=%d" % (ok, fail))
    return 0 if fail == 0 else 2


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""AI 行程规划：本地 llama.cpp / 任意 OpenAI 兼容云端接口。"""
import hashlib
import json
import os
import re
import socket
import time
from datetime import date, datetime, timedelta

import requests

import cache
import db

AI_HOME = os.getenv("AI_HOME", r"C:\TrainTicketAI")
AI_SERVER = os.getenv("AI_SERVER", "http://127.0.0.1:8082").rstrip("/")
AI_MODEL_PATH = os.getenv(
    "AI_MODEL_PATH",
    os.path.join(AI_HOME, "models", "qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf"),
)
AI_API_BASE = os.getenv("AI_API_BASE", "").rstrip("/")
AI_API_KEY = os.getenv("AI_API_KEY", "")
AI_API_MODEL = os.getenv("AI_API_MODEL", "deepseek-chat")
AI_PROVIDER = os.getenv("AI_PROVIDER", "cloud").lower()
AI_TIMEOUT = int(os.getenv("AI_TIMEOUT", "240"))
AI_MAX_TOKENS = int(os.getenv("AI_MAX_TOKENS", "3600"))
PROMPT_VERSION = "v7"

_server_cache = {"ts": 0.0, "ok": False}
_settings_cache = {"ts": 0.0, "data": None}


class AIError(RuntimeError):
    pass


class AIUnavailable(AIError):
    pass


def _normalize_base(base):
    base = (base or "").strip().rstrip("/")
    if not base:
        return ""
    for suffix in ("/chat/completions", "/completions"):
        if base.endswith(suffix):
            base = base[: -len(suffix)].rstrip("/")
    tail = base.split("://", 1)[-1]
    if "/" not in tail:
        base += "/v1"
    return base


def _is_glm5(model):
    """GLM-5 系列默认会思考，必须显式给 reasoning_effort 并留足输出预算。"""
    return (model or "").strip().lower().startswith("glm-5")


def _is_deepseek_v4(model):
    """DeepSeek-V4 系列（如中转站的 deepseek-v4.1-flash）也会先吐 reasoning_content。"""
    return (model or "").strip().lower().startswith("deepseek-v4")


def _load_db_settings():
    now = time.time()
    if _settings_cache["data"] is not None and now - _settings_cache["ts"] < 1:
        return _settings_cache["data"]
    row = None
    try:
        row = db.query(
            "SELECT provider, api_base, api_key, api_model FROM ai_settings WHERE id=1",
            one=True,
        )
    except Exception:
        row = None
    _settings_cache.update(ts=now, data=row)
    return row


def settings():
    row = _load_db_settings() or {}
    provider = (row.get("provider") or AI_PROVIDER or "cloud").lower()
    if provider not in ("cloud", "local", "auto", "off"):
        provider = "cloud"
    return {
        "provider": provider,
        "api_base": _normalize_base(row.get("api_base") or AI_API_BASE),
        "api_key": (row.get("api_key") or AI_API_KEY or "").strip(),
        "api_model": (row.get("api_model") or AI_API_MODEL or "deepseek-chat").strip(),
        "timeout": AI_TIMEOUT,
        "max_tokens": AI_MAX_TOKENS,
    }


def save_settings(provider, api_base, api_key, api_model, clear_key=False):
    provider = (provider or "cloud").lower()
    if provider not in ("cloud", "local", "auto", "off"):
        provider = "cloud"
    base = _normalize_base(api_base)
    model = (api_model or "deepseek-chat").strip()[:80]
    old = db.query("SELECT api_key FROM ai_settings WHERE id=1", one=True) or {}
    key = "" if clear_key else ((api_key or "").strip() or old.get("api_key") or "")
    db.execute(
        "INSERT INTO ai_settings (id, provider, api_base, api_key, api_model)"
        " VALUES (1,%s,%s,%s,%s)"
        " ON DUPLICATE KEY UPDATE provider=VALUES(provider), api_base=VALUES(api_base),"
        " api_key=VALUES(api_key), api_model=VALUES(api_model)",
        (provider, base[:255], key[:255], model),
    )
    _settings_cache.update(ts=0.0, data=None)
    return settings()


def mask_key(key):
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return key[:4] + "****" + key[-4:]


def _server_ok(force=False):
    now = time.time()
    if not force and now - _server_cache["ts"] < 15:
        return _server_cache["ok"]
    ok = False
    try:
        host = AI_SERVER.split("//", 1)[-1]
        host, _, port = host.partition(":")
        with socket.create_connection((host or "127.0.0.1", int(port or 80)), timeout=0.4):
            ok = True
    except Exception:
        ok = False
    _server_cache.update(ts=now, ok=ok)
    return ok


def provider():
    cfg = settings()
    mode = cfg["provider"]
    if mode == "off":
        return "off"
    if mode in ("cloud", "auto") and cfg["api_base"] and cfg["api_key"]:
        return "cloud"
    if mode == "local" and _server_ok():
        return "local"
    if mode == "auto" and _server_ok():
        return "local"
    return "off"


def available():
    return provider() != "off"


def status():
    cfg = settings()
    return {
        "provider": provider(),
        "mode": cfg["provider"],
        "server": AI_SERVER,
        "server_ok": _server_ok(force=True),
        "model": AI_MODEL_PATH,
        "model_exists": os.path.isfile(AI_MODEL_PATH),
        "cloud_base": cfg["api_base"],
        "cloud_key": bool(cfg["api_key"]),
        "cloud_model": cfg["api_model"],
        "timeout": cfg["timeout"],
    }


def test_cloud(api_base, api_key, api_model):
    base = _normalize_base(api_base)
    key = (api_key or "").strip()
    if not base or not key:
        raise AIError("请先填写 API 地址和 Key")
    model = (api_model or "deepseek-chat").strip()
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "只回复两个字：正常"}],
        "temperature": 0,
        "max_tokens": 8,
    }
    if _is_glm5(model):
        payload.update({
            "max_tokens": 2000,
            "temperature": 1,
            "top_p": 0.95,
            "thinking": {"type": "enabled"},
            "reasoning_effort": "low",
        })
    elif _is_deepseek_v4(model):
        # 思考 token 也算进 max_tokens，8 个 token 会被思考吃光导致正文为空
        payload.update({
            "max_tokens": 400,
            "reasoning_effort": "low",
            "top_p": 0.95,
        })
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + key}
    started = time.time()
    try:
        resp = requests.post(base + "/chat/completions", json=payload, headers=headers, timeout=25)
    except requests.RequestException as exc:
        raise AIUnavailable("连接失败：%s" % exc)
    cost = round(time.time() - started, 2)
    if resp.status_code != 200:
        raise AIError("接口返回 %s：%s" % (resp.status_code, resp.text[:160]))
    try:
        text = resp.json()["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError):
        raise AIError("接口返回格式异常")
    return {"latency": cost, "reply": (text or "").strip()[:60]}


def _clean_str(value, limit=300):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:limit]


def _clean_list(value, limit=8, item_limit=160):
    if not isinstance(value, list):
        return []
    out = []
    for item in value[:limit]:
        if isinstance(item, dict):
            out.append(item)
        elif str(item).strip():
            out.append(_clean_str(item, item_limit))
    return out


def _city_sequence(req):
    cities = [c for c in (req.get("cities") or [req.get("city")]) if c]
    days = max(1, int(req.get("days") or len(cities) or 1))
    if not cities:
        return []
    raw = req.get("city_days") if isinstance(req.get("city_days"), dict) else {}
    seq = []
    for city in cities:
        try:
            n = int(raw.get(city) or 0)
        except (TypeError, ValueError):
            n = 0
        seq.extend([city] * max(0, n))
    if len(seq) < days:
        base, extra = divmod(days - len(seq), len(cities))
        for idx, city in enumerate(cities):
            seq.extend([city] * (base + (1 if idx < extra else 0)))
    return seq[:days]


def apply_cities(plan, req):
    """把 AI 输出按城市顺序补齐，防止多城市行程全挤在第一个城市。"""
    cities = [c for c in (req.get("cities") or [req.get("city")]) if c]
    if not cities:
        return plan
    plan["cities"] = cities
    plan["city"] = "、".join(cities)
    seq = _city_sequence(req)
    day_cities = [d.get("city") for d in (plan.get("days") or [])]
    if len(cities) > 1 and day_cities and len(set(day_cities)) == 1:
        for idx, day in enumerate(plan.get("days") or []):
            day["city"] = seq[idx] if idx < len(seq) else cities[-1]
    else:
        for idx, day in enumerate(plan.get("days") or []):
            if day.get("city") not in cities:
                day["city"] = seq[idx] if idx < len(seq) else cities[-1]
    return plan


def _normalize(plan):
    if not isinstance(plan, dict):
        raise AIError("AI 返回的不是行程对象")
    days = plan.get("days")
    if not isinstance(days, list) or not days:
        raise AIError("AI 没有生成每日行程")
    cities = []
    for value in plan.get("cities") or []:
        name = _clean_str(value, 20).replace("市", "")
        if name and name not in cities:
            cities.append(name)
    if not cities and plan.get("city"):
        cities = [_clean_str(plan.get("city"), 20).replace("市", "")]
    norm_days = []
    for idx, day in enumerate(days[:8], 1):
        if not isinstance(day, dict):
            continue
        spots = []
        for spot in (day.get("spots") or [])[:4]:
            if not isinstance(spot, dict) or not str(spot.get("name", "")).strip():
                continue
            spots.append({
                "name": _clean_str(spot.get("name"), 40),
                "name_en": _clean_str(spot.get("name_en"), 80),
                "type": _clean_str(spot.get("type"), 10),
                "time": _clean_str(spot.get("time"), 12),
                "duration": _clean_str(spot.get("duration"), 12),
                "ticket": _clean_str(spot.get("ticket"), 30),
                "reason": _clean_str(spot.get("reason"), 160),
                "advice": _clean_str(spot.get("advice") or spot.get("visit_advice"), 180),
                "avoid": _clean_str(spot.get("avoid") or spot.get("pitfall") or spot.get("warning"), 180),
            })
        meals = []
        for meal in (day.get("meals") or [])[:3]:
            if isinstance(meal, dict):
                name = _clean_str(meal.get("name"), 40)
                dish = _clean_str(meal.get("dish"), 60)
                if name or dish:
                    meals.append({"name": name, "dish": dish})
            elif str(meal).strip():
                meals.append({"name": _clean_str(meal, 40), "dish": ""})
        norm_days.append({
            "day": idx,
            "date": _clean_str(day.get("date"), 12),
            "city": _clean_str(day.get("city"), 20).replace("市", ""),
            "start": _clean_str(day.get("start"), 8),
            "end": _clean_str(day.get("end"), 8),
            "theme": _clean_str(day.get("theme"), 40) or "第 %d 天" % idx,
            "spots": spots,
            "meals": meals,
            "transport": _clean_str(day.get("transport"), 180),
            "tips": _clean_str(day.get("tips"), 180),
        })
    if not norm_days:
        raise AIError("AI 行程为空")
    if not cities:
        for day in norm_days:
            if day.get("city") and day["city"] not in cities:
                cities.append(day["city"])
    budget = plan.get("budget") if isinstance(plan.get("budget"), dict) else {}
    breakdown = []
    for item in (budget.get("breakdown") or [])[:6]:
        if isinstance(item, dict):
            breakdown.append({
                "item": _clean_str(item.get("item"), 20),
                "amount": _clean_str(item.get("amount"), 30),
            })
    return {
        "city": "、".join(cities) if cities else _clean_str(plan.get("city"), 32),
        "cities": cities,
        "title": _clean_str(plan.get("title"), 60),
        "summary": _clean_str(plan.get("summary"), 240),
        "best_time": _clean_str(plan.get("best_time"), 80),
        "ticket_advice": _clean_str(plan.get("ticket_advice"), 260),
        "days": norm_days,
        "budget": {
            "level": _clean_str(budget.get("level"), 12),
            "total": _clean_str(budget.get("total"), 40),
            "breakdown": breakdown,
        },
        "packing": [_clean_str(x, 30) for x in (plan.get("packing") or [])[:8] if str(x).strip()],
        "notes": [_clean_str(x, 180) for x in (plan.get("notes") or [])[:6] if str(x).strip()],
    }


def _validate_plan(plan, req):
    """拦住只生成 1 天、或每天只给 2-3 个景点的半成品。"""
    expected = max(1, min(8, int(req.get("days") or 1)))
    days = plan.get("days") or []
    if len(days) < expected:
        raise AIError("AI 只生成了 %d 天，需要 %d 天" % (len(days), expected))
    for idx, day in enumerate(days[:expected]):
        spots = day.get("spots") or []
        last = idx == expected - 1
        need = 2 if last and expected > 1 else 4
        if len(spots) < need:
            raise AIError(
                "第 %d 天只有 %d 个景点，至少需要 %d 个" % (idx + 1, len(spots), need)
            )
    return plan


def _extract_json(text):
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise AIError("AI 没有返回 JSON")
    raw = text[start:end + 1]
    try:
        return json.loads(raw)
    except ValueError:
        fixed = re.sub(r",\s*([}\]])", r"\1", raw)
        try:
            return json.loads(fixed)
        except ValueError as exc:
            raise AIError("AI 返回的 JSON 不完整：%s" % exc)


def _build_messages(req, trains=None):
    system = (
        "你是一名资深中文旅行规划师，擅长把火车出行和城市游玩结合起来。"
        "你只输出一个合法的 JSON 对象，不要 Markdown 代码块，不要任何解释文字。"
        "最多安排 4 个城市，按用户给的顺序分配天数；景点必须真实存在，不确定就不要写；"
        "门票不编造，写“免费”“约XX元”或“以景区为准”。同一天景点要顺路，节奏为“{pace}”。"
        "每个景点除推荐理由外，必须写 advice（怎么玩、预约/入口/最佳时段）和"
        "avoid（避雷点：排队、闭馆、宰客、天气、交通坑等），要具体，不要空话。"
        "avoid 不要只写“注意安全”“人多排队”，要写清哪个门、几点前、周几闭馆、哪里容易被宰。"
        "每个景点补英文名 name_en，方便检索图片。不要输出 JSON 以外的内容。"
    ).format(pace=req.get("pace") or "适中")
    schema = (
        '{"cities":["城市1","城市2"],"title":"一句话主题","summary":"60字以内",'
        '"best_time":"最佳季节或时段","ticket_advice":"购票建议",'
        '"days":[{"day":1,"date":"12-07","city":"城市1","start":"09:30","end":"18:00",'
        '"theme":"当天主题","spots":[{"name":"景点名","name_en":"English name",'
        '"type":"人文/自然/美食/休闲/夜景","time":"上午","duration":"2小时",'
        '"ticket":"免费","reason":"为什么值得去，25字内",'
        '"advice":"怎么玩/预约/入口，25字内","avoid":"避雷点，25字内"}],'
        '"meals":[{"name":"餐馆或小吃街","dish":"代表菜"}],'
        '"transport":"当天交通建议","tips":"当天提醒"}],'
        '"budget":{"level":"经济/舒适/品质","total":"1200-1600元/人",'
        '"breakdown":[{"item":"住宿","amount":"400-600元"}]},'
        '"packing":["要带的东西"],"notes":["出行提醒"]}'
    )
    train_text = "无（没有查到当天车次）"
    if trains:
        parts = []
        for t in trains[:6]:
            depart = t.get("depart") or str(t.get("seg_depart") or "")[:5]
            arrive = t.get("arrive") or str(t.get("seg_arrive") or "")[:5]
            minutes = t.get("minutes") or t.get("seg_minutes") or 0
            price = t.get("price") or t.get("min_price") or "-"
            status = "无票" if t.get("full") else "有票"
            parts.append("%s %s→%s %s-%s 历时%s分 最低¥%s %s" % (
                t.get("train_no"), t.get("from_name"), t.get("to_name"),
                depart, arrive, minutes, price, status,
            ))
        train_text = "；".join(parts)
    cities = req.get("cities") or [req.get("city")]
    city_days = req.get("city_days") or {}
    city_text = "、".join([c for c in cities if c]) or "未说明"
    alloc = "；".join("%s %s 天" % (c, city_days.get(c, "?")) for c in cities if c)
    user = (
        "城市顺序：{cities}\n城市天数分配：{alloc}\n出发城市：{origin}\n出发日期：{date}\n"
        "总游玩天数：{days} 天\n同行人：{companions}\n兴趣偏好：{interests}\n"
        "预算档位：{budget}\n补充要求：{notes}\n第一段真实车次：{trains}\n\n"
        "请严格按下面 JSON 结构输出：days 数组必须有 {days} 项，每天的 city 必须是上面城市之一，"
        "并写 start/end 游玩时间；D1 到 D{days_minus_one} 每天 spots 必须正好 4 个，"
        "最后一天返程可 2-3 个；输出前逐天检查数组长度，少一个就补一个真实景点，不要只写 2-3 个；"
        "每个景点 reason/advice/avoid 各 35 字以内；ticket_advice 按段写清联程车次、换乘和预留时间，"
        "多城市行程要说明每一段怎么买票；总字数控制在 2600 字以内：\n{schema}"
    ).format(
        cities=city_text, alloc=alloc or "按顺序平均分配",
        origin=req.get("origin") or "未说明", date=req.get("date"),
        days=req.get("days"), days_minus_one=max(1, int(req.get("days") or 1) - 1),
        companions=req.get("companions") or "朋友",
        interests=req.get("interests") or "综合", budget=req.get("budget") or "舒适",
        notes=req.get("notes") or "无", trains=train_text, schema=schema,
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _chat(messages, max_tokens=None, temperature=0.6, json_mode=True, reasoning_effort=None):
    cfg = settings()
    prov = provider()
    if prov == "cloud":
        base, key, model = cfg["api_base"], cfg["api_key"], cfg["api_model"]
    elif prov == "local":
        base, key, model = AI_SERVER + "/v1", "", "local"
    else:
        raise AIUnavailable("AI 服务未配置，请管理员在后台「AI设置」填写外部 API")

    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens or cfg["max_tokens"],
    }
    if _is_glm5(model):
        # GLM-5.3-Flash 等 5 系模型始终思考，reasoning token 也算在 max_tokens 里。
        # 默认 max 会吃掉全部预算导致正文为空，这里固定用低/高档位并留足输出空间。
        effort = reasoning_effort or "low"
        payload.update({
            "thinking": {"type": "enabled"},
            "reasoning_effort": effort,
            "top_p": 0.95,
            "max_tokens": max(int(payload["max_tokens"]), 16000 if effort == "high" else 12000),
        })
    elif _is_deepseek_v4(model):
        # DeepSeek-V4（含中转站的 deepseek-v4.1-flash）同样先出 reasoning_content，
        # 思考 token 计入 max_tokens：固定低档思考 + 12000 预算，避免正文被挤成空。
        payload.update({
            "reasoning_effort": "low",
            "top_p": 0.95,
            "max_tokens": max(int(payload["max_tokens"]), 12000),
        })
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    url = base + "/chat/completions"
    timeout = 300 if prov == "local" else cfg["timeout"]
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=timeout)
        if resp.status_code == 400 and "response_format" in resp.text:
            payload.pop("response_format", None)
            resp = requests.post(url, json=payload, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        raise AIUnavailable("AI 接口连接失败：%s" % exc)
    if resp.status_code == 429 or "1113" in resp.text:
        raise AIError("AI 额度不足或请求过多，请联系管理员充值或切换模型")
    if resp.status_code != 200:
        raise AIError("AI 接口返回 %s：%s" % (resp.status_code, resp.text[:160]))
    try:
        data = resp.json()
        choice = data["choices"][0]
        message = choice["message"]
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") for part in content
                if isinstance(part, dict)
            )
        if not content:
            finish = choice.get("finish_reason") or "unknown"
            if message.get("reasoning_content"):
                raise AIError(
                    "AI 只输出了思考过程，正文为空（finish_reason=%s）。"
                    "请降低 reasoning_effort 或增大 max_tokens" % finish
                )
            raise AIError("AI 接口返回了空内容（finish_reason=%s）" % finish)
        return content
    except (ValueError, KeyError, IndexError):
        raise AIError("AI 接口返回格式异常")



_WEEKDAYS = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}


def _relative_date(text, base):
    """把“下周六 / 本周日 / 明天”这类说法转成具体日期，识别不了返回空串。"""
    text = text or ""
    if "大后天" in text:
        return (base + timedelta(days=3)).isoformat()
    if "后天" in text:
        return (base + timedelta(days=2)).isoformat()
    if "明天" in text:
        return (base + timedelta(days=1)).isoformat()
    if "今天" in text:
        return base.isoformat()
    match = re.search(r"(下|本|这)?(?:周|星期|礼拜)([一二三四五六日天])", text)
    if not match:
        return ""
    prefix, weekday = match.group(1) or "", _WEEKDAYS[match.group(2)]
    delta = (weekday - base.weekday()) % 7
    if prefix in ("本", "这"):
        if weekday < base.weekday():
            delta += 7
    elif delta == 0:
        delta = 7
    return (base + timedelta(days=delta)).isoformat()


def _clean_int(value, low, high, default):
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def parse_request(text, default_date=None):
    prompt = (
        "你是旅行需求解析器。从用户这句话里提取结构化信息，只输出 JSON，不要解释。"
        "字段：cities 目的地城市数组（1-4 个，按出行顺序，中文市名不含“市”，必填）；"
        "city 第一个目的地城市；origin 出发城市（没说就空字符串）；"
        "days 游玩天数 1-8 的整数（没说按 3）；city_days 每个城市分配天数对象，如 {\"武汉\":2,\"长沙\":1}；"
        "date 出发日期 YYYY-MM-DD（没说就用给定默认日期）；"
        "round_trip 是否往返（true/false）；"
        "companions 同行人（独自/情侣/朋友/亲子/带父母，没说填朋友）；budget 经济/舒适/品质；"
        "pace 轻松/适中/紧凑；interests 兴趣数组（人文历史/自然风光/美食/休闲/夜景/亲子/购物）；"
        "notes 其他要求原文摘要。"
    )
    today = default_date or time.strftime("%Y-%m-%d")
    user = "今天是 %s，默认出发日期 %s。用户原话：%s" % (today, today, text[:500])
    raw = _chat(
        [{"role": "system", "content": prompt}, {"role": "user", "content": user}],
        max_tokens=500,
        temperature=0.1,
    )
    data = _extract_json(raw)
    cities = []
    for value in data.get("cities") or []:
        name = _clean_str(value, 20).replace("市", "")
        if name and name not in cities:
            cities.append(name)
        if len(cities) >= 4:
            break
    if not cities:
        city = _clean_str(data.get("city"), 20).replace("市", "")
        if city:
            cities = [city]
    if not cities:
        raise AIError("没听出目的地城市，请在这句话里写上“去XX”")
    interests = data.get("interests")
    if isinstance(interests, str):
        interests = [x for x in re.split(r"[、,，/\s]+", interests) if x]
    if not isinstance(interests, list):
        interests = []
    today_date = datetime.strptime(today, "%Y-%m-%d").date()
    rule_date = _relative_date(text, today_date)
    date_text = rule_date or _clean_str(data.get("date"), 10)
    try:
        datetime.strptime(date_text, "%Y-%m-%d")
    except ValueError:
        date_text = today
    days = _clean_int(data.get("days"), 1, 8, 3)
    raw_days = data.get("city_days") if isinstance(data.get("city_days"), dict) else {}
    city_days = {}
    used = 0
    for city in cities:
        n = _clean_int(raw_days.get(city), 1, days, 0)
        if n:
            city_days[city] = n
            used += n
    if not city_days:
        base, extra = divmod(days, len(cities))
        for idx, city in enumerate(cities):
            city_days[city] = base + (1 if idx < extra else 0)
    elif used != days:
        diff = days - used
        city_days[cities[0]] = max(1, city_days.get(cities[0], 1) + diff)
    return {
        "city": cities[0],
        "cities": cities,
        "city_days": city_days,
        "origin": _clean_str(data.get("origin"), 20).replace("市", ""),
        "days": days,
        "date": date_text,
        "round_trip": bool(data.get("round_trip")) or any(
            word in text for word in ("往返", "回程", "回来", "返程")),
        "companions": _clean_str(data.get("companions"), 10) or "朋友",
        "budget": _clean_str(data.get("budget"), 10) or "舒适",
        "pace": _clean_str(data.get("pace"), 10) or "适中",
        "interests": _clean_str("、".join(interests[:4]), 40) or "综合",
        "notes": _clean_str(data.get("notes") or text, 120),
    }



def generate(req, trains=None, force=False):
    cfg = settings()
    signature = "%s|%s|%s" % (cfg["provider"], cfg["api_base"], cfg["api_model"])
    cache_key = "aiplan:" + hashlib.sha1(
        (PROMPT_VERSION + signature + json.dumps(req, ensure_ascii=False, sort_keys=True)
         + json.dumps(trains or [], ensure_ascii=False, sort_keys=True, default=str)).encode("utf-8")
    ).hexdigest()
    if not force:
        cached = cache.get_obj(cache_key)
        if cached:
            return cached, "cache"

    prov = provider()
    if prov == "off":
        raise AIUnavailable("AI 服务未配置，请管理员在后台「AI设置」填写外部 API")

    text = _chat(_build_messages(req, trains), reasoning_effort="high")
    plan = None
    last_error = None
    try:
        plan = _validate_plan(_normalize(_extract_json(text)), req)
    except AIError as exc:
        last_error = exc

    if plan is None:
        # 第一次修复：把完整原文交给模型，避免只看到前 2000 字导致越修越短
        try:
            repair = _build_messages(req, trains) + [
                {"role": "user", "content": (
                    "你上一次生成的完整原文如下：\n" + text +
                    "\n\n上面的结果有问题：%s。请只输出修正后的完整 JSON，" % last_error +
                    "不要解释，不要省略任何一天或任何一个景点；"
                    "D1 到 D%d 每天必须正好 4 个景点，最后一天至少 2 个。"
                    % max(1, int(req.get("days") or 1) - 1)
                )},
            ]
            plan = _validate_plan(_normalize(_extract_json(_chat(
                repair, max_tokens=max(4000, cfg["max_tokens"]), temperature=0.1))), req)
        except AIError as exc:
            last_error = exc

    if plan is None:
        # 第二次修复：重新生成，强制模型检查 JSON 语法和每天景点数量
        try:
            retry = _build_messages(req, trains)
            retry[0]["content"] += (
                " 输出必须是严格合法的 JSON：所有键和字符串用英文双引号，"
                "键和值之间必须有冒号，成员之间必须有逗号，字符串必须闭合，"
                "不能有注释、省略号或 Markdown；输出前逐天检查 days 天数和 spots 数量。"
            )
            plan = _validate_plan(_normalize(_extract_json(_chat(
                retry, max_tokens=max(4000, cfg["max_tokens"]), temperature=0.2))), req)
        except AIError as exc:
            last_error = exc

    if plan is None:
        raise AIError("AI 连续返回了不完整的结果，已自动重试仍失败，请再点一次生成（%s）" % last_error)
    plan["city"] = plan.get("city") or req.get("city")
    apply_cities(plan, req)
    cache.set_obj(cache_key, plan, ex=6 * 3600)
    return plan, prov

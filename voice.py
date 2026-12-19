# -*- coding: utf-8 -*-
"""语音查票：本地 whisper.cpp 转写 + 站名/日期意图解析。"""
import difflib
import os
import re
import socket
import subprocess
import tempfile
import time
import uuid
import wave
from datetime import date, timedelta

import requests
import zhconv

import db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ASR_HOME = os.getenv("ASR_HOME", r"C:\TrainTicketASR")
WHISPER_BIN = os.getenv("WHISPER_BIN", os.path.join(ASR_HOME, "whisper-cli.exe"))
WHISPER_MODEL = os.getenv("WHISPER_MODEL", os.path.join(ASR_HOME, "ggml-small.bin"))
WHISPER_SERVER = os.getenv("WHISPER_SERVER", "http://127.0.0.1:8081").rstrip("/")
WHISPER_THREADS = int(os.getenv("WHISPER_THREADS", "6"))
MAX_SECONDS = float(os.getenv("ASR_MAX_SECONDS", "20"))
MIN_SECONDS = 0.35

PROMPT = (
    "普通话查询火车票。站名包括：黄冈、黄冈东、黄冈西、武汉、汉口、武昌、"
    "鄂州、黄石、麻城北、浠水、蕲春、武穴。"
)

ALIASES = {
    "黄刚": "黄冈", "黄岗": "黄冈", "黄钢": "黄冈", "黄缸": "黄冈",
    "武汗": "武汉", "五汉": "武汉", "武含": "武汉", "吴汉": "武汉",
    "汉囗": "汉口", "武倡": "武昌", "武昌站": "武昌",
    "鄂洲": "鄂州", "黄师": "黄石", "黄拾": "黄石",
    "马城北": "麻城北", "麻城": "麻城",
    "稀水": "浠水", "希水": "浠水", "齐春": "蕲春", "武学": "武穴",
    "黄冈市": "黄冈", "武汉市": "武汉",
}

_place_cache = {"ts": 0.0, "items": [], "by_len": {}}
_server_cache = {"ts": 0.0, "ok": False}


def _clean(text):
    text = (text or "").strip()
    text = zhconv.convert(text, "zh-cn")
    text = re.sub(r"\s+", "", text)
    return text.strip("。，！？、,.!?")


def _server_ok(force=False):
    now = time.time()
    if not force and now - _server_cache["ts"] < 20:
        return _server_cache["ok"]
    ok = False
    try:
        host = WHISPER_SERVER.split("//", 1)[-1]
        host, _, port = host.partition(":")
        with socket.create_connection((host or "127.0.0.1", int(port or 80)), timeout=0.4):
            ok = True
    except Exception:
        ok = False
    _server_cache.update(ts=now, ok=ok)
    return ok


def available():
    return os.path.isfile(WHISPER_BIN) and os.path.isfile(WHISPER_MODEL)


def _read_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return _clean(f.read())
    except OSError:
        return ""


def transcribe(wav_path):
    """优先走常驻 whisper-server，失败时退回命令行。"""
    if _server_ok():
        try:
            with open(wav_path, "rb") as f:
                resp = requests.post(
                    WHISPER_SERVER + "/inference",
                    files={"file": ("voice.wav", f, "audio/wav")},
                    data={"temperature": "0", "response_format": "json", "language": "zh"},
                    timeout=90,
                )
            if resp.ok:
                try:
                    text = _clean(resp.json().get("text", ""))
                except ValueError:
                    text = _clean(resp.text)
                if text:
                    return text
        except requests.RequestException:
            pass

    if not available():
        raise RuntimeError("语音识别组件未安装")

    base = os.path.join(tempfile.gettempdir(), "train_asr", uuid.uuid4().hex)
    os.makedirs(os.path.dirname(base), exist_ok=True)
    cmd = [
        WHISPER_BIN, "-m", WHISPER_MODEL, "-f", wav_path,
        "-l", "zh", "-t", str(WHISPER_THREADS), "-nt",
        "-bs", "1", "-bo", "1", "-nf",
        "-otxt", "-of", base, "--prompt", PROMPT,
    ]
    flags = 0x08000000 if os.name == "nt" else 0
    try:
        subprocess.run(
            cmd, timeout=120, creationflags=flags,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )
        return _read_text(base + ".txt")
    finally:
        for suffix in (".txt", ".json", ".srt", ".vtt", ".csv"):
            try:
                os.remove(base + suffix)
            except OSError:
                pass


def wav_info(path):
    """校验浏览器上传的 WAV：16k、单声道、16bit。"""
    with wave.open(path, "rb") as wf:
        channels = wf.getnchannels()
        width = wf.getsampwidth()
        rate = wf.getframerate()
        seconds = wf.getnframes() / float(rate or 1)
    if channels != 1 or width != 2 or rate != 16000:
        raise ValueError("音频格式需为 16kHz 单声道 16bit WAV")
    if seconds < MIN_SECONDS:
        raise ValueError("说话时间太短，请按住多说几个字")
    if seconds > MAX_SECONDS:
        raise ValueError("单次语音不能超过 %d 秒" % int(MAX_SECONDS))
    return seconds


def _places():
    now = time.time()
    if _place_cache["items"] and now - _place_cache["ts"] < 3600:
        return _place_cache["items"], _place_cache["by_len"]
    rows = db.query("SELECT id, name, city FROM stations")
    items = []
    cities = set()
    for row in rows:
        items.append({"name": row["name"], "kind": "station", "id": row["id"], "city": row["city"]})
        if row["city"]:
            cities.add(row["city"])
    for city in cities:
        items.append({"name": city, "kind": "city", "id": None, "city": city})
    items.sort(key=lambda p: -len(p["name"]))
    by_len = {}
    for p in items:
        by_len.setdefault(len(p["name"]), []).append(p)
    _place_cache.update(ts=now, items=items, by_len=by_len)
    return items, by_len


def _match_place(segment):
    if not segment:
        return None
    items, by_len = _places()
    for p in items:
        if p["name"] in segment:
            return p
    best = None
    best_score = 0.0
    for size in range(2, min(6, len(segment)) + 1):
        for i in range(0, len(segment) - size + 1):
            window = segment[i:i + size]
            for p in by_len.get(size, []):
                score = difflib.SequenceMatcher(None, window, p["name"]).ratio()
                if score > best_score:
                    best, best_score = p, score
    if best is not None and best_score >= 0.8:
        return best
    return None


def _cn_num(raw):
    raw = raw.strip()
    if raw.isdigit():
        return int(raw)
    digits = {"零": 0, "一": 1, "二": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    if raw == "十":
        return 10
    if "十" in raw:
        left, _, right = raw.partition("十")
        return digits.get(left, 0) * 10 + (digits.get(right, 0) if right else 0)
    return digits.get(raw, 0)


def _parse_date(text, today):
    offset = None
    for kw, days in (("大后天", 3), ("后天", 2), ("明天", 1), ("明日", 1),
                     ("今天", 0), ("今日", 0)):
        if kw in text:
            offset = days
            break
    if offset is not None:
        return today + timedelta(days=offset)

    m = re.search(r"([一二三四五六七八九十\d]{1,3})月([一二三四五六七八九十\d]{1,3})[日号]", text)
    if m:
        month, day = _cn_num(m.group(1)), _cn_num(m.group(2))
        if 1 <= month <= 12 and 1 <= day <= 31:
            try:
                target = date(today.year, month, day)
                if target < today - timedelta(days=30):
                    target = date(today.year + 1, month, day)
                return target
            except ValueError:
                pass

    m = re.search(r"(下下|下|这|本)?(?:周|星期|礼拜)([一二三四五六日天])", text)
    if m:
        prefix, weekday = m.group(1), m.group(2)
        target_idx = "一二三四五六日".index(weekday) if weekday != "天" else 6
        delta = (target_idx - today.weekday()) % 7
        if prefix == "下下":
            delta += 14
        elif prefix == "下" and delta == 0:
            delta = 7
        return today + timedelta(days=delta)

    return today


def _parse_period(text):
    for kw, label in (("凌晨", "凌晨"), ("早上", "早上"), ("上午", "上午"),
                      ("中午", "中午"), ("下午", "下午"), ("傍晚", "傍晚"),
                      ("晚上", "晚上"), ("夜里", "晚上"), ("夜间", "晚上")):
        if kw in text:
            return label
    return ""


def _date_label(target, today):
    diff = (target - today).days
    prefix = {0: "今天", 1: "明天", 2: "后天", 3: "大后天"}.get(diff, "")
    week = "周" + "一二三四五六日"[target.weekday()]
    if prefix:
        return "%s %s %s" % (prefix, target.strftime("%m-%d"), week)
    return "%s %s" % (target.strftime("%m-%d"), week)


def parse(text):
    raw = _clean(text)
    normalized = raw
    for wrong, right in ALIASES.items():
        normalized = normalized.replace(wrong, right)
    compact = re.sub(r"[，。！？、,.!?；;：:\s]", "", normalized)
    today = date.today()

    from_place = to_place = None
    candidates = []
    for key in ("到", "至", "道", "去"):
        pos = compact.rfind(key)
        if pos <= 0:
            continue
        left, right = compact[:pos], compact[pos + 1:]
        if "从" in left:
            left = left[left.rfind("从") + 1:]
        fp, tp = _match_place(left), _match_place(right)
        candidates.append((fp, tp))
        if fp and tp:
            from_place, to_place = fp, tp
            break
    if to_place is None:
        for fp, tp in candidates:
            if tp:
                from_place, to_place = fp, tp
                break
    if to_place is None:
        m = re.search(r"(?:去|到)(.+)$", compact)
        if m:
            to_place = _match_place(m.group(1))

    target = _parse_date(compact, today)
    if target < today:
        target = today
    if target > today + timedelta(days=29):
        target = today + timedelta(days=29)
    period = _parse_period(compact)

    parts = []
    if from_place:
        parts.append("从" + from_place["name"])
    if to_place:
        parts.append("到" + to_place["name"])
    parts.append(_date_label(target, today))
    if period:
        parts.append(period)
    message = "，".join(parts)

    return {
        "text": raw,
        "from": from_place,
        "to": to_place,
        "date": target.isoformat(),
        "date_label": _date_label(target, today),
        "period": period,
        "message": message,
        "ok": bool(from_place and to_place),
        "reason": "" if (from_place and to_place) else "没有听清出发站或到达站，请再说一次，例如：明天从黄冈到武汉",
    }

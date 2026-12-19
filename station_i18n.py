# -*- coding: utf-8 -*-
"""站名拼音检索。

外籍版界面把站名显示成拼音（Beijingnan / Shanghaihongqiao），
用户在搜索框里输入的也是拼音，所以需要把拼音反查回中文站名再查库。
数据来自 12306 站名表（含全拼与简拼），只读一次并缓存。
"""
import os
import re

_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "station_name.js")
_ENTRIES = None


def _load():
    global _ENTRIES
    if _ENTRIES is not None:
        return _ENTRIES
    _ENTRIES = []
    try:
        if os.path.exists(_FILE):
            raw = open(_FILE, encoding="utf-8").read()
            for item in raw.split("@")[1:]:
                p = item.split("|")
                if len(p) < 5:
                    continue
                name = re.sub(r"\s+", "", p[1])
                py = (p[3] or "").strip().lower()
                short = (p[4] or "").strip().lower()
                if name and py:
                    _ENTRIES.append((name, py, short))
    except Exception:
        _ENTRIES = []
    return _ENTRIES


def has_cjk(text):
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


def match_names(query, limit=30):
    """拼音/英文 -> 中文站名列表（精确 > 前缀 > 包含）。"""
    key = re.sub(r"[^a-z0-9]", "", (query or "").lower())
    if not key:
        return []
    exact, prefix, fuzzy = [], [], []
    for name, py, short in _load():
        if py == key or short == key:
            exact.append(name)
        elif py.startswith(key):
            prefix.append(name)
        elif key in py:
            fuzzy.append(name)
    out = []
    for group in (exact, prefix, fuzzy):
        for n in group:
            if n not in out:
                out.append(n)
        if len(out) >= limit:
            break
    return out[:limit]


_NAME_MAP = None
_CITY_MAP = None


def _name_map():
    global _NAME_MAP
    if _NAME_MAP is None:
        _NAME_MAP = {name: (py[:1].upper() + py[1:]) for name, py, _ in _load()}
    return _NAME_MAP


def _city_map():
    """城市 -> 拼音：优先找同名车站，否则用同城最短站名的拼音。"""
    global _CITY_MAP
    if _CITY_MAP is None:
        _CITY_MAP = {}
        try:
            import db
            rows = db.query(
                "SELECT city, name FROM stations WHERE code <> ''"
                " ORDER BY CHAR_LENGTH(name)")
            nm = _name_map()
            for r in rows:
                city = r["city"]
                if city and city not in _CITY_MAP and r["name"].startswith(city) and r["name"] in nm:
                    _CITY_MAP[city] = nm[r["name"]]
            for r in rows:
                city = r["city"]
                if city and city not in _CITY_MAP and r["name"] in nm:
                    _CITY_MAP[city] = nm[r["name"]]
        except Exception:
            pass
    return _CITY_MAP


def to_pinyin(name):
    """中文站名/城市名 -> 拼音；查不到原样返回。"""
    if not name:
        return name
    return _name_map().get(name) or _city_map().get(name) or name

# -*- coding: utf-8 -*-
"""按景点名从 360 图片搜索取实景图，缓存到 static/ai_images；失败时回退 Wikimedia。"""
import hashlib
import json
import os
import re

import requests

IMAGE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "ai_images")
SO_API = "https://image.so.com/j"
WIKI_API = "https://commons.wikimedia.org/w/api.php"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
BAD_WORDS = ("map", "location", "logo", "flag", "diagram", "plan", "seal", "coat of arms",
             "icon", "svg", "chart", "montage", "collage", "station", "metro", "subway",
             "entrance", "platform", "railway", "airport", "bus stop", "street sign",
             "地图", "图标", "标志", "简笔画", "路线图", "示意图", "壁纸", "表情包",
             "海报", "宣传海报", "门票", "攻略", "排行榜", "旅游胜地", "世界名胜")


def _safe_name(text):
    return re.sub(r"[^\w\u4e00-\u9fff-]+", "_", (text or "").strip())[:40] or "spot"


def _is_bad(text):
    low = (text or "").lower()
    return any(word in low for word in BAD_WORDS)


def _pick_so(items, name, name_en, city):
    """从 360 结果里挑一张标题相关、横图优先、分辨率够用的实景图。"""
    terms = [t for t in (name, name_en) if t]
    best = None
    for idx, item in enumerate(items):
        title = (item.get("title") or item.get("litetitle") or "").strip()
        url = (item.get("thumb") or item.get("img") or "").strip()
        page = (item.get("link") or item.get("comm_purl") or "").strip()
        if not url or not re.search(r"\.(jpg|jpeg|png|webp)(\?|$)", url, re.I):
            continue
        if _is_bad(title) or _is_bad(url):
            continue
        hit = next((t for t in terms if t and (t in title or t.lower() in title.lower())), "")
        if not hit:
            continue
        try:
            width = int(item.get("width") or 0)
            height = int(item.get("height") or 0)
        except (TypeError, ValueError):
            width = height = 0
        ratio = (width / float(height)) if width and height else 0
        score = 0
        if hit == name:
            score += 10
        else:
            score += 5
        if city and city in title:
            score += 3
        if 1.15 <= ratio <= 2.1:
            score += 6
        elif 0.8 <= ratio < 1.15:
            score += 2
        if width >= 1000:
            score += 3
        elif width >= 700:
            score += 2
        elif width >= 400:
            score += 1
        if height >= 500:
            score += 1
        if "sina" in page or "qq.com" in page or "ifeng" in page or "sohu" in page:
            score += 1
        meta = {
            "url": url,
            "fallback": (item.get("img") or "").strip() if item.get("img") != url else "",
            "page": page,
            "credit": "网络图片 · %s" % (item.get("site") or "360图片"),
            "license": "版权归原作者",
            "score": score,
            "_index": idx,
        }
        if best is None or (meta["score"], -idx) > (best["score"], -best["_index"]):
            best = meta
    return best


def _search_so(query, name, name_en, city):
    headers = dict(UA)
    headers["Referer"] = "https://image.so.com/"
    resp = requests.get(
        SO_API,
        params={"q": query, "src": "srp", "correct": query, "sn": 0, "pn": 30},
        headers=headers, timeout=15,
    )
    if resp.status_code != 200:
        return None
    try:
        items = (resp.json() or {}).get("list") or []
    except ValueError:
        return None
    return _pick_so(items, name, name_en, city)


def _pick_wiki(pages, terms):
    best = None
    for page in pages:
        info = (page.get("imageinfo") or [{}])[0]
        title = (page.get("title") or "").lower()
        if _is_bad(title):
            continue
        url = info.get("thumburl") or info.get("url")
        if not url or not re.search(r"\.(jpg|jpeg|png)$", url.split("?")[0], re.I):
            continue
        width = info.get("thumbwidth") or info.get("width") or 0
        height = info.get("thumbheight") or info.get("height") or 0
        if width < 500 or height < 320:
            continue
        ratio = width / float(height or 1)
        score = 0
        if 1.15 <= ratio <= 2.2:
            score += 3
        if width >= 800:
            score += 2
        if any(t and t.lower() in title for t in terms):
            score += 6
        meta = info.get("extmetadata") or {}
        credit = re.sub(r"<[^>]+>", "", (meta.get("Artist") or {}).get("value") or "")
        license_name = re.sub(r"<[^>]+>", "", (meta.get("LicenseShortName") or {}).get("value") or "")
        item = {
            "url": url,
            "page": info.get("descriptionurl") or "",
            "credit": (credit or "Wikimedia Commons")[:80],
            "license": license_name[:40],
            "score": score,
        }
        if best is None or item["score"] > best["score"]:
            best = item
    return best


def _search_wiki(query, terms):
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": query, "gsrnamespace": 6, "gsrlimit": 12,
        "prop": "imageinfo", "iiprop": "url|size|extmetadata", "iiurlwidth": 800,
    }
    resp = requests.get(WIKI_API, params=params, headers=UA, timeout=15)
    if resp.status_code != 200:
        return None
    pages = (((resp.json() or {}).get("query") or {}).get("pages") or {}).values()
    return _pick_wiki(list(pages), terms)


def _download(url, target):
    headers = dict(UA)
    headers["Referer"] = "https://image.so.com/"
    try:
        resp = requests.get(url, headers=headers, timeout=25)
        if resp.status_code != 200 or len(resp.content) < 10000:
            return False
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "image" not in ctype and not re.search(r"\.(jpg|jpeg|png|webp)(\?|$)", url, re.I):
            return False
        with open(target, "wb") as fh:
            fh.write(resp.content)
        return True
    except (requests.RequestException, OSError):
        return False


def get_spot_image(spot, city):
    if os.getenv("AI_IMAGE", "on").lower() == "off":
        return None
    name = (spot.get("name") or "").strip()
    name_en = (spot.get("name_en") or "").strip()
    if not name and not name_en:
        return None
    key = hashlib.sha1(("v2|%s|%s" % (name, city)).encode("utf-8")).hexdigest()[:16]
    os.makedirs(IMAGE_DIR, exist_ok=True)
    meta_path = os.path.join(IMAGE_DIR, key + ".json")
    if os.path.isfile(meta_path):
        try:
            with open(meta_path, encoding="utf-8") as fh:
                meta = json.load(fh)
            if os.path.isfile(os.path.join(IMAGE_DIR, meta.get("file", ""))):
                return meta
        except (ValueError, OSError):
            pass

    terms = [t for t in (name, name_en) if t]
    queries = []
    if name:
        queries.extend(["%s %s" % (name, city), "%s 风景区" % name, "%s 实景" % name, name])
    if name_en:
        queries.extend(["%s %s" % (name_en, city), name_en])
    hit = None
    for query in queries:
        try:
            hit = _search_so(query, name, name_en, city)
        except (requests.RequestException, ValueError):
            hit = None
        if hit:
            break
    if not hit:
        for query in queries[:3]:
            try:
                hit = _search_wiki(query, terms)
            except (requests.RequestException, ValueError):
                hit = None
            if hit:
                hit["credit"] = hit.get("credit") or "Wikimedia Commons"
                break
    if not hit:
        return None

    ext = os.path.splitext(hit["url"].split("?")[0])[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        ext = ".jpg"
    filename = "%s_%s%s" % (key, _safe_name(name or name_en), ext)
    target = os.path.join(IMAGE_DIR, filename)
    if not _download(hit["url"], target):
        if not hit.get("fallback") or not _download(hit["fallback"], target):
            return None

    meta = {
        "file": filename,
        "url": "/static/ai_images/" + filename,
        "page": hit.get("page") or "",
        "credit": hit.get("credit") or "网络图片",
        "license": hit.get("license") or "版权归原作者",
    }
    try:
        with open(meta_path, "w", encoding="utf-8") as fh:
            json.dump(meta, fh, ensure_ascii=False)
    except OSError:
        pass
    return meta

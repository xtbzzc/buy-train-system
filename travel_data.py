# -*- coding: utf-8 -*-
"""行程增强数据：景点资料、天气、车站到景点距离与交通方式。"""
import html
import math
import re
import threading
import time

import requests

import cache

UA = {"User-Agent": "TrainTicketAI/1.0 (educational demo)"}
AMAP_ROUTE = "https://ditu.amap.com/ssr/api/getCarRoutePlan"
AMAP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
    "Referer": "https://ditu.amap.com/",
}
_mem = {}
_mem_lock = threading.Lock()
_MAP_SEM = threading.Semaphore(6)

BIKE_CITIES = {
    "北京", "上海", "广州", "深圳", "武汉", "长沙", "西安", "成都", "重庆",
    "杭州", "南京", "郑州", "南昌", "合肥", "福州", "厦门", "济南", "青岛",
    "昆明", "贵阳", "南宁", "海口", "天津", "苏州", "宁波", "无锡", "常州",
    "徐州", "太原", "石家庄", "沈阳", "大连", "长春", "哈尔滨", "兰州",
}

WEATHER_TEXT = {
    0: "晴", 1: "晴间多云", 2: "多云", 3: "阴", 45: "雾", 48: "雾凇",
    51: "小毛毛雨", 53: "毛毛雨", 55: "大毛毛雨", 61: "小雨", 63: "中雨",
    65: "大雨", 71: "小雪", 73: "中雪", 75: "大雪", 77: "雪粒",
    80: "阵雨", 81: "中阵雨", 82: "强阵雨", 85: "阵雪", 86: "强阵雪",
    95: "雷阵雨", 96: "雷阵雨伴冰雹", 99: "强雷阵雨伴冰雹",
}

# 常用城市中心坐标，网络地名服务不稳定时兜底；也用于加速。
KNOWN_CITY = {
    "北京": (39.9042, 116.4074), "上海": (31.2304, 121.4737), "广州": (23.1291, 113.2644),
    "深圳": (22.5431, 114.0579), "武汉": (30.5928, 114.3055), "长沙": (28.2282, 112.9388),
    "西安": (34.3416, 108.9398), "成都": (30.5728, 104.0668), "重庆": (29.5630, 106.5516),
    "杭州": (30.2741, 120.1551), "南京": (32.0603, 118.7969), "郑州": (34.7466, 113.6254),
    "南昌": (28.6820, 115.8579), "合肥": (31.8206, 117.2272), "福州": (26.0745, 119.2965),
    "厦门": (24.4798, 118.0894), "济南": (36.6512, 117.1201), "青岛": (36.0671, 120.3826),
    "昆明": (25.0389, 102.7183), "贵阳": (26.6470, 106.6302), "南宁": (22.8170, 108.3665),
    "海口": (20.0440, 110.1999), "天津": (39.0842, 117.2009), "苏州": (31.2989, 120.5853),
    "宁波": (29.8683, 121.5440), "无锡": (31.4912, 120.3119), "常州": (31.8107, 119.9741),
    "徐州": (34.2044, 117.2858), "太原": (37.8706, 112.5489), "石家庄": (38.0428, 114.5149),
    "沈阳": (41.8057, 123.4315), "大连": (38.9140, 121.6147), "长春": (43.8171, 125.3235),
    "哈尔滨": (45.8038, 126.5349), "兰州": (36.0611, 103.8343), "黄冈": (30.4537, 114.8724),
    "麻城": (31.1729, 115.0082), "蕲春": (30.2260, 115.4360), "宜昌": (30.6919, 111.2865),
    "襄阳": (32.0090, 112.1224), "荆州": (30.3350, 112.2397), "黄石": (30.1990, 115.0389),
    "孝感": (30.9245, 113.9165), "咸宁": (29.8413, 114.3224), "鄂州": (30.3916, 114.8949),
}

# 常用景点坐标，优先于网络地名库；坐标来自地图检索，路线仍由 OSRM 实时计算。
KNOWN_SPOT = {
    "黄鹤楼": (30.5443, 114.3025), "户部巷": (30.5455, 114.3020),
    "湖北省博物馆": (30.5620, 114.3650), "东湖": (30.5600, 114.3700),
    "东湖风景区": (30.5600, 114.3700), "武汉长江大桥": (30.5520, 114.2920),
    "武汉大学": (30.5350, 114.3640), "江汉路": (30.5820, 114.2890),
    "江汉路步行街": (30.5820, 114.2890), "汉口江滩": (30.5850, 114.2960),
    "武汉天地": (30.6090, 114.3030),
    "楚河汉街": (30.5580, 114.3370), "昙华林": (30.5530, 114.3160),
    "三峡人家": (30.7912, 111.1613), "三峡大坝": (30.8262, 111.0076),
    "葛洲坝": (30.7330, 111.2830), "宜昌博物馆": (30.6910, 111.2860),
    "清江画廊": (30.4660, 111.1390), "屈原故里": (30.8250, 110.9800),
    "解放碑": (29.5570, 106.5770), "洪崖洞": (29.5620, 106.5790),
    "磁器口": (29.5810, 106.4490), "磁器口古镇": (29.5810, 106.4490),
    "李子坝": (29.5530, 106.5320),
    "长江索道": (29.5520, 106.5790), "武隆天生三桥": (29.3250, 107.7600),
    "大足石刻": (29.7100, 105.8000), "南山一棵树": (29.5300, 106.5970),
    "宽窄巷子": (30.6690, 104.0550), "锦里": (30.6460, 104.0430),
    "锦里古街": (30.6460, 104.0430), "武侯祠": (30.6450, 104.0430), "杜甫草堂": (30.6600, 104.0280),
    "春熙路": (30.6570, 104.0810), "成都大熊猫繁育研究基地": (30.7350, 104.1450),
    "都江堰": (31.0020, 103.6170), "青城山": (30.9020, 103.5680),
    "橘子洲": (28.1960, 112.9610), "岳麓山": (28.1850, 112.9370),
    "湖南省博物馆": (28.2130, 112.9940), "太平老街": (28.1940, 112.9760),
    "西安城墙": (34.2600, 108.9470), "兵马俑": (34.3850, 109.2780),
    "大雁塔": (34.2190, 108.9600), "回民街": (34.2620, 108.9400),
    "西湖": (30.2430, 120.1500), "灵隐寺": (30.2410, 120.1020),
}

# 常用车站坐标；站点名不带“站”时也能匹配。
KNOWN_STATION = {
    "武汉": (30.6097, 114.4190), "武汉站": (30.6097, 114.4190),
    "武昌": (30.5313, 114.3118), "武昌站": (30.5313, 114.3118),
    "汉口": (30.6204, 114.2498), "汉口站": (30.6204, 114.2498),
    "长沙": (28.1958, 113.0110), "长沙站": (28.1958, 113.0110),
    "长沙南": (28.1503, 113.0589), "长沙南站": (28.1503, 113.0589),
    "黄冈东": (30.5088, 114.9814), "黄冈东站": (30.5088, 114.9814),
    "黄冈西": (30.4537, 114.8724), "黄冈西站": (30.4537, 114.8724),
    "宜昌东": (30.6935, 111.3500), "宜昌东站": (30.6935, 111.3500),
    "宜昌北": (30.7453, 111.5100), "宜昌北站": (30.7453, 111.5100),
    "南昌西": (28.6654, 115.9149), "南昌西站": (28.6654, 115.9149),
    "西安北": (34.3760, 108.9370), "西安北站": (34.3760, 108.9370),
    "上海虹桥": (31.1960, 121.3161), "上海虹桥站": (31.1960, 121.3161),
    "北京西": (39.8940, 116.3220), "北京西站": (39.8940, 116.3220),
    "广州南": (22.9890, 113.2690), "广州南站": (22.9890, 113.2690),
    "深圳北": (22.6100, 114.0290), "深圳北站": (22.6100, 114.0290),
    "成都东": (30.6300, 104.1410), "成都东站": (30.6300, 104.1410),
    "重庆北": (29.6070, 106.5510), "重庆北站": (29.6070, 106.5510),
    "杭州东": (30.2910, 120.2120), "杭州东站": (30.2910, 120.2120),
    "南京南": (31.9680, 118.7970), "南京南站": (31.9680, 118.7970),
    "郑州东": (34.7570, 113.7730), "郑州东站": (34.7570, 113.7730),
    "合肥南": (31.8000, 117.3010), "合肥南站": (31.8000, 117.3010),
    "福州南": (25.9930, 119.3860), "福州南站": (25.9930, 119.3860),
    "厦门北": (24.6370, 118.0110), "厦门北站": (24.6370, 118.0110),
    "济南西": (36.6700, 116.8900), "济南西站": (36.6700, 116.8900),
    "青岛北": (36.1050, 120.3740), "青岛北站": (36.1050, 120.3740),
    "昆明南": (24.8780, 102.8670), "昆明南站": (24.8780, 102.8670),
    "贵阳北": (26.6190, 106.6710), "贵阳北站": (26.6190, 106.6710),
    "南宁东": (22.8470, 108.3970), "南宁东站": (22.8470, 108.3970),
    "天津西": (39.1710, 117.1690), "天津西站": (39.1710, 117.1690),
    "苏州北": (31.4200, 120.6420), "苏州北站": (31.4200, 120.6420),
    "无锡东": (31.6000, 120.4560), "无锡东站": (31.6000, 120.4560),
    "常州北": (31.8490, 119.9520), "常州北站": (31.8490, 119.9520),
    "徐州东": (34.2690, 117.3030), "徐州东站": (34.2690, 117.3030),
    "太原南": (37.7830, 112.5900), "太原南站": (37.7830, 112.5900),
    "石家庄": (38.0200, 114.4840), "石家庄站": (38.0200, 114.4840),
    "沈阳北": (41.8230, 123.4330), "沈阳北站": (41.8230, 123.4330),
    "大连北": (39.0160, 121.5900), "大连北站": (39.0160, 121.5900),
    "长春西": (43.8780, 125.2270), "长春西站": (43.8780, 125.2270),
    "哈尔滨西": (45.7060, 126.5860), "哈尔滨西站": (45.7060, 126.5860),
    "兰州西": (36.0670, 103.7500), "兰州西站": (36.0670, 103.7500),
}


def _key(prefix, value):
    return "travel:v5:%s:%s" % (prefix, value)


def _get(key):
    hit = cache.get_obj(key)
    if hit is not None:
        return hit
    with _mem_lock:
        item = _mem.get(key)
        if item and item[0] > time.time():
            return item[1]
    return None


def _set(key, value, ttl=7 * 24 * 3600):
    cache.set_obj(key, value, ex=ttl)
    with _mem_lock:
        _mem[key] = (time.time() + ttl, value)


def _haversine(lat1, lon1, lat2, lon2):
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def _strip_tags(value):
    text = re.sub(r"<[^>]+>", "", value or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _wikimedia_search(name, city=""):
    """Wikimedia 搜索：取景点简介和描述，作为 AI 网上查到的资料。"""
    key = _key("snippet", "%s|%s" % (name, city))
    hit = _get(key)
    if hit is not None:
        return hit
    item = None
    try:
        resp = requests.get(
            "https://api.wikimedia.org/core/v1/wikipedia/zh/search/page",
            params={"q": ("%s %s" % (name, city)).strip(), "limit": 3},
            headers=UA, timeout=8,
        )
        pages = (resp.json() or {}).get("pages") or []
        chosen = None
        for page in pages:
            title = page.get("title") or ""
            desc = page.get("description") or ""
            if city and (city in title or city in desc):
                chosen = page
                break
        chosen = chosen or (pages[0] if pages else None)
        if chosen:
            item = {
                "title": chosen.get("title") or name,
                "summary": _strip_tags(chosen.get("excerpt"))[:500],
                "description": _strip_tags(chosen.get("description"))[:120],
            }
    except (requests.RequestException, ValueError, KeyError):
        item = None
    _set(key, item, 30 * 24 * 3600)
    return item


def _wikidata_coords(name, city=""):
    """Wikidata 坐标：用于算车站到景点的距离。"""
    key = _key("coord", "%s|%s" % (name, city))
    hit = _get(key)
    if hit is not None:
        return hit
    item = None
    ttl = 30 * 24 * 3600
    try:
        search = requests.get(
            "https://www.wikidata.org/w/api.php",
            params={"action": "wbsearchentities", "search": name, "language": "zh",
                    "uselang": "zh", "format": "json", "limit": 5},
            headers=UA, timeout=8,
        ).json()
        rows = search.get("search") or []
        ids = [r["id"] for r in rows if r.get("id")]
        if not ids:
            _set(key, None, 3600)
            return None
        data = requests.get(
            "https://www.wikidata.org/w/api.php",
            params={"action": "wbgetentities", "ids": "|".join(ids),
                    "props": "claims|descriptions|labels", "languages": "zh|en", "format": "json"},
            headers=UA, timeout=8,
        ).json()
        entities = data.get("entities") or {}
        ranked = []
        for idx, qid in enumerate(ids):
            entity = entities.get(qid) or {}
            desc = " ".join(
                (entity.get("descriptions") or {}).get(lang, {}).get("value", "")
                for lang in ("zh", "en")
            )
            claim = ((entity.get("claims") or {}).get("P625") or [{}])[0]
            value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value") or {}
            if value.get("latitude") is None:
                continue
            label = (entity.get("labels") or {}).get("zh", {}).get("value") or name
            score = 0
            if label == name or label == name + "站" or label + "站" == name:
                score += 8
            elif name in label or label in name:
                score += 3
            if city and city in desc:
                score += 2
            if any(word in desc.lower() for word in ("station", "车站", "railway", "building", "建筑", "旅游", "attraction")):
                score += 1
            ranked.append((score, -idx, {
                "lat": value["latitude"], "lon": value["longitude"],
                "label": label,
                "description": desc[:120],
            }))
        if ranked:
            ranked.sort(reverse=True, key=lambda x: (x[0], x[1]))
            item = ranked[0][2]
    except (requests.RequestException, ValueError, KeyError):
        item = None
        ttl = 600
    _set(key, item, ttl)
    return item


def _photon_coords(name, city="", want_station=False):
    """Photon（OpenStreetMap）地名查询，补齐 Wikidata 缺失的景点/车站坐标。"""
    name = (name or "").strip()
    if not name:
        return None
    key = _key("photon", "%s|%s|%s" % (name, city, int(want_station)))
    hit = _get(key)
    if hit is not None:
        return hit
    item = None
    ttl = 30 * 24 * 3600
    try:
        query = ("%s %s" % (name, city)).strip()
        with _MAP_SEM:
            resp = requests.get(
                "https://photon.komoot.io/api/",
                params={"q": query, "limit": 6},
                headers=UA, timeout=8,
            )
        features = (resp.json() or {}).get("features") or []
        ranked = []
        for idx, feature in enumerate(features):
            props = feature.get("properties") or {}
            coords = (feature.get("geometry") or {}).get("coordinates") or [None, None]
            if coords[0] is None or coords[1] is None:
                continue
            label = props.get("name") or ""
            city_text = " ".join(str(props.get(f) or "") for f in ("city", "district", "county", "state"))
            score = 0
            if label == name or label == name + "风景区":
                score += 10
            elif name in label or label in name:
                score += 6
            if city and city in city_text:
                score += 5
            if want_station:
                if props.get("osm_value") in ("station", "halt") or "站" in label:
                    score += 6
                elif props.get("osm_key") == "railway":
                    score += 3
                else:
                    score -= 6
            elif props.get("osm_value") in ("station", "halt"):
                score -= 4
            ranked.append((score, -idx, {
                "lat": coords[1], "lon": coords[0], "label": label or name,
                "description": (props.get("osm_value") or "") + " " + city_text.strip(),
            }))
        if ranked:
            ranked.sort(reverse=True, key=lambda x: (x[0], x[1]))
            best = ranked[0]
            if best[0] >= 5:
                item = best[2]
    except (requests.RequestException, ValueError, KeyError, IndexError):
        item = None
        ttl = 600
    _set(key, item, ttl)
    return item


def _amap_route(st, sp):
    """高德网页路线接口：返回实时路网距离和耗时，失败时返回 None。"""
    key = _key("amaproute", "%.5f,%.5f|%.5f,%.5f" % (st["lat"], st["lon"], sp["lat"], sp["lon"]))
    hit = _get(key)
    if hit is not None:
        return hit
    item = None
    try:
        params = {
            "fromX": "%.6f" % st["lon"], "fromY": "%.6f" % st["lat"],
            "toX": "%.6f" % sp["lon"], "toY": "%.6f" % sp["lat"],
            "originid": "", "start_poitype": "", "destinationid": "", "end_poitype": "",
            "policy2": "10", "dataTime": "now",
        }
        with _MAP_SEM:
            resp = requests.get(AMAP_ROUTE, params=params, headers=AMAP_HEADERS, timeout=10)
        paths = (((resp.json() or {}).get("data") or {}).get("route") or {}).get("paths") or []
        if paths:
            path = paths[0]
            item = {
                "km": round(int(path["distance"]) / 1000.0, 1),
                "minutes": max(3, round(int(path["duration"]) / 60.0)),
                "source": "高德地图实时路况",
            }
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
        item = None
    _set(key, item, 30 * 24 * 3600)
    return item


def _drive_route(st, sp):
    """OSRM 驾车路线：高德接口不可用时的备选，返回真实路网距离和耗时。"""
    key = _key("route", "%.5f,%.5f|%.5f,%.5f" % (st["lat"], st["lon"], sp["lat"], sp["lon"]))
    hit = _get(key)
    if hit is not None:
        return hit
    item = None
    try:
        url = "https://router.project-osrm.org/route/v1/driving/%.6f,%.6f;%.6f,%.6f" % (
            st["lon"], st["lat"], sp["lon"], sp["lat"])
        with _MAP_SEM:
            resp = requests.get(url, params={"overview": "false"}, headers=UA, timeout=10)
        routes = (resp.json() or {}).get("routes") or []
        if routes:
            item = {
                "km": round(routes[0]["distance"] / 1000.0, 1),
                "minutes": max(3, round(routes[0]["duration"] / 60.0)),
                "source": "OpenStreetMap 实时路网",
            }
    except (requests.RequestException, ValueError, KeyError, IndexError):
        item = None
    _set(key, item, 30 * 24 * 3600)
    return item


def _open_meteo_geo(name):
    key = _key("citygeo", name)
    hit = _get(key)
    if hit is not None:
        return hit
    item = None
    try:
        resp = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": name, "count": 1, "language": "zh", "format": "json"},
            headers=UA, timeout=8,
        )
        rows = (resp.json() or {}).get("results") or []
        if rows:
            item = {"lat": rows[0]["latitude"], "lon": rows[0]["longitude"],
                    "label": rows[0].get("name", name)}
    except (requests.RequestException, ValueError):
        item = None
    _set(key, item, 30 * 24 * 3600)
    return item


def city_coords(city):
    """城市参考坐标：先用当地火车站，Open-Meteo 对中文小地名经常匹配错。"""
    city = (city or "").strip()
    if not city:
        return None
    key = _key("city", city)
    hit = _get(key)
    if hit is not None:
        return hit
    if city in KNOWN_CITY:
        lat, lon = KNOWN_CITY[city]
        item = {"lat": lat, "lon": lon, "label": city, "description": "城市中心参考位置"}
        _set(key, item, 30 * 24 * 3600)
        return item
    item = None
    for suffix in ("站", "东站", "南站", "西站", "北站"):
        candidate = city + suffix
        row = _wikidata_coords(candidate, city)
        if row and ("车站" in (row.get("description") or "") or "站" in (row.get("label") or "")):
            item = {"lat": row["lat"], "lon": row["lon"], "label": city,
                    "description": row.get("description") or ""}
            break
    if not item:
        geo = _open_meteo_geo(city)
        if geo:
            item = {"lat": geo["lat"], "lon": geo["lon"], "label": city,
                    "description": "Open-Meteo 城市参考点", "approx": True}
    _set(key, item, 30 * 24 * 3600)
    return item


def research_spot(name, city=""):
    return _wikimedia_search(name, city)


def spot_coords(name, city=""):
    name = (name or "").strip()
    if name in KNOWN_SPOT:
        lat, lon = KNOWN_SPOT[name]
        return {"lat": lat, "lon": lon, "label": name, "description": "常用景点坐标", "approx": False}
    return (_wikidata_coords(name, city)
            or _photon_coords(name, city)
            or _open_meteo_geo("%s %s" % (name, city)))


def station_coords(name, city=""):
    """车站坐标：很多车次数据里站名不带“站”，Wikidata 优先查全称。"""
    name = (name or "").strip()
    if not name:
        return None
    for candidate in (name, name + "站", name.rstrip("站")):
        if candidate in KNOWN_STATION:
            lat, lon = KNOWN_STATION[candidate]
            return {"lat": lat, "lon": lon, "label": candidate,
                    "description": "常用车站坐标", "approx": False}
    candidates = []
    if not name.endswith("站"):
        candidates.append(name + "站")
    candidates.append(name)
    if city and city not in candidates:
        candidates.append(city + "站")
    for candidate in candidates:
        item = _wikidata_coords(candidate, city)
        label = (item or {}).get("label") or ""
        if item and label in (candidate, candidate.rstrip("站"), candidate + "站") and (
                "站" in label or "车站" in (item.get("description") or "")):
            return item
    # Wikidata 没有时，用 OpenStreetMap 地名库补车站坐标
    for candidate in candidates:
        item = _photon_coords(candidate, city, want_station=True)
        if item:
            item["approx"] = False
            return item
    # 实在查不到车站，用城市中心估算，并在页面上标注“按市区估算”
    geo = city_coords(city or name)
    if geo:
        return {"lat": geo["lat"], "lon": geo["lon"], "label": geo.get("label") or name,
                "description": "城市中心参考位置", "approx": True}
    return None


def weather(city, dates):
    """返回 {date: {text, tmax, tmin, rain, available}}。"""
    if not dates:
        return {}
    geo = city_coords(city)
    if not geo:
        return {d: {"available": False, "text": "天气暂不可查"} for d in dates}
    start, end = min(dates), max(dates)
    key = _key("weather", "%s|%s|%s" % (city, start, end))
    hit = _get(key)
    if hit is not None:
        return hit
    out = {d: {"available": False, "text": "天气预报仅支持未来 16 天"} for d in dates}
    try:
        resp = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": geo["lat"], "longitude": geo["lon"],
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "start_date": start, "end_date": end, "timezone": "Asia/Shanghai",
            },
            headers=UA, timeout=10,
        )
        daily = (resp.json() or {}).get("daily") or {}
        for i, day in enumerate(daily.get("time") or []):
            out[day] = {
                "available": True,
                "text": WEATHER_TEXT.get((daily.get("weather_code") or [None])[i], "天气"),
                "tmax": (daily.get("temperature_2m_max") or [None])[i],
                "tmin": (daily.get("temperature_2m_min") or [None])[i],
                "rain": (daily.get("precipitation_probability_max") or [None])[i],
            }
    except (requests.RequestException, ValueError, KeyError, IndexError):
        pass
    _set(key, out, 3600)
    return out


def access(station_name, city, spot_name, spot_lat=None, spot_lon=None):
    """车站到景点的距离和交通方式；没有共享单车的城市不返回骑行。"""
    if not station_name or not spot_name:
        return None
    st = station_coords(station_name, city)
    if spot_lat is None or spot_lon is None:
        sp = spot_coords(spot_name, city)
    else:
        sp = {"lat": spot_lat, "lon": spot_lon}
    approx_spot = bool(st and st.get("approx"))
    city_geo = city_coords(city) if city else None
    # 同名地点很多，坐标离城市中心太远就按市区估算，避免出现跨省距离
    if st and city_geo and _haversine(st["lat"], st["lon"], city_geo["lat"], city_geo["lon"]) > 600:
        st = {"lat": city_geo["lat"], "lon": city_geo["lon"], "approx": True}
    if sp and city_geo and _haversine(sp["lat"], sp["lon"], city_geo["lat"], city_geo["lon"]) > 150:
        sp = None
    if not sp and city:
        if city_geo:
            sp = {"lat": city_geo["lat"], "lon": city_geo["lon"]}
            approx_spot = True
    if not st or not sp:
        return None
    route = _amap_route(st, sp) or _drive_route(st, sp)
    if route:
        km = route["km"]
        drive_min = route["minutes"]
        source = route.get("source") or "地图实时路网"
    else:
        km = round(max(0.1, _haversine(st["lat"], st["lon"], sp["lat"], sp["lon"]) * 1.25), 1)
        drive_min = max(4, round(km / 32 * 60 + 5))
        source = "直线距离估算"
    modes = [
        {"name": "驾车", "minutes": drive_min, "detail": "约 %.1f 公里" % km},
        {"name": "打车", "minutes": drive_min, "detail": "约 ¥%d" % max(8, round(8 + km * 2.2))},
    ]
    if km > 0.6:
        modes.append({"name": "公共交通", "minutes": max(8, round(km / 18 * 60 + 12)),
                      "detail": "按 %.1f 公里估算，含步行/候车" % km})
    if km <= 2:
        modes.append({"name": "步行", "minutes": max(3, round(km / 4.5 * 60)), "detail": "约 %.1f 公里" % km})
    bike = city in BIKE_CITIES
    if bike and km <= 8:
        modes.append({"name": "共享单车", "minutes": max(4, round(km / 12 * 60)), "detail": "约 %.1f 公里" % km})
    station_remote = bool(city_geo and _haversine(
        st["lat"], st["lon"], city_geo["lat"], city_geo["lon"]) > 60)
    return {"station": station_name, "distance_km": km, "modes": modes, "bike": bike,
            "source": source, "station_remote": station_remote,
            "approx": bool(st.get("approx") or approx_spot or not route)}

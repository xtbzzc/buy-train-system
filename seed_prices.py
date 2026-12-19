# -*- coding: utf-8 -*-
"""按需预热执行票价：只抓一批“热门 + 答辩常用”的 OD

12306 对 queryG 有频率限制，全量抓会被限流到几乎不动。
实际使用中搜索是按 OD 来的，所以这里先按“车次数最多”的线路 +
几条答辩演示线路预热，其余线路由 price_book 在用户搜索时按需补抓。
"""
from __future__ import annotations

import json
import time

import pymysql

import crawl_exec_price as cep
from config import DB_CONFIG

DEMO = [("WHN", "KAN"), ("KAN", "WHN"), ("WHN", "HVU"), ("HVU", "WHN"),
        ("BJP", "SHH"), ("SHH", "BJP"), ("IZQ", "WHN"), ("WHN", "IZQ")]


def top_ods(n):
    conn = pymysql.connect(cursorclass=pymysql.cursors.DictCursor, **DB_CONFIG)
    cur = conn.cursor()
    code_by_id = cep.station_codes(cur)
    cur.execute("SELECT COUNT(*) n, from_station_id f, to_station_id t FROM trains"
                " GROUP BY from_station_id, to_station_id ORDER BY n DESC LIMIT %s", (n,))
    rows = cur.fetchall()
    conn.close()
    pairs = []
    for r in rows:
        f = code_by_id.get(r["f"], "")
        t = code_by_id.get(r["t"], "")
        if f and t:
            pairs.append((f, t))
    return pairs


def main():
    pairs = list(dict.fromkeys(DEMO + top_ods(40)))
    cached = cep.load_cache()
    todo = [p for p in pairs if not cached.get(p)]
    print("预热 OD %d 个，已缓存 %d，待抓 %d" % (len(pairs), len(pairs) - len(todo), len(todo)), flush=True)

    fh = open(cep.CACHE, "a", encoding="utf-8")
    ok = 0
    for i, (f, t) in enumerate(todo, 1):
        sess = cep.Session()                    # 每次用新会话，避免被限流标记
        rows = sess.query(f, t, timeout=20, tries=4)
        if rows is None:
            print("  %s->%s 失败" % (f, t), flush=True)
            continue
        data = cep.parse_rows(rows, f, t)
        fh.write(json.dumps({"f": f, "t": t, "date": cep.DATE, "data": data},
                            ensure_ascii=False) + "\n")
        fh.flush()
        ok += 1
        print("  %d/%d %s->%s 车次 %d" % (i, len(todo), f, t, len(data)), flush=True)
        time.sleep(1.2)
    fh.close()
    print("预热完成，成功 %d" % ok, flush=True)


if __name__ == "__main__":
    main()

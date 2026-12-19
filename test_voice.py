# -*- coding: utf-8 -*-
"""语音查票回归：真实 WAV 上传、意图解析、错误输入与结果页。

用法：venv\\Scripts\\python.exe test_voice.py
依赖：whisper-server 计划任务 TrainTicketASR 正在运行。
"""
import os
import sys

import requests

BASE = "http://127.0.0.1:5000"
SAMPLES = os.path.join("tests", "voice_samples")
CASES = {
    "s1.wav": {"from": "黄冈", "to": "武汉", "date_offset": 1},
    "s2.wav": {"from": "武汉", "to": "黄冈东", "date_offset": 2},
    "s3.wav": {"from": "麻城北", "to": "汉口", "date_offset": 1},
}
OUT = []


def rec(name, ok, detail=""):
    OUT.append((name, ok, detail))
    print(("[PASS] " if ok else "[FAIL] ") + name + (" :: " + detail if detail else ""))


def main():
    s = requests.Session()
    r = s.get(BASE + "/api/asr/status", timeout=20)
    st = r.json()
    rec("识别服务状态", r.status_code == 200 and st.get("enabled"), str(st))

    from datetime import date, timedelta
    today = date.today()
    for name, expect in CASES.items():
        path = os.path.join(SAMPLES, name)
        with open(path, "rb") as f:
            r = s.post(BASE + "/api/asr", files={"audio": (name, f, "audio/wav")}, timeout=60)
        data = r.json() if r.headers.get("Content-Type", "").startswith("application/json") else {}
        ok = (r.status_code == 200 and data.get("ok")
              and data.get("from", {}).get("name") == expect["from"]
              and data.get("to", {}).get("name") == expect["to"]
              and data.get("date") == (today + timedelta(days=expect["date_offset"])).isoformat())
        rec("语音 " + name, ok, "%s | %s" % (data.get("text"), data.get("message")))
        if data.get("url"):
            page = s.get(BASE + data["url"], timeout=30)
            rec("结果页 " + name, page.status_code == 200, "status=%s" % page.status_code)

    r = s.post(BASE + "/api/asr", data=b"not a wav", timeout=20)
    rec("拒绝非 WAV", r.status_code == 400, "status=%s" % r.status_code)
    r = s.post(BASE + "/api/asr", timeout=20)
    rec("拒绝空请求", r.status_code == 400, "status=%s" % r.status_code)

    print("\n共 %d 项，通过 %d，失败 %d" % (len(OUT), len([x for x in OUT if x[1]]), len([x for x in OUT if not x[1]])))
    sys.exit(0 if all(x[1] for x in OUT) else 1)


if __name__ == "__main__":
    main()

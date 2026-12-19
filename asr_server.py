# -*- coding: utf-8 -*-
"""常驻 whisper-server：计划任务用 pythonw 启动，崩溃后自动拉起。"""
import os
import subprocess
import time

HOME = os.getenv("ASR_HOME", r"C:\TrainTicketASR")
EXE = os.path.join(HOME, "whisper-server.exe")
MODEL = os.path.join(HOME, "ggml-small.bin")
LOG = os.path.join(HOME, "server.log")
ERR = os.path.join(HOME, "server.err.log")
PROMPT = (
    "普通话查询火车票。站名包括：黄冈、黄冈东、黄冈西、武汉、汉口、武昌、"
    "鄂州、黄石、麻城北、浠水、蕲春、武穴。"
)


def run_once():
    cmd = [
        EXE, "-m", MODEL, "-l", "zh", "-t", "6", "-bs", "1", "-bo", "1", "-nf",
        "--prompt", PROMPT, "--host", "127.0.0.1", "--port", "8081",
    ]
    flags = 0x08000000 if os.name == "nt" else 0
    with open(LOG, "ab") as out, open(ERR, "ab") as err:
        proc = subprocess.Popen(cmd, cwd=HOME, stdout=out, stderr=err, creationflags=flags)
        return proc.wait()


def main():
    if not os.path.isfile(EXE) or not os.path.isfile(MODEL):
        raise SystemExit("ASR runtime not found under " + HOME)
    while True:
        code = run_once()
        if code == 0:
            break


if __name__ == "__main__":
    time.sleep(1)
    main()

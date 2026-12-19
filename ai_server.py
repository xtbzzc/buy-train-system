# -*- coding: utf-8 -*-
"""常驻 llama-server：计划任务用 pythonw 启动，崩溃后自动拉起。"""
import os
import subprocess
import time

HOME = os.getenv("AI_HOME", r"C:\TrainTicketAI")
EXE = os.path.join(HOME, "llama-server.exe")
MODEL = os.getenv(
    "AI_MODEL_PATH",
    os.path.join(HOME, "models", "qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf"),
)
LOG = os.path.join(HOME, "server.log")
ERR = os.path.join(HOME, "server.err.log")


def run_once():
    cmd = [
        EXE, "-m", MODEL, "-c", "3072", "-ngl", "24", "-t", "6", "-np", "1",
        "-fit", "off", "-fa", "off", "--no-op-offload", "--temp", "0.6",
        "--host", "127.0.0.1", "--port", "8082",
    ]
    flags = 0x08000000 if os.name == "nt" else 0
    with open(LOG, "ab") as out, open(ERR, "ab") as err:
        proc = subprocess.Popen(cmd, cwd=HOME, stdout=out, stderr=err, creationflags=flags)
        return proc.wait()


def main():
    if not os.path.isfile(EXE) or not os.path.isfile(MODEL):
        raise SystemExit("AI runtime not found under " + HOME)
    while True:
        code = run_once()
        if code == 0:
            break


if __name__ == "__main__":
    time.sleep(1)
    main()

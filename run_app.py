# -*- coding: utf-8 -*-
"""无调试重载模式启动（生产式单实例），端口仍为 5000"""
import os

from app import app

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=False, threaded=True)

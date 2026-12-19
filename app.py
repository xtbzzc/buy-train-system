# -*- coding: utf-8 -*-
"""应用入口：python app.py  ->  http://127.0.0.1:5000"""
import os
from datetime import date

from flask import Flask, jsonify, render_template, session

import config
import db
import i18n
from routes.admin import bp as admin_bp
from routes.ai import bp as ai_bp
from routes.auth import bp as auth_bp
from routes.main import bp as main_bp
from routes.orders import bp as orders_bp
from routes.passengers import bp as passengers_bp
from routes.transfer import bp as transfer_bp
from routes.voice import bp as voice_bp
from routes.waitlist import bp as waitlist_bp
from utils import (
    crosses_midnight,
    date_cn,
    fmt_duration,
    hhmm,
    mask_id_card,
    mask_phone,
    money,
)


def create_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = config.SECRET_KEY
    app.config["JSON_AS_ASCII"] = False
    app.json.ensure_ascii = False
    app.teardown_appcontext(db.close_db)

    # 模板过滤器
    app.jinja_env.filters["money"] = money
    app.jinja_env.filters["hhmm"] = hhmm
    app.jinja_env.filters["duration"] = fmt_duration
    app.jinja_env.filters["date_cn"] = date_cn
    app.jinja_env.filters["mask_id"] = mask_id_card
    app.jinja_env.filters["mask_phone"] = mask_phone
    app.jinja_env.filters["next_day"] = crosses_midnight

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(orders_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(transfer_bp)
    app.register_blueprint(waitlist_bp)
    app.register_blueprint(passengers_bp)
    app.register_blueprint(voice_bp)
    app.register_blueprint(ai_bp)

    @app.context_processor
    def inject_globals():
        user = None
        uid = session.get("user_id")
        if uid:
            user = db.query(
                "SELECT id, username, real_name, id_card, phone, role, balance FROM users"
                " WHERE id=%s AND status=1",
                (uid,),
                one=True,
            )
        return {
            "current_user": user,
            "SEAT_TYPES": config.SEAT_TYPES,
            "today": date.today(),
            "app_name": "铁路畅行",
            "variant": session.get("variant", "normal"),
        }

    @app.after_request
    def _localize(resp):
        """外籍版：把渲染后的中文文案替换成英文（跳过 JS/CSS 与二进制响应）。"""
        if session.get("variant") != "foreign":
            return resp
        if resp.mimetype != "text/html" or resp.direct_passthrough or resp.status_code >= 500:
            return resp
        try:
            html = resp.get_data(as_text=True)
            resp.set_data(i18n.translate_html(html))
        except Exception:
            pass
        return resp

    @app.route("/healthz")
    def healthz():
        return jsonify(status="ok", service="train-ticket")

    @app.errorhandler(404)
    def not_found(_e):
        return render_template("error.html", code=404, message="页面不存在，可能链接已经失效"), 404

    @app.errorhandler(500)
    def server_error(_e):
        return render_template("error.html", code=500, message="服务器开小差了，请稍后重试"), 500

    return app


app = create_app()

if __name__ == "__main__":
    # 0.0.0.0 让同一局域网内的手机可以直接访问
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=True)

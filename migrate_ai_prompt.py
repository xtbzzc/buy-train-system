# -*- coding: utf-8 -*-
"""ai_plans 增加 prompt 字段，保存用户原话。"""
import db


def main():
    row = db.query(
        "SELECT COUNT(*) AS n FROM information_schema.columns"
        " WHERE table_schema=DATABASE() AND table_name='ai_plans' AND column_name='prompt'",
        one=True,
    )
    if not row["n"]:
        db.execute("ALTER TABLE ai_plans ADD COLUMN prompt TEXT NULL AFTER provider")
    print("ai_plans.prompt ready")


if __name__ == "__main__":
    main()

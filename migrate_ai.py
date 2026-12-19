# -*- coding: utf-8 -*-
"""v3 迁移：AI 行程表。可重复执行。"""
import db


def main():
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_plans (
                  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                  user_id INT UNSIGNED NULL,
                  share_token VARCHAR(32) NOT NULL,
                  city VARCHAR(32) NOT NULL,
                  days TINYINT UNSIGNED NOT NULL,
                  title VARCHAR(120) NOT NULL DEFAULT '',
                  provider VARCHAR(20) NOT NULL DEFAULT '',
                  request_json LONGTEXT NULL,
                  plan_json LONGTEXT NOT NULL,
                  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  PRIMARY KEY (id),
                  UNIQUE KEY uk_share_token (share_token),
                  KEY idx_user_created (user_id, created_at),
                  KEY idx_city (city)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='AI 行程规划'
                """
            )
        conn.commit()
        print("[ok] ai_plans 表就绪")
    finally:
        conn.close()


if __name__ == "__main__":
    main()

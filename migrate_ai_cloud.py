# -*- coding: utf-8 -*-
"""新增 ai_settings 表：后台可视化配置外部 AI。"""
import db

DDL = """
CREATE TABLE IF NOT EXISTS ai_settings (
  id         TINYINT UNSIGNED NOT NULL,
  provider   VARCHAR(16) NOT NULL DEFAULT 'cloud',
  api_base   VARCHAR(255) NOT NULL DEFAULT '',
  api_key    VARCHAR(255) NOT NULL DEFAULT '',
  api_model  VARCHAR(80) NOT NULL DEFAULT 'deepseek-chat',
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='AI 服务配置'
"""


def main():
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(DDL)
            cur.execute(
                "INSERT INTO ai_settings (id, provider, api_base, api_key, api_model)"
                " VALUES (1, 'cloud', '', '', 'deepseek-chat')"
                " ON DUPLICATE KEY UPDATE id=id"
            )
        conn.commit()
    finally:
        conn.close()
    row = db.query("SELECT * FROM ai_settings WHERE id=1", one=True)
    print("ai_settings ready:", {k: ("***" if k == "api_key" and v else v) for k, v in row.items()})


if __name__ == "__main__":
    main()

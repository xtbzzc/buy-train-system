# -*- coding: utf-8 -*-
"""v2 增量迁移：常用乘车人、多乘客批次、改签、退票手续费、操作审计。

可重复执行：已存在的表/字段会跳过。
用法：venv\\Scripts\\python.exe migrate_v2.py
"""
import pymysql

import config

DB = dict(config.DB_CONFIG)
DB["database"] = config.DB_CONFIG["database"]

DDL = [
    ("table", "passengers", """
        CREATE TABLE passengers (
          id         INT UNSIGNED NOT NULL AUTO_INCREMENT,
          user_id    INT UNSIGNED NOT NULL,
          name       VARCHAR(32)  NOT NULL,
          id_card    VARCHAR(18)  NOT NULL,
          phone      VARCHAR(20)  NOT NULL DEFAULT '',
          created_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
          PRIMARY KEY (id),
          UNIQUE KEY uk_user_idcard (user_id, id_card),
          KEY idx_user (user_id),
          CONSTRAINT fk_passenger_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='常用乘车人'
    """),
    ("table", "audit_log", """
        CREATE TABLE audit_log (
          id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
          user_id    INT UNSIGNED NULL,
          username   VARCHAR(64) NOT NULL DEFAULT '',
          role       VARCHAR(16) NOT NULL DEFAULT '',
          action     VARCHAR(40) NOT NULL,
          target     VARCHAR(64) NOT NULL DEFAULT '',
          detail     VARCHAR(500) NOT NULL DEFAULT '',
          ip         VARCHAR(64) NOT NULL DEFAULT '',
          created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
          PRIMARY KEY (id),
          KEY idx_created (created_at),
          KEY idx_action (action)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='操作审计日志'
    """),
    ("table", "order_changes", """
        CREATE TABLE order_changes (
          id            INT UNSIGNED NOT NULL AUTO_INCREMENT,
          order_id      INT UNSIGNED NOT NULL,
          old_trip_id   INT UNSIGNED NOT NULL,
          old_seat_type VARCHAR(20)  NOT NULL,
          old_seat_no   VARCHAR(32)  NOT NULL DEFAULT '',
          old_price     DECIMAL(8,2) NOT NULL,
          new_trip_id   INT UNSIGNED NOT NULL,
          new_seat_type VARCHAR(20)  NOT NULL,
          new_seat_no   VARCHAR(32)  NOT NULL DEFAULT '',
          new_price     DECIMAL(8,2) NOT NULL,
          price_diff    DECIMAL(8,2) NOT NULL,
          created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
          PRIMARY KEY (id),
          KEY idx_order (order_id),
          CONSTRAINT fk_change_order FOREIGN KEY (order_id) REFERENCES orders (id) ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='改签记录'
    """),
]

COLUMNS = [
    ("orders", "booking_no", "ALTER TABLE orders ADD COLUMN booking_no VARCHAR(32) NULL COMMENT '多乘客批次号' AFTER group_no"),
    ("orders", "refund_fee", "ALTER TABLE orders ADD COLUMN refund_fee DECIMAL(8,2) NOT NULL DEFAULT 0.00 COMMENT '退票手续费' AFTER price"),
    ("orders", "change_count", "ALTER TABLE orders ADD COLUMN change_count TINYINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '已改签次数'"),
    ("orders", "changed_at", "ALTER TABLE orders ADD COLUMN changed_at DATETIME NULL COMMENT '最近改签时间'"),
]

INDEXES = [
    ("orders", "idx_booking_no", "ALTER TABLE orders ADD KEY idx_booking_no (booking_no)"),
]


def has_table(cur, name):
    cur.execute(
        "SELECT COUNT(*) AS n FROM information_schema.tables"
        " WHERE table_schema=%s AND table_name=%s",
        (DB["database"], name),
    )
    return cur.fetchone()["n"] > 0


def has_column(cur, table, column):
    cur.execute(
        "SELECT COUNT(*) AS n FROM information_schema.columns"
        " WHERE table_schema=%s AND table_name=%s AND column_name=%s",
        (DB["database"], table, column),
    )
    return cur.fetchone()["n"] > 0


def has_index(cur, table, index):
    cur.execute(
        "SELECT COUNT(*) AS n FROM information_schema.statistics"
        " WHERE table_schema=%s AND table_name=%s AND index_name=%s",
        (DB["database"], table, index),
    )
    return cur.fetchone()["n"] > 0


def main():
    conn = pymysql.connect(cursorclass=pymysql.cursors.DictCursor, autocommit=True, **DB)
    done = []
    with conn.cursor() as cur:
        for _kind, name, sql in DDL:
            if not has_table(cur, name):
                cur.execute(sql)
                done.append("创建表 " + name)
        for table, column, sql in COLUMNS:
            if not has_column(cur, table, column):
                cur.execute(sql)
                done.append("新增字段 %s.%s" % (table, column))
        for table, index, sql in INDEXES:
            if not has_index(cur, table, index):
                cur.execute(sql)
                done.append("新增索引 %s.%s" % (table, index))
    conn.close()
    if done:
        for item in done:
            print("[ok]", item)
    else:
        print("[ok] 结构已是最新，无需变更")


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""把现有全部车次的开行日期补齐到 2027-01-01 ~ 2027-01-31。

只补开行记录和对应席别库存，不删除 12 月数据，可重复执行。
"""
from datetime import date, timedelta

import db

START = date(2027, 1, 1)
END = date(2027, 1, 31)


def main():
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            total_trips = 0
            total_seats = 0
            d = START
            while d <= END:
                cur.execute(
                    "INSERT IGNORE INTO trips (train_id, travel_date) "
                    "SELECT id, %s FROM trains WHERE status=1",
                    (d,),
                )
                trips = cur.rowcount
                cur.execute(
                    "INSERT IGNORE INTO trip_seats "
                    "(trip_id, seat_type, price, total, remaining) "
                    "SELECT tr.id, ts.seat_type, ts.price, ts.total, ts.total "
                    "FROM trips tr JOIN train_seats ts ON ts.train_id = tr.train_id "
                    "WHERE tr.travel_date = %s",
                    (d,),
                )
                seats = cur.rowcount
                conn.commit()
                total_trips += trips
                total_seats += seats
                print("%s 新增开行 %d，席别库存 %d" % (d, trips, seats), flush=True)
                d += timedelta(days=1)
            print("完成：开行 %d，库存 %d" % (total_trips, total_seats), flush=True)
    finally:
        conn.close()


if __name__ == "__main__":
    main()

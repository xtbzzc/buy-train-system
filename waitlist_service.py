# -*- coding: utf-8 -*-
"""候补购票服务：入队、队列位置、按 FIFO 兑现。

兑现发生在座位回到库存的那一刻（退票 / 取消 / 超时未支付），
所以 release_seat 里加一之后就立刻调用 fulfill_from_stock。
"""
from datetime import datetime
from decimal import Decimal

import db
from utils import (
    allocate_seat,
    day_label,
    departure_dt,
    make_order_no,
    segment_price,
    segment_ratio,
)


class WaitlistError(Exception):
    """候补相关的业务错误，调用方捕获后 flash 给用户。"""


def _stops(conn, train_id):
    with conn.cursor() as cur:
        cur.execute(
            """SELECT station_id, stop_order, depart_time, arrive_time, run_minutes
               FROM train_stops WHERE train_id=%s ORDER BY stop_order""",
            (train_id,),
        )
        return cur.fetchall()


def _segment(conn, trip, fs_id=None, ts_id=None):
    """按上/下车站算区间信息，缺省或非法时退化为全程。"""
    seg = {
        "from_station_id": trip["from_station_id"],
        "to_station_id": trip["to_station_id"],
        "depart_time": trip["depart_time"],
        "arrive_time": trip["arrive_time"],
        "minutes": trip["duration_min"],
        "is_full": True,
        "day": "",
    }
    if not (fs_id and ts_id):
        return seg
    stops = _stops(conn, trip["train_id"])
    board = next((s for s in stops if s["station_id"] == fs_id), None)
    alight = next((s for s in reversed(stops) if s["station_id"] == ts_id), None)
    if not board or not alight or alight["stop_order"] <= board["stop_order"]:
        return seg
    minutes = (alight["run_minutes"] or 0) - (board["run_minutes"] or 0)
    return {
        "from_station_id": board["station_id"],
        "to_station_id": alight["station_id"],
        "depart_time": board["depart_time"],
        "arrive_time": alight["arrive_time"],
        "minutes": minutes if minutes > 0 else trip["duration_min"],
        "is_full": False,
        "day": day_label(board["run_minutes"], alight["run_minutes"]),
    }


def _trip(conn, trip_id):
    with conn.cursor() as cur:
        cur.execute(
            """SELECT t.id AS trip_id, t.travel_date, t.status AS trip_status, t.train_id,
                      tr.train_no, tr.depart_time, tr.arrive_time, tr.duration_min,
                      tr.status AS train_status,
                      tr.from_station_id, tr.to_station_id
               FROM trips t JOIN trains tr ON tr.id = t.train_id
               WHERE t.id = %s""",
            (trip_id,),
        )
        return cur.fetchone()


def submit(conn, user_id, trip_id, seat_type, name, id_card, phone,
           fs_id=None, ts_id=None):
    """入队。返回候补 id；售罄才允许排候补，重复排同一车次同席别会被拦下。"""
    trip = _trip(conn, trip_id)
    if not trip:
        raise WaitlistError("该车次不存在或已下线")
    if trip["trip_status"] != 1 or trip["train_status"] != 1:
        raise WaitlistError("该车次已停运，暂不能候补")
    seg = _segment(conn, trip, fs_id, ts_id)
    if departure_dt(trip["travel_date"], seg["depart_time"]) <= datetime.now():
        raise WaitlistError("该车次已发车，无法候补")
    with conn.cursor() as cur:
        cur.execute(
            "SELECT remaining FROM trip_seats WHERE trip_id=%s AND seat_type=%s",
            (trip_id, seat_type),
        )
        stock = cur.fetchone()
        if not stock:
            raise WaitlistError("该车次不提供所选席别")
        if stock["remaining"] > 0:
            raise WaitlistError("该席别还有余票，请直接购买")
        cur.execute(
            """SELECT id FROM waitlist
               WHERE user_id=%s AND trip_id=%s AND seat_type=%s AND status='waiting'
                 AND COALESCE(from_station_id,0)=COALESCE(%s,0)
                 AND COALESCE(to_station_id,0)=COALESCE(%s,0)""",
            (user_id, trip_id, seat_type, seg["from_station_id"] if not seg["is_full"] else None,
             seg["to_station_id"] if not seg["is_full"] else None),
        )
        if cur.fetchone():
            raise WaitlistError("你已经在这趟车的这个席别排队了")
        cur.execute(
            """INSERT INTO waitlist
               (user_id, trip_id, seat_type, passenger_name, passenger_id_card,
                passenger_phone, from_station_id, to_station_id, from_time, to_time,
                seg_minutes, status, created_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'waiting',NOW())""",
            (
                user_id, trip_id, seat_type, name, id_card, phone,
                None if seg["is_full"] else seg["from_station_id"],
                None if seg["is_full"] else seg["to_station_id"],
                None if seg["is_full"] else seg["depart_time"],
                None if seg["is_full"] else seg["arrive_time"],
                None if seg["is_full"] else seg["minutes"],
            ),
        )
        return cur.lastrowid


def position_of(conn, waitlist_id):
    """前面还有多少人（同车次同席别、入队更早、仍在排队）。"""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT trip_id, seat_type, created_at, id FROM waitlist WHERE id=%s",
            (waitlist_id,),
        )
        row = cur.fetchone()
        if not row:
            return None
        cur.execute(
            """SELECT COUNT(*) AS n FROM waitlist
               WHERE trip_id=%s AND seat_type=%s AND status='waiting'
                 AND (created_at < %s OR (created_at = %s AND id < %s))""",
            (row["trip_id"], row["seat_type"], row["created_at"], row["created_at"], row["id"]),
        )
        return cur.fetchone()["n"]


def cancel(conn, waitlist_id, user_id):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, status FROM waitlist WHERE id=%s AND user_id=%s FOR UPDATE",
            (waitlist_id, user_id),
        )
        row = cur.fetchone()
        if not row:
            raise WaitlistError("候补记录不存在")
        if row["status"] != "waiting":
            raise WaitlistError("该候补已兑现或已取消，无法取消")
        cur.execute(
            "UPDATE waitlist SET status='cancelled', updated_at=NOW() WHERE id=%s", (waitlist_id,)
        )


def fulfill_from_stock(conn, trip_id, seat_type):
    """座位回到库存后，按入队顺序把票发给排队的人。返回本次兑现数量。

    在调用方的事务里执行：调用前 release_seat 刚刚把 remaining +1。
    """
    done = 0
    while True:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, price, total, remaining FROM trip_seats"
                " WHERE trip_id=%s AND seat_type=%s FOR UPDATE",
                (trip_id, seat_type),
            )
            stock = cur.fetchone()
            if not stock or stock["remaining"] <= 0:
                break
            cur.execute(
                """SELECT * FROM waitlist
                   WHERE trip_id=%s AND seat_type=%s AND status='waiting'
                   ORDER BY created_at, id LIMIT 1 FOR UPDATE""",
                (trip_id, seat_type),
            )
            head = cur.fetchone()
            if not head:
                break
            cur.execute(
                "SELECT travel_date, train_id, duration_min FROM trips t"
                " JOIN trains tr ON tr.id=t.train_id WHERE t.id=%s",
                (trip_id,),
            )
            trip = cur.fetchone()
            ratio = segment_ratio(head["seg_minutes"], trip["duration_min"])
            price = segment_price(stock["price"], ratio)
            seat_no = allocate_seat(seat_type, stock["total"] - stock["remaining"])
            cur.execute(
                "UPDATE trip_seats SET remaining = remaining - 1 WHERE id=%s", (stock["id"],)
            )
            cur.execute(
                """INSERT INTO orders (order_no, user_id, trip_id, seat_type, passenger_name,
                       passenger_id_card, passenger_phone, seat_no, price, from_station_id,
                       to_station_id, from_time, to_time, seg_minutes, status)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending')""",
                (
                    make_order_no(), head["user_id"], trip_id, seat_type,
                    head["passenger_name"], head["passenger_id_card"], head["passenger_phone"],
                    seat_no, price, head["from_station_id"], head["to_station_id"],
                    head["from_time"], head["to_time"], head["seg_minutes"],
                ),
            )
            order_id = cur.lastrowid
            cur.execute(
                "UPDATE waitlist SET status='success', order_id=%s, updated_at=NOW() WHERE id=%s",
                (order_id, head["id"]),
            )
        done += 1
    return done


def my_waitlist(user_id, status=None):
    """个人中心的候补列表，带车次信息与排队位置。"""
    conn = db.get_db()
    sql = """
        SELECT w.*, tr.train_no, tr.train_type, t.travel_date,
               fs.name AS from_name, ts.name AS to_name,
               o.status AS order_status
        FROM waitlist w
        JOIN trips t ON t.id = w.trip_id
        JOIN trains tr ON tr.id = t.train_id
        LEFT JOIN stations fs ON fs.id = COALESCE(w.from_station_id, tr.from_station_id)
        LEFT JOIN stations ts ON ts.id = COALESCE(w.to_station_id, tr.to_station_id)
        LEFT JOIN orders o ON o.id = w.order_id
        WHERE w.user_id = %s
    """
    args = [user_id]
    if status:
        sql += " AND w.status = %s"
        args.append(status)
    sql += " ORDER BY w.created_at DESC"
    rows = db.query(sql, tuple(args))
    for r in rows:
        r["position"] = position_of(conn, r["id"]) if r["status"] == "waiting" else None
    return rows

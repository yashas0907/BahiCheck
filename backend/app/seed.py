"""Clearly-labelled SAMPLE data so judges can explore immediately.

Every seeded customer and transaction has is_sample = 1 and source = 'sample'
and is shown with a "Sample" badge in the UI. Entries created by the
shopkeeper (voice / text / manual) are never marked as sample.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from . import ledger
from .db import write_tx
from .timeutil import IST, now_utc

# (days_ago, hh:mm IST, customer, type, method, rupees, description)
SAMPLE = [
    (5, "10:20", "Ramesh", "credit", "credit", 850, "Monthly groceries"),
    (4, "18:05", "Lakshmi", "credit", "credit", 1200, "Rice, dal, oil"),
    (3, "09:40", "Ramesh", "repayment", "cash", 300, None),
    (3, "19:15", "Suresh", "credit", "credit", 450, "Milk, bread"),
    (2, "11:30", "Anil", "sale", "upi", 220, "Biscuits, tea"),
    (1, "08:50", "Lakshmi", "repayment", "upi", 500, None),
    (1, "17:45", None, "sale", "cash", 640, "Walk-in sale"),
    (0, "-150", "Suresh", "repayment", "upi", 200, None),
    (0, "-95", None, "sale", "cash", 180, "Walk-in sale"),
    (0, "-40", "Anil", "credit", "credit", 150, "Sugar, tea"),
]


def _when(days_ago: int, spec: str) -> datetime:
    now = now_utc()
    if spec.startswith("-"):  # minutes before now, but never before today's IST midnight
        t = now - timedelta(minutes=int(spec[1:]))
        midnight = now.astimezone(IST).replace(hour=0, minute=1, second=0, microsecond=0)
        return max(t, midnight)
    hh, mm = map(int, spec.split(":"))
    day = (now.astimezone(IST) - timedelta(days=days_ago)).date()
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def clear_all(conn: sqlite3.Connection) -> None:
    with write_tx(conn):
        conn.execute("DELETE FROM transactions WHERE reverses_id IS NOT NULL")
        conn.execute("DELETE FROM transactions")
        conn.execute("DELETE FROM customers")
        conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('transactions', 'customers')")


def seed_sample(conn: sqlite3.Connection) -> int:
    count = 0
    for days_ago, spec, name, typ, method, rupees, desc in SAMPLE:
        ledger.create_transaction(conn, ledger.TxnInput(
            type=typ, method=method, amount_paise=rupees * 100, customer_name=name,
            description=desc, source="sample", occurred_at=_when(days_ago, spec),
            allow_new_customer=True, is_sample=True,
        ))
        count += 1
    return count


def is_empty(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT COUNT(*) AS n FROM customers").fetchone()["n"] == 0 and \
        conn.execute("SELECT COUNT(*) AS n FROM transactions").fetchone()["n"] == 0

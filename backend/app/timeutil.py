"""Time helpers.

Timestamps are stored as UTC epoch seconds. Business days ("today",
"yesterday") are calculated in India Standard Time (UTC+05:30, no DST).
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), name="IST")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def to_ts(dt: datetime) -> int:
    if dt.tzinfo is None:
        raise ValueError("naive datetime not allowed")
    return int(dt.timestamp())


def iso_ist(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=IST).isoformat()


def ist_date(dt: datetime) -> date:
    return dt.astimezone(IST).date()


def day_range(d: date) -> tuple[int, int]:
    """[start, end) epoch seconds of an IST calendar day."""
    start = datetime.combine(d, time.min, tzinfo=IST)
    return to_ts(start), to_ts(start + timedelta(days=1))


PERIODS = ("today", "yesterday", "week", "month", "all")

PERIOD_LABELS = {
    "today": "today",
    "yesterday": "yesterday",
    "week": "in the last 7 days",
    "month": "this month",
    "all": "in total",
}


def period_range(period: str, now: datetime | None = None) -> tuple[int | None, int | None]:
    now = now or now_utc()
    today = ist_date(now)
    if period == "today":
        return day_range(today)
    if period == "yesterday":
        return day_range(today - timedelta(days=1))
    if period == "week":
        start, _ = day_range(today - timedelta(days=6))
        _, end = day_range(today)
        return start, end
    if period == "month":
        start, _ = day_range(today.replace(day=1))
        _, end = day_range(today)
        return start, end
    if period == "all":
        return None, None
    raise ValueError(f"unknown period {period!r}")

"""Spoken dates for an entry, resolved in India Standard Time.

Understood: today / yesterday (aaj, ivattu, ninne, ನಿನ್ನೆ), day before yesterday (monne,
ಮೊನ್ನೆ), "3 days ago" (3 din pehle, 3 dina hinde), a weekday ("on Monday", "last Monday",
somvar, somavara, ಸೋಮವಾರ), and a calendar date ("3 December", "Dec 3", "3/12", "3rd of
December 2026"). Hindi "kal" means yesterday only next to a past-tense verb.

Anything else that sounds like a date (tomorrow, "last week", parso, a future or very old
date, two different dates) is UNCLEAR: the entry asks "Which day was this?" instead of
quietly using today. The character spans of a date are returned so its numbers ("3" in
"3 December") are never mistaken for an amount.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from .timeutil import IST, ist_date, now_utc

MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4,
    "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9,
    "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
WEEKDAYS = {
    0: ("monday", "somvar", "somwar", "somavara", "somavaara", "ಸೋಮವಾರ"),
    1: ("tuesday", "mangalvar", "mangalwar", "mangalavara", "ಮಂಗಳವಾರ"),
    2: ("wednesday", "budhvar", "budhwar", "budhavara", "ಬುಧವಾರ"),
    3: ("thursday", "guruvar", "guruwar", "guruvara", "brihaspativar", "ಗುರುವಾರ"),
    4: ("friday", "shukravar", "shukrawar", "shukravara", "ಶುಕ್ರವಾರ"),
    5: ("saturday", "shanivar", "shaniwar", "shanivara", "ಶನಿವಾರ"),
    6: ("sunday", "ravivar", "raviwar", "itvaar", "itwar", "ravivara", "bhanuvara", "ಭಾನುವಾರ",
        "ರವಿವಾರ"),
}
SMALL = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "ek": 1, "do": 2,
         "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "ondu": 1, "eradu": 2, "mooru": 3, "nalku": 4,
         "aidu": 5, "a": 1}
TODAY_WORDS = ("today", "aaj", "ivattu", "indu", "ಇವತ್ತು", "ಇಂದು")
YESTERDAY_WORDS = ("yesterday", "ninne", "ನಿನ್ನೆ")
DAY_BEFORE = ("day before yesterday", "monne", "ಮೊನ್ನೆ", "kal se pehle")
UNCLEAR_WORDS = ("tomorrow", "naale", "nale", "ನಾಳೆ", "parso", "parson", "last week", "last month",
                 "this week", "this month", "next week", "next month", "the other day", "recently")
KAL_PAST = {"diye", "diya", "di", "liya", "liye", "li", "kiya", "kiye", "tha", "thi", "the", "gaya",
            "gaye", "paid", "took", "gave", "bheja", "bheje", "mila", "chukaya", "lautaya"}

_W = r"(?<![\wಀ-೿])"   # word start (Latin or Kannada)
_E = r"(?![\wಀ-೿])"    # word end
_MONTH = "|".join(sorted(MONTHS, key=len, reverse=True))
_ORD = r"(?:st|nd|rd|th)?"


@dataclass
class DateResult:
    status: str = "none"           # "none" (nothing said), "date" or "unclear"
    day: date | None = None
    spans: list[tuple[int, int]] = field(default_factory=list)
    note: str | None = None


def today_ist(now: datetime | None = None) -> date:
    return ist_date(now or now_utc())


def occurred_at_for(day: date, now: datetime | None = None) -> datetime:
    """The stored time of an entry dated `day`: now for today, else midday IST that day."""
    now = now or now_utc()
    if day == today_ist(now):
        return now
    return datetime.combine(day, time(12, 0), tzinfo=IST)


def label(day: date, now: datetime | None = None) -> str:
    """'today (Sat 5 Dec)', 'yesterday (Fri 4 Dec)', 'Thursday 3 December'."""
    today = today_ist(now)
    short = f"{day:%a} {day.day} {day:%b}"
    if day == today:
        return f"today ({short})"
    if day == today - timedelta(days=1):
        return f"yesterday ({short})"
    year = f" {day.year}" if day.year != today.year else ""
    return f"{day:%A} {day.day} {day:%B}{year}"


def _unclear(note: str, spans=None) -> DateResult:
    return DateResult("unclear", None, spans or [], note)


def find_date(text: str, now: datetime | None = None) -> DateResult:
    """Resolve the one date mentioned in `text` (already normalised), if any."""
    low = text.lower()
    today = today_ist(now)
    found: list[tuple[date, tuple[int, int]]] = []
    unclear: list[str] = []
    spans: list[tuple[int, int]] = []

    def hit(day: date, m: re.Match) -> None:
        found.append((day, m.span()))
        spans.append(m.span())

    for w in UNCLEAR_WORDS:
        for m in re.finditer(_W + re.escape(w) + _E, low):
            unclear.append(m.group(0))
            spans.append(m.span())

    for w in DAY_BEFORE:
        for m in re.finditer(_W + re.escape(w) + _E, low):
            hit(today - timedelta(days=2), m)
    covered = list(spans)

    def free(m: re.Match) -> bool:
        return not any(a < m.end() and m.start() < b for a, b in covered)

    for m in re.finditer(_W + r"(\d{1,2}|" + "|".join(SMALL) + r")\s+(?:days?|din|dino|dina|dinagalu)\s+"
                         r"(?:ago|back|pehle|pahle|hinde|munche|ಹಿಂದೆ)" + _E, low):
        n = int(m.group(1)) if m.group(1).isdigit() else SMALL[m.group(1)]
        hit(today - timedelta(days=n), m) if 1 <= n <= 60 else unclear.append(m.group(0))
    for w in TODAY_WORDS:
        for m in re.finditer(_W + re.escape(w) + _E, low):
            if free(m):
                hit(today, m)
    for w in YESTERDAY_WORDS:
        for m in re.finditer(_W + re.escape(w) + _E, low):
            if free(m):
                hit(today - timedelta(days=1), m)
    for m in re.finditer(_W + r"kal" + _E, low):
        if not free(m):
            continue
        words = set(re.findall(r"[a-z']+", low))
        if words & KAL_PAST:
            hit(today - timedelta(days=1), m)
        else:
            unclear.append("kal")
            spans.append(m.span())

    # Calendar dates
    pats = [
        (_W + r"(\d{1,2})" + _ORD + r"\s+(?:of\s+)?(" + _MONTH + r")\.?(?:,?\s+(\d{4}))?" + _E, (1, 2, 3)),
        (_W + r"(" + _MONTH + r")\.?\s+(\d{1,2})" + _ORD + r"(?:,?\s+(\d{4}))?" + _E, (2, 1, 3)),
        (_W + r"(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?" + _E, (1, 2, 3)),
    ]
    for pat, (di, mi, yi) in pats:
        for m in re.finditer(pat, low):
            if not free(m):
                continue
            mon = m.group(mi)
            month = MONTHS.get(mon) if not mon.isdigit() else int(mon)
            year = m.group(yi)
            y = int(year) + (2000 if year and len(year) == 2 else 0) if year else today.year
            try:
                day = date(y, month, int(m.group(di)))
            except (TypeError, ValueError):
                continue  # "may 50" is not a date
            hit(day, m)
            covered.append(m.span())

    # Weekdays: the most recent one before today ("on Monday", "last Monday")
    for wd, names in WEEKDAYS.items():
        for n in names:
            for m in re.finditer(_W + r"(?:(last|pichhle|pichle|kaleda)\s+)?" + re.escape(n) + _E, low):
                back = (today.weekday() - wd) % 7
                if back == 0:
                    if m.group(1):
                        back = 7
                    else:
                        unclear.append(m.group(0))  # said on that weekday: today or a week ago?
                        spans.append(m.span())
                        continue
                hit(today - timedelta(days=back), m)

    if any(u in ("tomorrow", "naale", "nale", "ನಾಳೆ") for u in unclear):
        return _unclear("That date is in the future. Entries are only for money already given or taken.",
                        spans)
    if unclear:
        return _unclear(f"I heard “{unclear[0]}” but can't tell the exact day.", spans)
    days = {d for d, _ in found}
    if not days:
        return DateResult("none")
    if len(days) > 1:
        return _unclear("I heard more than one date.", spans)
    day = days.pop()
    if day > today:
        return _unclear("That date is in the future. Entries are only for money already given or taken.",
                        spans)
    if day < today - timedelta(days=365):
        return _unclear("That date is more than a year ago.", spans)
    return DateResult("date", day, spans)


def blank(text: str, spans: list[tuple[int, int]]) -> str:
    """`text` with the date words replaced by spaces (same length)."""
    chars = list(text)
    for a, b in spans:
        chars[a:b] = " " * (b - a)
    return "".join(chars)

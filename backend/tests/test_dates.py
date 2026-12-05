"""Dates said in an entry: resolved in IST, shown and stored as said, asked about when unclear.

Never quietly dated today: an unclear date ("last week", "tomorrow") holds the entry until a day
is given. A date's numbers ("3 December") are never read as the amount.
"""
from datetime import date, datetime, timedelta

import pytest

from app import ledger
from app.assistant import interpret
from app.conversation import interpret_reply
from app.dates import find_date, label, occurred_at_for, today_ist
from app.timeutil import IST

from .conftest import rid
from .test_phase2_conversation import add, ask, count

NOW = datetime(2026, 12, 5, 10, 0, tzinfo=IST)  # a Saturday


@pytest.mark.parametrize("text,day", [
    ("ramesh took 250 today", date(2026, 12, 5)),
    ("ramesh took 250 yesterday", date(2026, 12, 4)),
    ("ninne ramesh 250 tagondru", date(2026, 12, 4)),
    ("ನಿನ್ನೆ ರಮೇಶ್ 250", date(2026, 12, 4)),
    ("day before yesterday ramesh took 250", date(2026, 12, 3)),
    ("monne ramesh 250", date(2026, 12, 3)),
    ("3 days ago ramesh took 250", date(2026, 12, 2)),
    ("ramesh ne kal 250 liye", date(2026, 12, 4)),
    ("on monday ramesh took 250", date(2026, 11, 30)),
    ("last saturday ramesh took 250", date(2026, 11, 28)),
    ("ಸೋಮವಾರ ರಮೇಶ್ 250", date(2026, 11, 30)),
    ("ramesh took 250 on 3 december", date(2026, 12, 3)),
    ("ramesh took 250 on dec 3rd", date(2026, 12, 3)),
    ("ramesh took 250 on 3/12", date(2026, 12, 3)),
    ("ramesh took 250 on 20 november 2026", date(2026, 11, 20)),
])
def test_dates_are_resolved(text, day):
    r = find_date(text, NOW)
    assert (r.status, r.day) == ("date", day)


@pytest.mark.parametrize("text", [
    "ramesh will take 250 tomorrow", "naale ramesh 250", "ramesh took 250 last week",
    "ramesh 250 kal",                       # kal without a past verb: yesterday or tomorrow?
    "on saturday ramesh took 250",          # said on a Saturday: today or a week ago?
    "ramesh took 250 on 25 december",       # in the future
    "ramesh took 250 on 3 december 2024",   # over a year ago
    "ramesh took 250 yesterday on 1 december",  # two different days
])
def test_unclear_dates_are_unclear(text):
    assert find_date(text, NOW).status == "unclear"


@pytest.mark.parametrize("text", ["ramesh took 250", "ramesh paid 99.50 cash", "may 50 rupees",
                                  "ramesh took 3 packets for 120"])
def test_no_date(text):
    assert find_date(text, NOW).status == "none"


def test_labels_and_stored_time():
    assert label(date(2026, 12, 5), NOW) == "today (Sat 5 Dec)"
    assert label(date(2026, 12, 4), NOW) == "yesterday (Fri 4 Dec)"
    assert label(date(2026, 12, 3), NOW) == "Thursday 3 December"
    assert occurred_at_for(date(2026, 12, 5), NOW) == NOW
    assert occurred_at_for(date(2026, 12, 3), NOW) == datetime(2026, 12, 3, 12, 0, tzinfo=IST)


# ------------------------------------------------------------- end to end --

def _spoken(day: date) -> str:
    return f"{day.day} {day:%B}"


def test_a_said_date_is_on_the_card_and_never_the_amount(conn):
    add(conn, type="credit", amount_paise=10000, customer_name="Ramesh")
    day = today_ist() - timedelta(days=3)
    r = interpret(conn, f"Ramesh took 250 rupees on credit on {_spoken(day)}")
    assert r["status"] == "ready" and r["draft"]["amount_paise"] == 25000 and r["amount_candidates"] == []
    assert datetime.fromisoformat(r["draft"]["occurred_at"]).astimezone(IST).date() == day
    assert any(n.startswith("Dated ") for n in r["notes"])


def test_today_is_not_called_out(conn):
    add(conn, type="credit", amount_paise=10000, customer_name="Ramesh")
    r = interpret(conn, "Ramesh took 250 on credit today")
    assert r["status"] == "ready" and not any(n.startswith("Dated ") for n in r["notes"])


@pytest.mark.parametrize("text", ["Ramesh took 250 on credit last week", "Ramesh will take 250 tomorrow"])
def test_unclear_date_holds_the_entry(conn, text):
    add(conn, type="credit", amount_paise=10000, customer_name="Ramesh")
    before = count(conn)
    r = interpret(conn, text)
    assert r["status"] == "needs_clarification" and "date" in r["missing"]
    assert r["draft"]["occurred_at"] is None and count(conn) == before


def test_date_answer_keeps_the_rest_of_the_card(conn):
    add(conn, type="credit", amount_paise=10000, customer_name="Ramesh")
    p = ask(conn, "Ramesh took 250 on credit last week")
    assert "Which day" in p["question"]
    r = interpret_reply(conn, "yesterday", p)
    d = r["result"]["draft"]
    assert r["action"] == "update" and r["result"]["status"] == "ready"
    assert (d["type"], d["amount_paise"], d["customer_name"]) == ("credit", 25000, "Ramesh")
    assert datetime.fromisoformat(d["occurred_at"]).astimezone(IST).date() == today_ist() - timedelta(days=1)
    assert "dated yesterday" in r["understood"]


def test_date_answer_with_numbers_is_not_an_amount(conn):
    add(conn, type="credit", amount_paise=10000, customer_name="Ramesh")
    day = today_ist() - timedelta(days=2)
    r = interpret_reply(conn, _spoken(day), ask(conn, "Ramesh took 250 on credit last week"))
    d = r["result"]["draft"]
    assert d["amount_paise"] == 25000
    assert datetime.fromisoformat(d["occurred_at"]).astimezone(IST).date() == day


def test_unclear_date_answer_keeps_asking(conn):
    add(conn, type="credit", amount_paise=10000, customer_name="Ramesh")
    p = ask(conn, "Ramesh took 250 on credit last week")
    r = interpret_reply(conn, "tomorrow", p)
    assert r["action"] == "unclear"


def test_an_older_date_is_stored_and_counted_on_that_day(client):
    y = today_ist() - timedelta(days=1)
    body = {"type": "credit", "amount_paise": 25000, "customer_name": "Ravi", "client_request_id": rid(),
            "allow_new_customer": True, "occurred_at": occurred_at_for(y).isoformat()}
    res = client.post("/api/transactions", json=body)
    assert res.status_code == 201
    stored = datetime.fromisoformat(res.json()["transaction"]["occurred_at"]).astimezone(IST)
    assert stored.date() == y
    today = client.post("/api/interpret", json={"text": "How much credit did I give today?"}).json()
    yest = client.post("/api/interpret", json={"text": "How much credit did I give yesterday?"}).json()
    assert "₹250" in yest["text"] and "₹250" not in today["text"]


def test_future_or_ancient_dates_are_refused_by_the_ledger(conn):
    add(conn, type="credit", amount_paise=100, customer_name="Ramesh")
    now = datetime.now(IST)
    for when in (now + timedelta(days=2), now - timedelta(days=400)):
        with pytest.raises(ledger.LedgerError) as e:
            add(conn, type="credit", amount_paise=100, customer_name="Ramesh", occurred_at=when)
        assert e.value.code == "time_invalid"

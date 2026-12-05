"""Money stays right end to end, checked against the rows in SQLite, not only API messages:
balances, sales, reversals, idempotency, paise arithmetic, and agreement between the dashboard,
history totals, customer balances and each customer's running ledger."""
from datetime import timedelta

import pytest

from app.assistant import interpret
from app.conversation import interpret_reply
from app.dates import occurred_at_for, today_ist

from .conftest import rid
from .test_phase2_conversation import ask


def save(client, **kw):
    body = {"client_request_id": rid(), "source": "text", **kw}
    if kw.get("customer_name"):
        body.setdefault("allow_new_customer", True)
    res = client.post("/api/transactions", json=body)
    assert res.status_code in (200, 201), res.json()
    return res.json()


def balance(client, name):
    for c in client.get("/api/customers").json()["customers"]:
        if c["name"] == name:
            return c["balance_paise"]
    return None


def rows(db_file):
    import sqlite3
    con = sqlite3.connect(db_file)
    con.row_factory = sqlite3.Row
    out = [dict(r) for r in con.execute("SELECT * FROM transactions ORDER BY id")]
    con.close()
    return out


def test_credit_increases_and_repayment_decreases(client):
    save(client, type="credit", amount_paise=25000, customer_name="Ramesh")
    assert balance(client, "Ramesh") == 25000
    save(client, type="credit", amount_paise=5050, customer_name="Ramesh")
    assert balance(client, "Ramesh") == 30050
    save(client, type="repayment", method="upi", amount_paise=10050, customer_name="Ramesh")
    assert balance(client, "Ramesh") == 20000


def test_a_sale_never_changes_any_balance(client):
    save(client, type="credit", amount_paise=25000, customer_name="Ramesh")
    save(client, type="sale", method="cash", amount_paise=9900, customer_name="Ramesh")
    save(client, type="sale", method="upi", amount_paise=18000)
    assert balance(client, "Ramesh") == 25000
    assert client.get("/api/dashboard").json()["total_outstanding_paise"] == 25000


def test_sale_and_repayment_are_never_confused(conn):
    from .test_phase2_conversation import add
    add(conn, type="credit", amount_paise=30000, customer_name="Suresh")
    assert interpret(conn, "Suresh paid 200 by UPI")["draft"]["type"] == "repayment"      # owes: repayment
    assert interpret(conn, "sold 200 rupees of rice by UPI")["draft"]["type"] == "sale"    # walk-in: sale
    assert interpret(conn, "Suresh bought rice for 200 cash")["draft"]["type"] == "sale"   # bought: sale


def test_unclear_payments_are_never_saved(conn):
    from .test_phase2_conversation import add, count
    add(conn, type="credit", amount_paise=25000, customer_name="Suresh")
    add(conn, type="credit", amount_paise=10000, customer_name="Anil")
    add(conn, type="repayment", method="cash", amount_paise=10000, customer_name="Anil")
    before = count(conn)
    for text, missing in [("Suresh paid 500 by UPI", "amount"),  # more than owed
                          ("Anil paid 100 cash", "type"),        # owes nothing
                          ("Kiran paid 300 by UPI", "type")]:    # unknown: not quietly a sale
        r = interpret(conn, text)
        assert r["status"] == "needs_clarification" and missing in r["missing"], text
    assert count(conn) == before


def test_duplicate_submissions_write_one_row(client, db_file):
    body = {"type": "credit", "amount_paise": 25000, "customer_name": "Ramesh", "client_request_id": rid(),
            "allow_new_customer": True}
    codes = [client.post("/api/transactions", json=body).status_code for _ in range(4)]
    assert codes == [201, 200, 200, 200]
    assert len(rows(db_file)) == 1 and balance(client, "Ramesh") == 25000


def test_cancel_saves_nothing(conn):
    from .test_phase2_conversation import add, count
    add(conn, type="credit", amount_paise=25000, customer_name="Suresh")
    before = count(conn)
    p = ask(conn, "Suresh paid 200 rupees")
    for word in ["cancel", "beda", "ಬೇಡ", "nahi"]:
        assert interpret_reply(conn, word, p)["action"] == "cancel"
    assert count(conn) == before


def test_reversal_keeps_the_original_row_untouched(client, db_file):
    saved = save(client, type="credit", amount_paise=25000, customer_name="Ramesh", description="rice")
    original = rows(db_file)[0]
    tid = saved["transaction"]["id"]
    assert client.post(f"/api/transactions/{tid}/void", json={"reason": "wrong"}).status_code == 200
    after = rows(db_file)
    assert after[0] == original                      # never edited
    assert len(after) == 2 and after[1]["reverses_id"] == tid and after[1]["amount_paise"] == 25000
    assert balance(client, "Ramesh") == 0
    assert client.post(f"/api/transactions/{tid}/void", json={}).status_code == 409
    assert client.post(f"/api/transactions/{after[1]['id']}/void", json={}).status_code == 422  # a reversal can't be reversed
    assert len(rows(db_file)) == 2


def test_paise_are_exact(client):
    for _ in range(3):
        save(client, type="credit", amount_paise=3333, customer_name="Ramesh")  # ₹33.33 x 3
    save(client, type="credit", amount_paise=1, customer_name="Ramesh")         # 1 paisa
    assert balance(client, "Ramesh") == 10000
    r = client.post("/api/interpret", json={"text": "Ramesh took 99.50 on credit"}).json()
    assert r["draft"]["amount_paise"] == 9950
    assert client.post("/api/transactions", json={"type": "credit", "amount_paise": 0, "customer_name": "Ramesh",
                                                   "client_request_id": rid()}).status_code == 422


@pytest.fixture
def mixed(client):
    today, y, old = today_ist(), today_ist() - timedelta(days=1), today_ist() - timedelta(days=3)
    at = lambda d: occurred_at_for(d).isoformat()  # noqa: E731
    save(client, type="credit", amount_paise=25000, customer_name="Ramesh", occurred_at=at(today))
    save(client, type="credit", amount_paise=40000, customer_name="Suresh", occurred_at=at(y))
    save(client, type="repayment", method="cash", amount_paise=10000, customer_name="Suresh", occurred_at=at(today))
    save(client, type="repayment", method="upi", amount_paise=5000, customer_name="Ramesh", occurred_at=at(old))
    save(client, type="sale", method="cash", amount_paise=18000, occurred_at=at(today))
    save(client, type="sale", method="upi", amount_paise=7000, occurred_at=at(y))
    voided = save(client, type="credit", amount_paise=99900, customer_name="Ramesh", occurred_at=at(today))
    client.post(f"/api/transactions/{voided['transaction']['id']}/void", json={"reason": "test"})
    return client


def test_dashboard_history_and_balances_agree(mixed):
    c = mixed
    dash = c.get("/api/dashboard").json()
    today = c.get("/api/transactions?period=today").json()["totals"]
    assert dash["today"] == today
    assert (today["credit_given_paise"], today["repayments_paise"], today["sales_paid_paise"]) == (25000, 10000, 18000)
    assert today["cash_received_paise"] == 28000 and today["upi_received_paise"] == 0
    y = c.get("/api/transactions?period=yesterday").json()["totals"]
    assert (y["credit_given_paise"], y["sales_paid_paise"], y["upi_received_paise"]) == (40000, 7000, 7000)

    customers = c.get("/api/customers").json()
    bal = {x["name"]: x["balance_paise"] for x in customers["customers"]}
    assert bal == {"Ramesh": 20000, "Suresh": 30000}
    assert customers["total_outstanding_paise"] == dash["total_outstanding_paise"] == sum(bal.values())
    for x in customers["customers"]:
        detail = c.get(f"/api/customers/{x['id']}").json()
        assert detail["customer"]["balance_paise"] == x["balance_paise"]
        live = [e for e in detail["entries"] if not e["voided"] and not e["is_reversal"]]
        assert detail["entries"][0]["running_balance_paise"] == x["balance_paise"]  # newest first
        assert sum(e["amount_paise"] * (1 if e["type"] == "credit" else -1) for e in live) == x["balance_paise"]


def test_spoken_answers_match_the_ledger(mixed):
    c = mixed
    ask_ = lambda t: c.post("/api/interpret", json={"text": t}).json()["text"]  # noqa: E731
    assert ask_("How much does Ramesh owe me?") == "Ramesh owes you ₹200."
    assert "₹500" in ask_("Who still owes me money?")
    assert "₹250" in ask_("How much credit did I give today?")

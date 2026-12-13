"""Repayments are checked against the live balance inside the save itself, so no route (voice, chips,
Edit, manual entry or a direct request) can take a balance below zero without an explicit,
amount-specific yes. Every refusal is checked against the rows in SQLite, not only the response."""
import sqlite3
import threading

import pytest

from app import ledger
from app.assistant import interpret
from app.conversation import interpret_reply
from app.db import connect
from app.ledger import LedgerError, TxnInput

from .conftest import rid
from .test_phase2_conversation import add, ask, pending_from


def rows(db_file) -> list[dict]:
    con = sqlite3.connect(db_file)
    con.row_factory = sqlite3.Row
    out = [dict(r) for r in con.execute("SELECT * FROM transactions ORDER BY id")]
    names = [r["name"] for r in con.execute("SELECT name FROM customers ORDER BY id")]
    con.close()
    return [*out, {"customers": names}]


def owed(conn, name) -> int:
    return ledger.balance_of(conn, ledger.find_customer(conn, name)["id"])


def advance(name, amount, extra, request_id) -> dict:
    return {"customer_name": name, "amount_paise": amount, "advance_paise": extra, "client_request_id": request_id}


def repay(name="Suresh", amount=25000, **kw) -> dict:
    return {"type": "repayment", "method": "cash", "customer_name": name, "amount_paise": amount,
            "client_request_id": rid(), **kw}


@pytest.fixture
def shop(client, conn):
    """Suresh owes 250, Anil owes 0. `client` and `conn` use the same database file."""
    add(conn, type="credit", amount_paise=25000, customer_name="Suresh")
    add(conn, type="credit", amount_paise=10000, customer_name="Anil")
    add(conn, type="repayment", method="cash", amount_paise=10000, customer_name="Anil")
    return client


# ------------------------------------------------- 1. the save is the authority --

@pytest.mark.parametrize("body", [
    repay(amount=90000), repay(amount=25001), repay("Anil", 100),
    repay("Kiran", 50000, allow_new_customer=True),
    repay(amount=90000, expected_balance_paise=25000),  # knowing the balance is not a yes to an advance
])
def test_more_than_is_owed_is_refused_and_writes_nothing(shop, db_file, body):
    before = rows(db_file)
    res = shop.post("/api/transactions", json=body)
    assert res.status_code == 409 and res.json()["error"] == "advance_not_confirmed"
    assert rows(db_file) == before  # no entry, and no new customer either


def test_up_to_the_balance_is_saved(shop, conn, db_file):
    n = len(rows(db_file))
    assert shop.post("/api/transactions", json=repay(amount=10000)).status_code == 201
    assert shop.post("/api/transactions", json=repay(amount=15000, expected_balance_paise=15000)).status_code == 201
    assert owed(conn, "Suresh") == 0 and len(rows(db_file)) == n + 2


def test_a_confirmed_advance_is_saved_exactly(shop, conn, db_file):
    body = repay(amount=90000, expected_balance_paise=25000)
    body["advance_confirmation"] = advance("Suresh", 90000, 65000, body["client_request_id"])
    res = shop.post("/api/transactions", json=body)
    assert res.status_code == 201 and res.json()["customer_balance_paise"] == -65000
    assert rows(db_file)[-2]["amount_paise"] == 90000 and owed(conn, "Suresh") == -65000


def test_a_confirmed_advance_can_add_the_customer(shop, conn):
    body = repay("Kiran", 50000, allow_new_customer=True)
    body["advance_confirmation"] = advance("Kiran", 50000, 50000, body["client_request_id"])
    assert shop.post("/api/transactions", json=body).status_code == 201
    assert owed(conn, "Kiran") == -50000


@pytest.mark.parametrize("change", [
    {"customer_name": "Anil"}, {"amount_paise": 80000}, {"advance_paise": 60000}, {"advance_paise": 90000},
    {"client_request_id": "another-request-1"},
])
def test_an_advance_confirmed_for_something_else_is_refused(shop, db_file, change):
    body = repay(amount=90000)
    body["advance_confirmation"] = {**advance("Suresh", 90000, 65000, body["client_request_id"]), **change}
    before = rows(db_file)
    res = shop.post("/api/transactions", json=body)
    assert res.status_code == 409 and res.json()["error"] == "advance_not_confirmed"
    assert rows(db_file) == before


# -------------------------------------------------------------- 2. stale balance --

@pytest.mark.parametrize("change,now", [
    (dict(type="repayment", method="cash", amount_paise=5000), 20000),   # went down
    (dict(type="credit", amount_paise=5000), 30000),                     # went up
    (dict(type="repayment", method="upi", amount_paise=25000), 0),       # cleared meanwhile
])
def test_a_balance_changed_while_the_card_was_open_is_refused(shop, conn, db_file, change, now):
    body = repay(amount=25000, expected_balance_paise=25000)  # the card showed 250
    add(conn, customer_name="Suresh", **change)
    before = rows(db_file)
    res = shop.post("/api/transactions", json=body)
    assert res.status_code == 409
    assert res.json()["error"] == "balance_changed" and res.json()["balance_paise"] == now
    assert "Nothing was saved" in res.json()["message"]
    assert rows(db_file) == before and owed(conn, "Suresh") == now


def test_an_old_advance_confirmation_does_not_survive_a_balance_change(shop, conn, db_file):
    body = repay(amount=90000, expected_balance_paise=25000)
    body["advance_confirmation"] = advance("Suresh", 90000, 65000, body["client_request_id"])
    add(conn, type="credit", amount_paise=10000, customer_name="Suresh")
    before = rows(db_file)
    assert shop.post("/api/transactions", json=body).json()["error"] == "balance_changed"
    body.pop("expected_balance_paise")  # even without the shown balance, 650 is no longer the advance
    assert shop.post("/api/transactions", json=body).json()["error"] == "advance_not_confirmed"
    assert rows(db_file) == before


def test_credit_and_sales_are_not_affected(shop):
    assert shop.post("/api/transactions", json={**repay(), "type": "credit", "method": "credit"}).status_code == 201
    assert shop.post("/api/transactions", json={**repay("Anil", 99900), "type": "sale"}).status_code == 201


# ------------------------------------------------ 3. duplicates and concurrency --

def test_a_repeated_request_returns_the_saved_entry_even_after_the_balance_changed(shop, conn, db_file):
    body = repay(amount=25000, expected_balance_paise=25000)
    first = shop.post("/api/transactions", json=body)
    again = [shop.post("/api/transactions", json=body) for _ in range(3)]
    assert first.status_code == 201 and [r.status_code for r in again] == [200, 200, 200]
    assert {r.json()["transaction"]["id"] for r in [first, *again]} == {first.json()["transaction"]["id"]}
    assert sum(r.get("client_request_id") == body["client_request_id"] for r in rows(db_file)) == 1
    assert owed(conn, "Suresh") == 0


def race(bodies: list[dict]) -> list[str]:
    """Save every body at the same moment, each on its own connection."""
    gate, out = threading.Barrier(len(bodies)), []

    def one(b):
        c = connect()
        try:
            gate.wait()
            out.append("duplicate" if ledger.create_transaction(c, TxnInput(**b))[1] else "saved")
        except LedgerError as exc:
            out.append(exc.code)
        finally:
            c.close()

    threads = [threading.Thread(target=one, args=(b,)) for b in bodies]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return sorted(out)


@pytest.mark.parametrize("shown,refusal", [(25000, "balance_changed"), (None, "advance_not_confirmed")])
def test_two_full_repayments_at_once_save_only_one(shop, conn, db_file, shown, refusal):
    n = len(rows(db_file))
    out = race([repay(amount=25000, expected_balance_paise=shown) for _ in range(6)])
    assert out == sorted(["saved"] + [refusal] * 5)
    assert len(rows(db_file)) == n + 1 and owed(conn, "Suresh") == 0


def test_the_same_request_sent_at_once_saves_only_one(shop, conn, db_file):
    n, body = len(rows(db_file)), repay(amount=25000, expected_balance_paise=25000)
    assert race([dict(body) for _ in range(6)]) == ["duplicate"] * 5 + ["saved"]
    assert len(rows(db_file)) == n + 1 and owed(conn, "Suresh") == 0


# ------------------------------------------------------- 4. follow-up answers --

def chat(conn, sentence, *answers):
    """The last card, after answering each question in turn."""
    r = interpret(conn, sentence)
    for a in answers:
        x = interpret_reply(conn, a, pending_from(r))
        assert x["action"] == "update", (a, x)
        r = x["result"]
    return r


@pytest.mark.parametrize("sentence,answers", [
    ("Suresh paid by UPI", ["900"]),                    # the amount comes late
    ("Suresh returned money in cash", ["900 rupees"]),
    ("Suresh paid 200 by UPI", ["900"]),                # corrected upwards
    ("Suresh paid back", ["900"]),                      # method still missing too
])
def test_a_late_amount_above_the_balance_is_asked(shop, conn, db_file, sentence, answers):
    before = rows(db_file)
    r = chat(conn, sentence, *answers)
    assert r["status"] == "needs_clarification" and "amount" in r["missing"]
    assert r["draft"]["amount_paise"] is None and r["amount_candidates"] == [90000, 25000]
    assert r["question"] == "Suresh owes ₹250. Did Suresh pay ₹900 or ₹250?"
    assert rows(db_file) == before


def test_choosing_the_larger_amount_deliberately_is_not_asked_twice(shop, conn):
    r = chat(conn, "Suresh paid back", "900", "900", "cash")
    d = r["draft"]
    assert r["status"] == "ready" and (d["amount_paise"], d["new_balance_paise"]) == (90000, -65000)
    assert any("advance" in w for w in d["warnings"])


def test_choosing_the_balance_gives_a_clean_card(shop, conn):
    d = chat(conn, "Suresh paid by UPI", "900", "250")["draft"]
    assert (d["amount_paise"], d["new_balance_paise"], d["warnings"]) == (25000, 0, [])


def test_changing_the_customer_checks_the_new_customer(shop, conn):
    add(conn, type="credit", amount_paise=5000, customer_name="Lakshmi")
    r = chat(conn, "Suresh paid 200 by UPI", "it was Lakshmi")
    assert r["question"] == "Lakshmi owes ₹50. Did Lakshmi pay ₹200 or ₹50?"
    r = chat(conn, "Suresh paid 200 by UPI", "it was Anil")
    assert r["draft"]["type"] is None and r["question"] == "Anil owes nothing right now. Was this a sale?"


def test_an_answer_about_one_customer_is_no_yes_for_another(shop, conn):
    """The card still carries 900/250 (asked about Suresh) when the name was edited to Lakshmi."""
    add(conn, type="credit", amount_paise=5000, customer_name="Lakshmi")
    p = {**pending_from(chat(conn, "Suresh paid by UPI", "900")), "customer_name": "Lakshmi"}
    r = interpret_reply(conn, "900", p)["result"]
    assert r["question"] == "Lakshmi owes ₹50. Did Lakshmi pay ₹900 or ₹50?"


@pytest.mark.parametrize("sentence,question", [
    ("Kiran paid back by cash", "Kiran is not in your khata yet. Was this a sale to Kiran?"),
    ("Anil returned money in cash", "Anil owes nothing right now. Was this a sale?"),
])
def test_unknown_or_clear_customer_is_asked_before_any_amount(shop, conn, db_file, sentence, question):
    before = rows(db_file)
    r = interpret(conn, sentence)
    assert r["question"] == question and r["draft"]["type"] is None
    late = interpret_reply(conn, "500", pending_from(r))["result"]
    assert late["status"] == "needs_clarification" and late["missing"] == ["type"]
    assert rows(db_file) == before


@pytest.mark.parametrize("word", ["cancel", "no", "nahi", "beda", "ಬೇಡ"])
def test_cancel_after_a_late_amount_writes_nothing(shop, conn, db_file, word):
    before = rows(db_file)
    assert interpret_reply(conn, word, pending_from(chat(conn, "Suresh paid by UPI", "900", "900")))["action"] == "cancel"
    assert interpret_reply(conn, word, ask(conn, "Suresh paid by UPI"))["action"] == "cancel"
    assert rows(db_file) == before

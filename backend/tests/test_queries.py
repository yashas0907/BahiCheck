"""Natural-language questions are answered from real saved records."""
from datetime import timedelta

from app import ledger
from app.assistant import interpret
from app.ledger import TxnInput
from app.queries import answer_query
from app.timeutil import now_utc

from .conftest import rid


def add(conn, **kw):
    kw.setdefault("client_request_id", rid())
    kw.setdefault("allow_new_customer", True)
    return ledger.create_transaction(conn, TxnInput(**kw))[0]


def test_empty_database_answers(conn):
    assert answer_query(conn, "How much does Ramesh owe me?")["intent"] == "unknown_customer"
    assert answer_query(conn, "Who still owes me money?")["text"].startswith("Nobody owes you")
    assert answer_query(conn, "How much did I receive through UPI today?")["total_paise"] == 0
    assert answer_query(conn, "Show me today's transactions")["transactions"] == []
    assert answer_query(conn, "How much credit did I give today?")["total_paise"] == 0


def test_customer_balance(conn):
    add(conn, type="credit", amount_paise=25000, customer_name="Ramesh")
    add(conn, type="repayment", method="cash", amount_paise=10000, customer_name="Ramesh")
    a = answer_query(conn, "How much does Ramesh owe me?")
    assert a["intent"] == "customer_balance"
    assert a["customer"]["balance_paise"] == 15000
    assert a["text"] == "Ramesh owes you ₹150."


def test_unknown_customer_balance(conn):
    add(conn, type="credit", amount_paise=25000, customer_name="Ramesh")
    a = answer_query(conn, "How much does Priya owe me?")
    assert a["intent"] == "unknown_customer"
    assert "Priya" in a["text"]


def test_debtors_list(conn):
    add(conn, type="credit", amount_paise=25000, customer_name="Ramesh")
    add(conn, type="credit", amount_paise=70000, customer_name="Lakshmi")
    add(conn, type="credit", amount_paise=10000, customer_name="Anil")
    add(conn, type="repayment", method="upi", amount_paise=10000, customer_name="Anil")  # cleared
    a = answer_query(conn, "Who still owes me money?")
    assert a["intent"] == "debtors"
    assert [c["name"] for c in a["customers"]] == ["Lakshmi", "Ramesh"]
    assert a["total_paise"] == 95000


def test_today_upi_receipts_excludes_other_days_and_cash(conn):
    add(conn, type="sale", method="upi", amount_paise=20000)
    add(conn, type="credit", amount_paise=50000, customer_name="Suresh")
    add(conn, type="repayment", method="upi", amount_paise=15000, customer_name="Suresh")
    add(conn, type="sale", method="cash", amount_paise=99900)
    add(conn, type="sale", method="upi", amount_paise=77700, occurred_at=now_utc() - timedelta(days=2))
    a = answer_query(conn, "How much did I receive through UPI today?")
    assert a["intent"] == "received" and a["method"] == "upi"
    assert a["total_paise"] == 35000


def test_today_credit_entries(conn):
    add(conn, type="credit", amount_paise=25000, customer_name="Ramesh")
    add(conn, type="credit", amount_paise=15000, customer_name="Anil")
    add(conn, type="credit", amount_paise=99900, customer_name="Anil", occurred_at=now_utc() - timedelta(days=2))
    a = answer_query(conn, "How much credit did I give today?")
    assert a["intent"] == "credit_given"
    assert a["total_paise"] == 40000
    assert len(a["transactions"]) == 2


def test_voided_entries_excluded_from_answers(conn):
    t = add(conn, type="credit", amount_paise=25000, customer_name="Ramesh")
    ledger.void_transaction(conn, t["id"], "mistake")
    assert answer_query(conn, "How much does Ramesh owe me?")["customer"]["balance_paise"] == 0
    assert answer_query(conn, "How much credit did I give today?")["total_paise"] == 0


def test_today_transactions_list(conn):
    add(conn, type="credit", amount_paise=25000, customer_name="Ramesh")
    add(conn, type="sale", method="cash", amount_paise=5000)
    add(conn, type="sale", method="cash", amount_paise=5000, occurred_at=now_utc() - timedelta(days=1, hours=1))
    a = answer_query(conn, "Show me today's transactions")
    assert a["intent"] == "transactions"
    assert len(a["transactions"]) == 2


def test_yesterday_period(conn):
    add(conn, type="sale", method="cash", amount_paise=5000, occurred_at=now_utc() - timedelta(days=1))
    a = answer_query(conn, "How much cash did I receive yesterday?")
    assert a["period"] == "yesterday"
    # yesterday in IST — the entry 24h ago is always on the previous IST day
    assert a["total_paise"] == 5000


def test_interpret_routes_payment_to_repayment_when_owing(conn):
    add(conn, type="credit", amount_paise=25000, customer_name="Suresh")
    r = interpret(conn, "Suresh paid 200 rupees through UPI")
    assert r["kind"] == "transaction" and r["status"] == "ready"
    assert r["draft"]["type"] == "repayment"
    assert r["draft"]["new_balance_paise"] == 5000
    # more than is owed is asked about, never silently turned into an advance
    r = interpret(conn, "Suresh paid 500 rupees through UPI")
    assert r["status"] == "needs_clarification" and r["amount_candidates"] == [50000, 25000]


def test_interpret_routes_payment_to_sale_when_not_owing(conn):
    add(conn, type="credit", amount_paise=100, customer_name="Suresh")
    add(conn, type="repayment", method="cash", amount_paise=100, customer_name="Suresh")
    r = interpret(conn, "Suresh paid 500 rupees through UPI")
    # owes nothing: asked whether it was a sale, not silently recorded as one
    assert r["status"] == "needs_clarification" and r["draft"]["type"] is None
    assert r["question"] == "Suresh owes nothing right now. Was this a sale?"


def test_interpret_unclear_never_saves(conn):
    r = interpret(conn, "Ramesh took groceries on credit")
    assert r["status"] == "needs_clarification" and "amount" in r["missing"]
    assert ledger.list_transactions(conn) == []
    assert interpret(conn, "blah blah")["kind"] == "not_understood"

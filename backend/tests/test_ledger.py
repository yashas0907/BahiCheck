"""Financial integrity of the ledger."""
from datetime import timedelta

import pytest

from app import ledger
from app.ledger import LedgerError, TxnInput
from app.timeutil import now_utc

from .conftest import rid


def add(conn, **kw):
    kw.setdefault("client_request_id", rid())
    kw.setdefault("allow_new_customer", True)
    return ledger.create_transaction(conn, TxnInput(**kw))[0]


def bal(conn, name):
    return ledger.balance_of(conn, ledger.find_customer(conn, name)["id"])


def test_credit_increases_balance(conn):
    add(conn, type="credit", amount_paise=25000, customer_name="Ramesh")
    assert bal(conn, "Ramesh") == 25000
    add(conn, type="credit", amount_paise=10050, customer_name="ramesh")  # same customer, any case
    assert bal(conn, "Ramesh") == 35050


def test_repayment_decreases_balance(conn):
    add(conn, type="credit", amount_paise=25000, customer_name="Ramesh")
    add(conn, type="repayment", method="cash", amount_paise=10000, customer_name="Ramesh")
    assert bal(conn, "Ramesh") == 15000


def test_sale_does_not_change_outstanding(conn):
    add(conn, type="credit", amount_paise=25000, customer_name="Suresh")
    add(conn, type="sale", method="upi", amount_paise=50000, customer_name="Suresh")
    add(conn, type="sale", method="cash", amount_paise=18000)
    assert bal(conn, "Suresh") == 25000
    assert sum(c["balance_paise"] for c in ledger.debtors(conn)) == 25000


def test_unknown_customer_requires_confirmation(conn):
    with pytest.raises(LedgerError) as e:
        add(conn, type="credit", amount_paise=100, customer_name="Priya", allow_new_customer=False)
    assert e.value.code == "customer_not_found"
    assert ledger.find_customer(conn, "Priya") is None
    assert ledger.list_transactions(conn) == []


@pytest.mark.parametrize("amount", [0, -100, 10_00_000 * 100 + 1])
def test_invalid_amount_rejected(conn, amount):
    with pytest.raises(LedgerError):
        add(conn, type="credit", amount_paise=amount, customer_name="Ramesh")
    assert ledger.list_transactions(conn) == []


@pytest.mark.parametrize("kw", [
    {"type": "credit", "customer_name": None},
    {"type": "credit", "customer_name": "   "},
    {"type": "repayment", "customer_name": "Ramesh"},          # no method
    {"type": "sale", "method": "credit"},
    {"type": "refund", "customer_name": "Ramesh"},
    {"type": "credit", "method": "upi", "customer_name": "Ramesh"},
    {"type": "credit", "customer_name": "R4mesh"},
    {"type": "credit", "customer_name": "Ramesh", "occurred_at": now_utc() + timedelta(days=1)},
])
def test_invalid_inputs_rejected(conn, kw):
    with pytest.raises(LedgerError):
        add(conn, amount_paise=100, **kw)


def test_duplicate_submission_saves_once(conn):
    req = rid()
    t1, dup1 = ledger.create_transaction(conn, TxnInput(type="credit", amount_paise=25000, customer_name="Ramesh",
                                                        client_request_id=req, allow_new_customer=True))
    t2, dup2 = ledger.create_transaction(conn, TxnInput(type="credit", amount_paise=25000, customer_name="Ramesh",
                                                        client_request_id=req, allow_new_customer=True))
    assert (dup1, dup2) == (False, True)
    assert t1["id"] == t2["id"]
    assert len(ledger.list_transactions(conn)) == 1
    assert bal(conn, "Ramesh") == 25000


def test_reused_request_id_for_different_entry_conflicts(conn):
    req = rid()
    add(conn, type="credit", amount_paise=25000, customer_name="Ramesh", client_request_id=req)
    with pytest.raises(LedgerError) as e:
        add(conn, type="credit", amount_paise=99900, customer_name="Ramesh", client_request_id=req)
    assert e.value.status == 409


def test_void_is_audited_and_restores_balance(conn):
    t = add(conn, type="credit", amount_paise=25000, customer_name="Ramesh")
    add(conn, type="credit", amount_paise=5000, customer_name="Ramesh")
    voided = ledger.void_transaction(conn, t["id"], "Wrong amount")
    assert voided["voided"] is True
    assert bal(conn, "Ramesh") == 5000
    rows = ledger.list_transactions(conn)
    assert len(rows) == 3  # original kept + reversal row
    rev = next(r for r in rows if r["is_reversal"])
    assert rev["reverses_id"] == t["id"] and rev["void_reason"] == "Wrong amount"
    with pytest.raises(LedgerError):
        ledger.void_transaction(conn, t["id"], None)
    with pytest.raises(LedgerError):
        ledger.void_transaction(conn, rev["id"], None)


def test_customer_ledger_running_balance(conn):
    add(conn, type="credit", amount_paise=85000, customer_name="Ramesh")
    add(conn, type="repayment", method="cash", amount_paise=30000, customer_name="Ramesh")
    add(conn, type="credit", amount_paise=10000, customer_name="Ramesh")
    add(conn, type="credit", amount_paise=77700, customer_name="Suresh")
    detail = ledger.customer_ledger(conn, ledger.find_customer(conn, "Ramesh")["id"])
    assert [e["running_balance_paise"] for e in detail["entries"]] == [65000, 55000, 85000]
    assert detail["customer"]["balance_paise"] == 65000
    assert detail["customer"]["credit_total_paise"] == 95000
    assert detail["customer"]["repaid_total_paise"] == 30000
    assert all(e["customer_name"] == "Ramesh" for e in detail["entries"])


def test_history_is_ordered_and_complete(conn):
    base = now_utc() - timedelta(hours=3)
    add(conn, type="credit", amount_paise=100, customer_name="A", occurred_at=base)
    add(conn, type="sale", method="cash", amount_paise=200, occurred_at=base + timedelta(hours=1))
    add(conn, type="repayment", method="upi", amount_paise=50, customer_name="A", occurred_at=base + timedelta(hours=2))
    rows = ledger.list_transactions(conn)
    assert [r["amount_paise"] for r in rows] == [50, 200, 100]
    assert [r["type"] for r in rows] == ["repayment", "sale", "credit"]


def test_period_totals(conn):
    add(conn, type="credit", amount_paise=25000, customer_name="Ramesh")
    add(conn, type="sale", method="cash", amount_paise=10000)
    add(conn, type="sale", method="upi", amount_paise=20000)
    add(conn, type="repayment", method="upi", amount_paise=5000, customer_name="Ramesh")
    add(conn, type="repayment", method="cash", amount_paise=3000, customer_name="Ramesh")
    add(conn, type="sale", method="upi", amount_paise=99900,
        occurred_at=now_utc() - timedelta(days=3))  # not today
    d = ledger.dashboard(conn)["today"]
    assert d["upi_received_paise"] == 25000
    assert d["cash_received_paise"] == 13000
    assert d["credit_given_paise"] == 25000
    assert d["sales_paid_paise"] == 30000
    assert d["total_sales_paise"] == 55000
    assert d["repayments_paise"] == 8000


def test_preview_does_not_write(conn):
    p = ledger.preview(conn, TxnInput(type="credit", amount_paise=25000, customer_name="Ramesh"))
    assert p["is_new_customer"] is True
    assert p["new_balance_paise"] == 25000
    assert ledger.list_transactions(conn) == [] and ledger.all_customers(conn) == []


def test_overpayment_warns_and_becomes_advance(conn):
    add(conn, type="credit", amount_paise=10000, customer_name="Anil")
    p = ledger.preview(conn, TxnInput(type="repayment", method="cash", amount_paise=30000, customer_name="Anil"))
    assert p["new_balance_paise"] == -20000
    assert any("advance" in w for w in p["warnings"])


def test_similar_customer_suggested(conn):
    add(conn, type="credit", amount_paise=100, customer_name="Ramesh")
    p = ledger.preview(conn, TxnInput(type="credit", amount_paise=100, customer_name="Rameshh"))
    assert [c["name"] for c in p["similar_customers"]] == ["Ramesh"]

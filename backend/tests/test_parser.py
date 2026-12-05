"""Transaction understanding: deterministic parsing of shopkeeper speech."""
import pytest

from app.parser import looks_like_query, parse_transaction

KNOWN = ["Ramesh", "Suresh", "Lakshmi", "Anil"]


@pytest.mark.parametrize("text,typ,method,paise,name", [
    ("Ramesh took 250 rupees worth of groceries on credit.", "credit", "credit", 25000, "Ramesh"),
    ("Ramesh ge 250 rupees udhaar haaku", "credit", "credit", 25000, "Ramesh"),
    ("Add 100 rupees cash repayment from Ramesh", "repayment", "cash", 10000, "Ramesh"),
    ("Lakshmi returned 400 rupees through GPay", "repayment", "upi", 40000, "Lakshmi"),
    ("Anil ne 300 wapas diye cash mein", "repayment", "cash", 30000, "Anil"),
    ("Suresh ko 1,200 rupees udhaar diya", "credit", "credit", 120000, "Suresh"),
    ("Sold rice for 180 rupees cash", "sale", "cash", 18000, None),
    ("UPI sale of ₹640", "sale", "upi", 64000, None),
    ("Ramesh paid 200 of his udhaar", "repayment", None, 20000, "Ramesh"),
    ("ರಮೇಶ್‌ಗೆ 250 ರೂಪಾಯಿ ಉದ್ರಿ", "credit", "credit", 25000, "Ramesh"),  # matched across scripts
    ("Ramesh ge ೨೫೦ udri", "credit", "credit", 25000, "Ramesh"),  # Kannada digits
])
def test_parses_core_transactions(text, typ, method, paise, name):
    d = parse_transaction(text, KNOWN)
    assert d.type == typ
    assert d.method == method
    assert d.amount_paise == paise
    assert d.customer_name == name


@pytest.mark.parametrize("text,paise", [
    ("Priya took two hundred and fifty rupees on credit", 25000),
    ("Priya took twenty five rupees on credit", 2500),
    ("Priya took 2 thousand 500 on credit", 250000),
    ("Priya took 1.5k on credit", 150000),
    ("Priya took dhai sau udhaar", 25000),
    ("Priya took Rs.99.50 on credit", 9950),
    ("Priya took 1,50,000 on credit", 15000000),
])
def test_amount_formats(text, paise):
    assert parse_transaction(text, KNOWN).amount_paise == paise


def test_new_customer_name_is_preserved():
    d = parse_transaction("Priya took 250 rupees on credit", KNOWN)
    assert d.customer_name == "Priya"


def test_quantity_is_not_mistaken_for_amount():
    d = parse_transaction("Ramesh took 2 kg rice for 120 rupees on credit", KNOWN)
    assert d.amount_paise == 12000
    assert d.description == "Rice"


def test_missing_amount_is_not_invented():
    d = parse_transaction("Ramesh took groceries on credit", KNOWN)
    assert d.amount_paise is None
    assert "amount" in d.missing


def test_two_amounts_are_ambiguous():
    d = parse_transaction("Lakshmi 250 500 credit", KNOWN)
    assert d.amount_paise is None
    assert d.amount_candidates == [25000, 50000]
    assert "amount" in d.missing


def test_unmarked_second_number_is_not_silently_dropped():
    # Regression: "250 or 300 rupees" must ask, not pick the rupee-marked 300.
    d = parse_transaction("Ramesh repaid 250 or 300 rupees", KNOWN)
    assert d.amount_paise is None
    assert d.amount_candidates == [25000, 30000]


def test_item_count_is_not_an_amount():
    d = parse_transaction("Anil bought 2 soaps for 50 rupees cash", KNOWN)
    assert d.amount_paise == 5000


def test_missing_type_asks():
    d = parse_transaction("Ramesh 250 rupees", KNOWN)
    assert d.type is None
    assert "type" in d.missing


def test_repayment_without_method_asks_for_method():
    d = parse_transaction("Ramesh repaid 100 rupees", KNOWN)
    assert d.type == "repayment"
    assert d.method is None
    assert "method" in d.missing


def test_both_cash_and_upi_is_ambiguous():
    d = parse_transaction("Ramesh repaid 100 cash and UPI", KNOWN)
    assert d.method is None
    assert "method" in d.missing


def test_credit_without_name_requires_customer():
    d = parse_transaction("250 rupees udhaar", KNOWN)
    assert d.customer_name is None
    assert "customer" in d.missing


def test_paid_alone_defers_type_to_balance():
    d = parse_transaction("Suresh paid 500 rupees through UPI", KNOWN)
    assert d.type is None and d.type_reason == "payment"
    assert d.method == "upi" and d.amount_paise == 50000


def test_yesterday_flag():
    from datetime import timedelta
    from app.dates import today_ist
    d = parse_transaction("Ramesh took 100 on credit yesterday", KNOWN)
    assert d.date_status == "date" and d.day == today_ist() - timedelta(days=1)


@pytest.mark.parametrize("text", [
    "How much does Ramesh owe me?", "Who still owes me money", "Show me today's transactions",
    "How much credit did I give today?", "Ramesh ka baaki kitna hai?", "total outstanding",
])
def test_queries_detected(text):
    assert looks_like_query(text)


@pytest.mark.parametrize("text", [
    "Ramesh took 250 rupees on credit", "Add 100 rupees cash repayment from Ramesh",
    "Suresh paid 500 rupees through UPI",
])
def test_transactions_not_detected_as_queries(text):
    assert not looks_like_query(text)

"""Phase 1 regression tests: every financial-accuracy failure found in the 4 Dec 2026 audit.

A. amounts   B. direction / negation   C. customer identity   D. intent   E. repeats
"""
from datetime import timedelta

import pytest

from app import ledger
from app.assistant import interpret
from app.ledger import TxnInput
from app.parser import looks_like_query, parse_transaction
from app.timeutil import now_utc, to_ts
from app.translit import kannada_to_latin, phonetic_key

from .conftest import rid

KNOWN = ["Ramesh", "Suresh", "Lakshmi", "Anil"]


def add(conn, **kw):
    kw.setdefault("client_request_id", rid())
    kw.setdefault("allow_new_customer", True)
    return ledger.create_transaction(conn, TxnInput(**kw))[0]


def count(conn) -> int:
    return conn.execute("SELECT COUNT(*) AS n FROM transactions").fetchone()["n"]


# ------------------------------------------------------------------ A. amounts --

@pytest.mark.parametrize("text,paise", [
    # audit failures: these produced ₹200, ₹500 and ₹50
    ("Ramesh ek hazaar 200 rupees credit", 120000),
    ("Ramesh ge eradu saavira 500 udhaar haaku", 250000),
    ("Ramesh ko paanch sau 50 rupaye udhaar", 55000),
    # audit: these asked for the amount instead of understanding it
    ("Ramesh ko paanch sau rupaye udhaar likho", 50000),
    ("Ramesh ge ainooru rupayi udri haaku", 50000),
    # more Hindi / Kannada composition
    ("Ramesh ko ek hazaar do sau udhaar", 120000),
    ("Ramesh ko do sau rupaye udhaar", 20000),
    ("Ramesh ko paanch sau pachaas udhaar", 55000),
    ("Ramesh ko saadhe teen sau udhaar", 35000),
    ("Ramesh ge ondu saavirada ainooru udri", 150000),
    ("Ramesh ge ainooru aivattu udri", 55000),
    ("Ramesh ge ippattu aidu rupayi udri", 2500),
    ("Ramesh ge nooru rupayi udri", 10000),
    ("Ramesh took a hundred rupees on credit", 10000),
    ("ರಮೇಶ್‌ಗೆ ಐನೂರು ರೂಪಾಯಿ ಉದ್ರಿ", 50000),
    ("ರಮೇಶ್‌ಗೆ ಎರಡು ಸಾವಿರ ರೂಪಾಯಿ ಉದ್ರಿ", 200000),
    # digits still work
    ("Ramesh ko ₹1,200 udhaar", 120000),
    ("Ramesh ge ₹2,500 udri", 250000),
    ("Ramesh took ₹550 on credit", 55000),
    # "de do" is "give", not the number two
    ("Ramesh ko 500 udhaar de do", 50000),
])
def test_hindi_kannada_amounts(text, paise):
    d = parse_transaction(text, KNOWN)
    assert d.amount_paise == paise
    assert "amount" not in d.missing


def test_unknown_number_word_before_scale_is_not_shrunk():
    # "chhabbis" (26) is not in the lexicon: must not become ₹100 ("sau") or anything else
    d = parse_transaction("Ramesh ko chhabbis sau rupaye udhaar", KNOWN)
    assert d.amount_paise is None
    assert "amount" in d.missing
    assert d.amount_candidates == []


@pytest.mark.parametrize("text", ["Ramesh ko lagbhag 500 udhaar", "Ramesh took about 500 rupees on credit"])
def test_approximate_amount_is_confirmed_not_saved(text):
    d = parse_transaction(text, KNOWN)
    assert d.amount_paise is None
    assert d.amount_candidates == [50000]


def test_approximate_amount_question(conn):
    r = interpret(conn, "Ramesh took about 500 rupees on credit")
    assert r["status"] == "needs_clarification"
    assert r["question"] == "Please confirm the exact amount. Was it ₹500?"


@pytest.mark.parametrize("text", ["Ramesh minus 500 rupees credit", "Ramesh -500 rupees credit",
                                  "Ramesh negative 500 udhaar"])
def test_negative_amounts_are_rejected(text):
    d = parse_transaction(text, KNOWN)
    assert d.amount_paise is None
    assert "amount" in d.missing
    assert any("negative" in n for n in d.notes)


# ---------------------------------------------------------- B. direction --

@pytest.mark.parametrize("text", [
    "I gave Ramesh 200 rupees",
    "I gave 200 rupees to Ramesh",
    "Ramesh ko 200 rupaye diya",
    "Ramesh ko 200 rupaye diya cash",
    "Ramesh ge 200 rupayi kotte",
    "Rameshge 200 kotte",
    "maine Ramesh ko 200 diye",
    "Ramesh ko 200 wapas diya",
])
def test_money_given_by_the_shop_is_never_a_repayment(text):
    d = parse_transaction(text, KNOWN)
    assert d.type is None and d.type_reason is None
    assert "type" in d.missing
    assert d.customer_name == "Ramesh"


@pytest.mark.parametrize("text", [
    "Ramesh ne 200 rupaye diya cash",
    "Ramesh paid 100 rupees in cash",
    "Ramesh 200 rupayi kottiddane cash",
    "Ramesh returned 200 rupees cash",
    "I received 200 rupees cash from Ramesh",
])
def test_money_from_the_customer_is_still_a_repayment(text):
    d = parse_transaction(text, KNOWN)
    assert d.type == "repayment" or d.type_reason == "payment"
    assert d.customer_name == "Ramesh"


@pytest.mark.parametrize("text", ["I gave Ramesh 500 on credit", "Ramesh ko 500 udhaar diya"])
def test_shop_giving_on_credit_is_udhaar(text):
    assert parse_transaction(text, KNOWN).type == "credit"


@pytest.mark.parametrize("text", [
    "Ramesh did not pay 500 rupees cash",
    "Ramesh hasn't paid 500 rupees",
    "Ramesh ne 500 nahi diya",
    "Ramesh 500 kottilla",
    "Ramesh took 500 on credit, not",
])
def test_negated_sentences_never_become_entries(text):
    d = parse_transaction(text, KNOWN)
    assert d.type is None
    assert "type" in d.missing


def test_two_entries_in_one_sentence_are_not_guessed():
    d = parse_transaction("Ramesh took 300 rupees on credit and paid 100 cash", KNOWN)
    assert d.type is None and d.amount_paise is None
    assert any("one at a time" in n for n in d.notes)


@pytest.mark.parametrize("text", [
    "I gave Ramesh 200 rupees", "Ramesh ko 200 rupaye diya cash", "Ramesh did not pay 500 rupees cash",
    "Ramesh minus 500 rupees credit", "Ramesh ek hazaar 200 rupees credit, not", "Ramesh Kumar took 100 rupees on credit",
])
def test_ambiguous_sentences_are_never_ready_to_save(conn, text):
    add(conn, type="credit", amount_paise=55000, customer_name="Ramesh")
    r = interpret(conn, text)
    assert r["kind"] == "transaction" and r["status"] == "needs_clarification"
    assert count(conn) == 1  # interpreting never writes


# ------------------------------------------------------ C. customer identity --

def test_translit_and_phonetic_keys():
    assert kannada_to_latin("ರಮೇಶ್") == "ramesh"
    assert kannada_to_latin("ಲಕ್ಷ್ಮಿ") == "lakshmi"
    for kn, en in [("ರಮೇಶ್", "Ramesh"), ("ಸುರೇಶ್", "Suresh"), ("ಲಕ್ಷ್ಮಿ", "Lakshmi"), ("ಅನಿಲ್", "Anil"),
                   ("ರಮೇಶ", "Ramesh")]:
        assert phonetic_key(kn) == phonetic_key(en)
    assert phonetic_key("ರಮೇಶ್") != phonetic_key("Suresh")


def test_kannada_name_matches_saved_latin_customer():
    d = parse_transaction("ರಮೇಶ್‌ಗೆ 500 ರೂಪಾಯಿ ಸಾಲ ಹಾಕು", KNOWN)
    assert (d.type, d.amount_paise, d.customer_name) == ("credit", 50000, "Ramesh")
    assert any("ರಮೇಶ್" in n and "Ramesh" in n for n in d.notes)  # shown, not silent


def test_kannada_repayment_matches_saved_customer():
    d = parse_transaction("ರಮೇಶ್ 200 ರೂಪಾಯಿ ಕೊಟ್ಟಿದ್ದಾನೆ ನಗದು", KNOWN)
    assert (d.type, d.method, d.amount_paise, d.customer_name) == ("repayment", "cash", 20000, "Ramesh")


def test_latin_name_matches_saved_kannada_customer():
    d = parse_transaction("Ramesh ge 100 udri", ["ರಮೇಶ್", "Suresh"])
    assert d.customer_name == "ರಮೇಶ್"


def test_new_kannada_name_is_kept():
    d = parse_transaction("ಪ್ರಿಯಾಗೆ 100 ರೂಪಾಯಿ ಉದ್ರಿ", KNOWN)
    assert d.customer_name == "ಪ್ರಿಯಾ"


def test_several_cross_script_matches_ask_which():
    d = parse_transaction("ರಮೇಶ್‌ಗೆ 500 ರೂಪಾಯಿ ಉದ್ರಿ", ["Ramesh", "Ramesha"])
    assert d.customer_name is None
    assert "customer" in d.missing
    assert set(d.name_candidates) == {"Ramesh", "Ramesha"}


def test_similar_latin_names_are_not_merged():
    d = parse_transaction("Rameshh took 100 rupees on credit", KNOWN)
    assert d.customer_name == "Rameshh"


def test_longer_spoken_name_asks_instead_of_charging_saved_customer():
    d = parse_transaction("Ramesh Kumar took 100 rupees on credit", KNOWN)
    assert d.customer_name is None
    assert d.name_candidates == ["Ramesh", "Ramesh Kumar"]
    assert "customer" in d.missing


def test_saved_full_name_still_matches_exactly():
    d = parse_transaction("Ramesh Kumar took 100 rupees on credit", KNOWN + ["Ramesh Kumar"])
    assert d.customer_name == "Ramesh Kumar"


def test_card_suggests_cross_script_customer(conn):
    add(conn, type="credit", amount_paise=55000, customer_name="Ramesh")
    similar = ledger.similar_customers(conn, "ರಮೇಶ್")
    assert [c["name"] for c in similar] == ["Ramesh"]


def test_kannada_balance_question(conn):
    add(conn, type="credit", amount_paise=55000, customer_name="Ramesh")
    r = interpret(conn, "ರಮೇಶ್ ಎಷ್ಟು ಬಾಕಿ ಇದೆ")
    assert r["intent"] == "customer_balance" and r["customer"]["balance_paise"] == 55000


def test_question_about_longer_name_asks_which(conn):
    add(conn, type="credit", amount_paise=55000, customer_name="Ramesh")
    r = interpret(conn, "How much does Ramesh Kumar owe me?")
    assert r["intent"] == "ambiguous_customer"
    assert "Ramesh Kumar" in r["text"]


# ------------------------------------------------------------- D. intent --

@pytest.mark.parametrize("text", [
    "Ivattu yaar yaar credit tagondiddare", "Who took credit today", "Did Ramesh pay",
    "How much did Ramesh pay today",
])
def test_questions_without_question_marks(text):
    assert looks_like_query(text)


def test_yaar_with_an_amount_is_still_an_entry():
    assert not looks_like_query("Yaar Ramesh ko 500 udhaar likho")


def _seed_day(conn):
    add(conn, type="credit", amount_paise=55000, customer_name="Ramesh",
        occurred_at=now_utc() - timedelta(days=3))
    add(conn, type="credit", amount_paise=10000, customer_name="Suresh",
        occurred_at=now_utc() - timedelta(days=1))
    add(conn, type="repayment", method="cash", amount_paise=30000, customer_name="Ramesh",
        occurred_at=now_utc() - timedelta(days=1))
    add(conn, type="credit", amount_paise=25000, customer_name="Ramesh")
    add(conn, type="credit", amount_paise=15000, customer_name="Anil")
    add(conn, type="repayment", method="cash", amount_paise=10000, customer_name="Ramesh")
    add(conn, type="repayment", method="upi", amount_paise=5000, customer_name="Ramesh")
    # A mistake: ₹999 when Ramesh owes ₹350. Saving more than is owed now needs an explicit yes.
    wrong = add(conn, type="repayment", method="cash", amount_paise=99900, customer_name="Ramesh",
                client_request_id="wrong-amount-999",
                advance_confirmation={"customer_name": "Ramesh", "amount_paise": 99900, "advance_paise": 64900,
                                      "client_request_id": "wrong-amount-999"})
    ledger.void_transaction(conn, wrong["id"], "wrong amount")


@pytest.mark.parametrize("text", ["Who took credit today?", "Who took credit today",
                                  "Ivattu yaar yaar credit tagondiddare", "Who did I give credit to today?"])
def test_who_took_credit_today_lists_todays_udhaar_only(conn, text):
    _seed_day(conn)
    before = count(conn)
    r = interpret(conn, text)
    assert r["kind"] == "answer" and r["intent"] == "credit_takers"
    assert r["total_paise"] == 40000  # Ramesh 250 + Anil 150 today; Suresh was yesterday
    assert "Ramesh ₹250" in r["text"] and "Anil ₹150" in r["text"] and "Suresh" not in r["text"]
    assert count(conn) == before  # a question never creates a transaction


def test_who_took_credit_when_nobody_did(conn):
    add(conn, type="credit", amount_paise=10000, customer_name="Suresh",
        occurred_at=now_utc() - timedelta(days=1))
    r = interpret(conn, "Who took credit today?")
    assert r["intent"] == "credit_takers" and r["text"] == "Nobody took udhaar today."


def test_who_owes_is_unchanged(conn):
    _seed_day(conn)
    assert interpret(conn, "Who still owes me money?")["intent"] == "debtors"


@pytest.mark.parametrize("text", ["How much did Ramesh pay today?", "How much did Ramesh pay today"])
def test_how_much_did_customer_pay_today(conn, text):
    _seed_day(conn)
    r = interpret(conn, text)
    assert r["intent"] == "customer_payments"
    assert r["total_paise"] == 15000  # 100 cash + 50 UPI; yesterday's and the cancelled one excluded
    assert r["text"].startswith("Ramesh paid you ₹150 today (₹100 cash and ₹50 UPI).")
    assert "Ramesh owes you ₹350." in r["text"]


def test_did_customer_pay_when_nothing_recorded(conn):
    _seed_day(conn)
    r = interpret(conn, "Did Suresh pay?")
    assert r["intent"] == "customer_payments" and r["total_paise"] == 0
    assert r["text"] == "No payment from Suresh was recorded today. Suresh owes you ₹100."


def test_customer_payments_for_another_period(conn):
    _seed_day(conn)
    r = interpret(conn, "How much did Ramesh pay yesterday?")
    assert r["total_paise"] == 30000


def test_customer_credit_this_week(conn):
    _seed_day(conn)
    r = interpret(conn, "How much credit did Ramesh take this week?")
    assert r["intent"] == "customer_credit" and r["total_paise"] == 80000


def test_balance_question_is_unchanged(conn):
    _seed_day(conn)
    r = interpret(conn, "How much does Ramesh owe me?")
    assert r["intent"] == "customer_balance" and r["customer"]["balance_paise"] == 35000


# -------------------------------------------------------- E. repeated entries --

def _draft(**kw):
    base = dict(type="credit", amount_paise=25000, customer_name="Ramesh")
    base.update(kw)
    return TxnInput(**base)


def test_repeat_within_minutes_is_flagged(conn):
    first = add(conn, type="credit", amount_paise=25000, customer_name="Ramesh")
    p = ledger.preview(conn, _draft())
    assert p["possible_duplicate"]["id"] == first["id"]
    assert p["warnings"][0].startswith("This looks like a repeat: the same ₹250 udhaar for Ramesh was saved")


@pytest.mark.parametrize("change", [
    {"amount_paise": 30000}, {"customer_name": "Suresh"}, {"type": "repayment", "method": "cash"},
])
def test_different_entries_are_not_flagged(conn, change):
    add(conn, type="credit", amount_paise=25000, customer_name="Ramesh")
    add(conn, type="credit", amount_paise=1000, customer_name="Suresh")
    assert ledger.preview(conn, _draft(**change))["possible_duplicate"] is None


def test_cancelled_old_and_sample_entries_are_not_flagged(conn):
    t = add(conn, type="credit", amount_paise=25000, customer_name="Ramesh")
    ledger.void_transaction(conn, t["id"], "mistake")
    assert ledger.preview(conn, _draft())["possible_duplicate"] is None

    old = add(conn, type="credit", amount_paise=25000, customer_name="Ramesh")
    conn.execute("UPDATE transactions SET created_at = ? WHERE id = ?",
                 (to_ts(now_utc() - timedelta(minutes=16)), old["id"]))
    assert ledger.preview(conn, _draft())["possible_duplicate"] is None

    add(conn, type="credit", amount_paise=7000, customer_name="Ramesh", source="sample", is_sample=True)
    assert ledger.preview(conn, _draft(amount_paise=7000))["possible_duplicate"] is None


def test_walk_in_sale_repeat_is_flagged(conn):
    add(conn, type="sale", method="upi", amount_paise=6400)
    p = ledger.preview(conn, TxnInput(type="sale", method="upi", amount_paise=6400))
    assert p["possible_duplicate"] is not None


def test_spoken_repeat_warns_but_still_saves(client):
    say = "Ramesh took 250 rupees on credit"
    body = {"type": "credit", "amount_paise": 25000, "customer_name": "Ramesh", "allow_new_customer": True}
    r = client.post("/api/transactions", json={**body, "client_request_id": rid()})
    assert r.status_code == 201
    again = client.post("/api/interpret", json={"text": say}).json()
    assert again["status"] == "ready"
    assert again["draft"]["possible_duplicate"]["id"] == r.json()["transaction"]["id"]
    assert "looks like a repeat" in again["draft"]["warnings"][0]
    # Not blocked: a deliberate second entry with its own request id is saved.
    r2 = client.post("/api/transactions", json={**body, "client_request_id": rid()})
    assert r2.status_code == 201 and r2.json()["customer_balance_paise"] == 50000

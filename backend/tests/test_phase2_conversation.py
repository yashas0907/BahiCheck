"""Phase 2: spoken answers to a pending confirmation card, and voice commands.

The reply endpoint must resolve the waiting card, never start a new entry, never write.
"""
import pytest

from app import ledger
from app.assistant import interpret
from app.conversation import classify_command, interpret_reply
from app.ledger import TxnInput

from .conftest import rid


def add(conn, **kw):
    kw.setdefault("client_request_id", rid())
    kw.setdefault("allow_new_customer", True)
    return ledger.create_transaction(conn, TxnInput(**kw))[0]


def count(conn) -> int:
    return conn.execute("SELECT COUNT(*) AS n FROM transactions").fetchone()["n"]


@pytest.fixture
def shop(conn):
    add(conn, type="credit", amount_paise=55000, customer_name="Ramesh")
    add(conn, type="credit", amount_paise=45000, customer_name="Suresh")
    return conn


def pending_from(result: dict) -> dict:
    """What the browser sends back: the card's fields plus the open question."""
    d = result["draft"]
    return {**{k: d[k] for k in ("type", "method", "amount_paise", "customer_name", "description",
                                 "occurred_at")},
            "missing": result["missing"], "name_candidates": result["name_candidates"],
            "amount_candidates": result["amount_candidates"], "question": result["question"],
            "transcript": result["transcript"]}


def ask(conn, sentence: str) -> dict:
    r = interpret(conn, sentence)
    assert r["kind"] == "transaction"
    return pending_from(r)


# ---------------------------------------------------------------- commands --

@pytest.mark.parametrize("text", ["yes", "Yes.", "yes please save it", "haan", "haan ji", "theek hai",
                                  "haudu", "houdu", "sari", "ok", "confirm", "ಹೌದು", "ಸರಿ", "हाँ"])
def test_yes_words(text):
    assert classify_command(text) == "confirm"


@pytest.mark.parametrize("text", ["no", "No!", "cancel", "cancel it", "nahi", "beda", "beda bidi", "ಬೇಡ",
                                  "don't save", "no no", "yes no"])
def test_cancel_words(text):
    assert classify_command(text) == "cancel"  # any "no" beats a "yes"


@pytest.mark.parametrize("text", ["undo", "Undo last entry", "undo that", "cancel last entry",
                                  "delete the last entry"])
def test_undo_words(text):
    assert classify_command(text) == "undo"


@pytest.mark.parametrize("text", ["Ramesh took 250 rupees on credit", "yes Ramesh 500", "how much",
                                  "cash", ""])
def test_not_a_bare_command(text):
    assert classify_command(text) is None


@pytest.mark.parametrize("text,command", [("yes", "confirm"), ("cancel", "cancel"), ("undo last entry", "undo"),
                                          ("cash", "answer"), ("by UPI", "answer"), ("GPay", "answer")])
def test_commands_with_nothing_pending_never_create_a_draft(shop, text, command):
    r = interpret(shop, text)
    assert r["kind"] == "command" and r["command"] == command
    assert count(shop) == 2


# ------------------------------------------------------- answers to a card --

@pytest.mark.parametrize("answer,method", [("UPI", "upi"), ("cash", "cash"), ("by GPay", "upi"),
                                          ("PhonePe", "upi"), ("nagadu", "cash"), ("ನಗದು", "cash"),
                                          ("paid by UPI", "upi"), ("cash mein", "cash")])
def test_cash_or_upi_answer(shop, answer, method):
    pending = ask(shop, "Suresh paid 200 rupees")
    assert pending["missing"] == ["method"]
    r = interpret_reply(shop, answer, pending)
    assert r["action"] == "update"
    res = r["result"]
    assert res["status"] == "ready"
    d = res["draft"]
    # the original entry is kept: same customer, amount and type
    assert (d["type"], d["method"], d["amount_paise"], d["customer_name"]) == ("repayment", method, 20000, "Suresh")
    assert d["new_balance_paise"] == 25000
    assert res["transcript"] == "Suresh paid 200 rupees"
    assert count(shop) == 2  # answering never saves


def test_paid_by_upi_keeps_a_sale_a_sale(shop):
    pending = ask(shop, "Sold biscuits for 50 rupees")
    r = interpret_reply(shop, "paid by UPI", pending)
    assert r["result"]["draft"]["type"] == "sale" and r["result"]["draft"]["method"] == "upi"


@pytest.mark.parametrize("answer,name", [("Ramesh", "Ramesh"), ("Ramesh Kumar", "Ramesh Kumar"),
                                         ("the first one, Ramesh", "Ramesh")])
def test_customer_answer(shop, answer, name):
    pending = ask(shop, "Ramesh Kumar took 100 rupees on credit")
    assert pending["missing"] == ["customer"]
    r = interpret_reply(shop, answer, pending)
    d = r["result"]["draft"]
    assert d["customer_name"] == name and d["amount_paise"] == 10000 and d["type"] == "credit"
    assert r["result"]["status"] == "ready"
    assert d["is_new_customer"] is (name == "Ramesh Kumar")


def test_new_customer_name_answer(shop):
    pending = ask(shop, "250 rupees udhaar")
    assert "customer" in pending["missing"]
    r = interpret_reply(shop, "Priya", pending)
    d = r["result"]["draft"]
    assert d["customer_name"] == "Priya" and d["is_new_customer"] is True


def test_kannada_name_answer_matches_saved_customer(shop):
    pending = ask(shop, "250 rupees udhaar")
    r = interpret_reply(shop, "ರಮೇಶ್", pending)
    assert r["result"]["draft"]["customer_name"] == "Ramesh"
    assert any("ರಮೇಶ್" in n for n in r["result"]["notes"])


@pytest.mark.parametrize("answer,paise", [("300", 30000), ("300 rupees", 30000), ("teen sau", 30000),
                                          ("ainooru", 50000), ("₹1,200", 120000), ("it was 250", 25000)])
def test_amount_answer(shop, answer, paise):
    pending = ask(shop, "Ramesh took groceries on credit")
    assert pending["missing"] == ["amount"]
    r = interpret_reply(shop, answer, pending)
    d = r["result"]["draft"]
    assert (d["amount_paise"], d["customer_name"], d["type"]) == (paise, "Ramesh", "credit")
    assert r["result"]["status"] == "ready"


def test_choose_between_two_heard_amounts(shop):
    pending = ask(shop, "Ramesh repaid 250 or 300 rupees cash")
    assert pending["amount_candidates"] == [25000, 30000]
    r = interpret_reply(shop, "300", pending)
    assert r["result"]["draft"]["amount_paise"] == 30000


def test_type_answer(shop):
    pending = ask(shop, "I gave Ramesh 200 rupees")
    assert pending["missing"] == ["type"]
    r = interpret_reply(shop, "udhaar", pending)
    d = r["result"]["draft"]
    assert (d["type"], d["amount_paise"], d["customer_name"]) == ("credit", 20000, "Ramesh")
    assert d["new_balance_paise"] == 75000


def test_one_answer_after_another(shop):
    pending = ask(shop, "Ramesh returned money")  # needs amount and method
    assert pending["missing"] == ["amount", "method"]
    r1 = interpret_reply(shop, "200", pending)
    assert r1["result"]["missing"] == ["method"] and r1["result"]["question"] == "Was it paid by cash or UPI?"
    r2 = interpret_reply(shop, "UPI", pending_from(r1["result"]))
    d = r2["result"]["draft"]
    assert r2["result"]["status"] == "ready"
    assert (d["type"], d["method"], d["amount_paise"], d["customer_name"]) == ("repayment", "upi", 20000, "Ramesh")


def test_yes_with_a_detail_updates_but_does_not_confirm(shop):
    pending = ask(shop, "Suresh paid 200 rupees")
    r = interpret_reply(shop, "yes, cash", pending)
    assert r["action"] == "update"


@pytest.mark.parametrize("answer,action", [("yes", "confirm"), ("haudu", "confirm"), ("haan", "confirm"),
                                           ("no", "cancel"), ("beda", "cancel"), ("cancel", "cancel"),
                                           ("undo last entry", "undo")])
def test_confirmation_answers(shop, answer, action):
    pending = ask(shop, "Ramesh took 250 rupees on credit")
    r = interpret_reply(shop, answer, pending)
    assert r == {"kind": "reply", "action": action}
    assert count(shop) == 2


# ------------------------------------------------ unexpected / unsafe answers --

@pytest.mark.parametrize("answer,phrase", [
    ("banana", "didn't understand"),
    ("cash and UPI", "both cash and UPI"),
    ("250 or 300", "more than one amount"),
    ("minus 300", "negative"),
    ("about 300", "exact amount"),
    ("How much does Ramesh owe me?", "finish this entry first"),
])
def test_unexpected_answers_keep_the_card(shop, answer, phrase):
    pending = ask(shop, "Suresh paid 200 rupees")
    r = interpret_reply(shop, answer, pending)
    assert r["action"] == "unclear"
    assert phrase in r["text"]
    assert r["text"].endswith(pending["question"])  # the open question is asked again
    assert count(shop) == 2


def test_a_new_entry_spoken_during_a_follow_up_is_not_a_new_transaction(shop):
    pending = ask(shop, "Suresh paid 200 rupees")
    r = interpret_reply(shop, "Ramesh took 900 rupees on credit", pending)
    assert r["action"] == "unclear" and "different entry" in r["text"]
    assert count(shop) == 2


def test_cash_for_an_udhaar_card_is_questioned(shop):
    pending = ask(shop, "Ramesh took 250 rupees on credit")
    r = interpret_reply(shop, "cash", pending)
    assert r["action"] == "unclear" and "udhaar" in r["text"]


def test_correcting_one_detail_is_allowed(shop):
    pending = ask(shop, "Ramesh took 250 rupees on credit")
    r = interpret_reply(shop, "no, 300", pending)
    assert r["action"] == "update" and r["result"]["draft"]["amount_paise"] == 30000


def test_empty_answer(shop):
    pending = ask(shop, "Suresh paid 200 rupees")
    assert interpret_reply(shop, "  ", pending)["action"] == "unclear"


# ---------------------------------------------------------------- HTTP --

def test_reply_endpoint_round_trip_never_writes(client):
    client.post("/api/transactions", json={"type": "credit", "amount_paise": 45000, "customer_name": "Suresh",
                                           "allow_new_customer": True, "client_request_id": rid()})
    card = client.post("/api/interpret", json={"text": "Suresh paid 200 rupees"}).json()
    r = client.post("/api/interpret/reply", json={"text": "UPI", "pending": pending_from(card)}).json()
    assert r["action"] == "update" and r["result"]["status"] == "ready"
    r = client.post("/api/interpret/reply", json={"text": "haudu", "pending": pending_from(r["result"])}).json()
    assert r["action"] == "confirm"
    assert len(client.get("/api/transactions").json()["transactions"]) == 1


def test_reply_endpoint_rejects_a_negative_pending_amount(client):
    r = client.post("/api/interpret/reply", json={"text": "yes", "pending": {"amount_paise": -100}})
    assert r.status_code == 422

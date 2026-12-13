"""Full settlement by voice: "Lakshmi cleared her balance" uses the balance in the khata, asks before
saving, and never turns an unknown or already clear customer into an entry."""
import pytest

from app import ledger
from app.assistant import interpret
from app.conversation import interpret_reply

from .conftest import rid
from .test_financial_safety import owed, rows
from .test_phase2_conversation import add, pending_from


@pytest.fixture
def khata(client, conn):
    """Lakshmi owes 700, Ramesh 550, Anil nothing."""
    add(conn, type="credit", amount_paise=120000, customer_name="Lakshmi")
    add(conn, type="repayment", method="cash", amount_paise=50000, customer_name="Lakshmi")
    add(conn, type="credit", amount_paise=55000, customer_name="Ramesh")
    add(conn, type="credit", amount_paise=10000, customer_name="Anil")
    add(conn, type="repayment", method="cash", amount_paise=10000, customer_name="Anil")
    return client


FULL = [
    "Lakshmi cleared her balance", "Lakshmi has cleared her debt", "Lakshmi settled her account",
    "Lakshmi cleared all her dues", "Lakshmi paid off her udhaar", "Lakshmi paid in full",
    "Lakshmi paid everything", "Lakshmi paid the full amount", "Lakshmi clear her balance", "Lakshmi repaid the entire balance",
    "Received full payment from Lakshmi", "Lakshmi settled up", "Lakshmi paid all her outstanding",
    "Lakshmi ne pura paisa de diya", "Lakshmi ne poora udhaar chuka diya", "Lakshmi ne sab chuka diya",
    "Lakshmi ka hisaab clear ho gaya", "Lakshmi ka khata saaf ho gaya", "Lakshmi ne saara baaki chukaya",
    "Lakshmi ella kottidare", "Lakshmi ella kottaru", "Lakshmi poorti haNa kottidare",
    "Lakshmi ella saala teerisidaru", "Lakshmi ella clear maadidaru", "Lakshmi lekka chukta aaytu",
    "ಲಕ್ಷ್ಮಿ ಎಲ್ಲಾ ಕೊಟ್ಟಿದ್ದಾರೆ", "ಲಕ್ಷ್ಮಿ ಪೂರ್ತಿ ಹಣ ಕೊಟ್ಟರು", "ಲಕ್ಷ್ಮಿ ಎಲ್ಲಾ ಸಾಲ ತೀರಿಸಿದರು",
]


@pytest.mark.parametrize("text", FULL)
def test_the_real_balance_is_used_and_the_method_is_asked(khata, conn, db_file, text):
    before = rows(db_file)
    r = interpret(conn, text)
    assert r["kind"] == "transaction", r
    d = r["draft"]
    assert (d["type"], d["customer_name"], d["amount_paise"], d["method"]) == ("repayment", "Lakshmi", 70000, None)
    assert r["missing"] == ["method"]
    assert r["question"] == "Lakshmi owes ₹700. Did Lakshmi repay the full ₹700, by cash or UPI?"
    assert rows(db_file) == before


@pytest.mark.parametrize("text,method", [
    ("Lakshmi cleared her balance in cash", "cash"), ("Lakshmi cleared her balance by UPI", "upi"),
    ("Lakshmi ne pura paisa cash diya", "cash"), ("Lakshmi ella phonepe kottidare", "upi"),
])
def test_with_the_method_said_only_the_yes_is_left(khata, conn, text, method):
    r = interpret(conn, text)
    d = r["draft"]
    assert r["status"] == "ready" and d["method"] == method
    assert (d["amount_paise"], d["current_balance_paise"], d["new_balance_paise"], d["warnings"]) == (70000, 70000, 0, [])


def save_body(r, **kw):
    d = r["draft"]
    return {"type": d["type"], "method": d["method"], "amount_paise": d["amount_paise"], "customer_name": d["customer_name"],
            "expected_balance_paise": d["current_balance_paise"], "client_request_id": rid(), "source": "voice", **kw}


def test_spoken_settlement_saved_once(khata, conn, db_file):
    n = len(rows(db_file))
    card = interpret(conn, "Lakshmi cleared her balance")
    r = interpret_reply(conn, "UPI", pending_from(card))["result"]
    assert r["status"] == "ready" and interpret_reply(conn, "yes", pending_from(r))["action"] == "confirm"
    assert len(rows(db_file)) == n  # nothing yet
    body = save_body(r)
    assert [khata.post("/api/transactions", json=body).status_code for _ in range(2)] == [201, 200]
    assert len(rows(db_file)) == n + 1 and owed(conn, "Lakshmi") == 0
    last = rows(db_file)[-2]
    assert (last["type"], last["method"], last["amount_paise"]) == ("repayment", "upi", 70000)


def test_settlement_is_refused_when_the_balance_moved(khata, conn, db_file):
    r = interpret(conn, "Lakshmi cleared her balance in cash")
    add(conn, type="credit", amount_paise=5000, customer_name="Lakshmi")
    before = rows(db_file)
    res = khata.post("/api/transactions", json=save_body(r))
    assert res.status_code == 409 and res.json()["balance_paise"] == 75000
    assert rows(db_file) == before


@pytest.mark.parametrize("text,reply", [
    ("Kiran cleared his debt", "Kiran is not in your khata, so there is no balance to clear. Nothing was recorded."),
    ("Kiran ne pura paisa de diya", "Kiran is not in your khata, so there is no balance to clear. Nothing was recorded."),
    ("Anil cleared his balance in cash", "Anil owes nothing right now, so there is no balance to clear. Nothing was recorded."),
])
def test_unknown_or_clear_customer_gets_an_answer_and_no_card(khata, conn, db_file, text, reply):
    before = rows(db_file)
    r = interpret(conn, text)
    assert r["kind"] == "answer" and r["text"] == reply
    assert rows(db_file) == before


def test_a_customer_in_advance_is_not_settled(khata, conn):
    add(conn, type="repayment", method="cash", amount_paise=5000, customer_name="Anil", client_request_id="adv-anil-1",
        advance_confirmation={"customer_name": "Anil", "amount_paise": 5000, "advance_paise": 5000, "client_request_id": "adv-anil-1"})
    assert "owes nothing" in interpret(conn, "Anil cleared his balance")["text"]


@pytest.mark.parametrize("text", ["She cleared her debt", "Everyone cleared their debt", "Paid in full by cash",
                                  "Lakshmi and Ramesh cleared their dues", "Sab ne pura hisaab clear kar diya"])
def test_no_single_customer_is_asked_never_guessed(khata, conn, db_file, text):
    before = rows(db_file)
    r = interpret(conn, text)
    assert "customer" in r["missing"] and r["draft"]["customer_name"] is None and r["draft"]["amount_paise"] is None
    assert r["question"] == "Which customer cleared the full balance? Please say one name."
    assert rows(db_file) == before


def test_the_name_given_later_uses_that_customers_balance(khata, conn, db_file):
    card = pending_from(interpret(conn, "She cleared her debt"))
    r = interpret_reply(conn, "Ramesh", card)["result"]
    assert r["draft"]["amount_paise"] == 55000
    assert r["question"] == "Ramesh owes ₹550. Did Ramesh repay the full ₹550, by cash or UPI?"
    before = rows(db_file)
    for name, why in (("Kiran", "not in your khata"), ("Anil", "owes nothing")):
        x = interpret_reply(conn, name, card)  # the card stays as it was: no customer, no amount
        assert x["action"] == "unclear" and why in x["text"] and "Which customer" in x["text"]
    assert rows(db_file) == before


def test_a_same_sounding_name_is_offered_and_a_yes_takes_it(khata, conn, db_file):
    before = rows(db_file)
    r = interpret(conn, "Laxmi cleared her balance in cash")
    assert r["question"] == "Laxmi is not in your khata. Did you mean Lakshmi, who owes ₹700?"
    assert r["name_candidates"] == ["Lakshmi"] and r["draft"]["customer_name"] is None
    for answer in ("yes", "Lakshmi"):
        d = interpret_reply(conn, answer, pending_from(r))["result"]["draft"]
        assert (d["customer_name"], d["amount_paise"], d["new_balance_paise"]) == ("Lakshmi", 70000, 0)
    assert interpret_reply(conn, "no", pending_from(r))["action"] == "cancel"
    assert rows(db_file) == before


@pytest.mark.parametrize("text,type_", [("Ramesh ne 200 udhaar chuka diya", "repayment"),
                                        ("Ramesh 200 udhaar le chuka hai", "credit")])
def test_chuka_diya_is_money_back_but_le_chuka_is_udhaar(khata, conn, text, type_):
    assert interpret(conn, text)["draft"]["type"] == type_


def test_correcting_the_name_takes_the_other_balance(khata, conn):
    card = pending_from(interpret(conn, "Ramesh cleared his balance in cash"))
    d = interpret_reply(conn, "it was Lakshmi", card)["result"]["draft"]
    assert (d["customer_name"], d["amount_paise"], d["new_balance_paise"]) == ("Lakshmi", 70000, 0)
    assert interpret_reply(conn, "it was Anil", card)["action"] == "unclear"


def test_a_spoken_amount_replaces_the_full_balance(khata, conn):
    card = pending_from(interpret(conn, "Lakshmi cleared her balance"))
    r = interpret_reply(conn, "300 cash", card)
    assert r["action"] == "update" and r["result"]["draft"]["amount_paise"] == 30000
    assert r["result"]["draft"]["new_balance_paise"] == 40000


@pytest.mark.parametrize("word", ["no", "cancel", "nahi", "beda"])
def test_cancel_writes_nothing(khata, conn, db_file, word):
    before = rows(db_file)
    assert interpret_reply(conn, word, pending_from(interpret(conn, "Lakshmi cleared her balance")))["action"] == "cancel"
    assert rows(db_file) == before


@pytest.mark.parametrize("text", [
    "Lakshmi paid half", "Lakshmi cleared half her balance", "Lakshmi cleared some of her dues",
    "Lakshmi cleared last month's balance", "Lakshmi ne thoda paisa diya", "Lakshmi swalpa kottidare",
    "Lakshmi almost cleared her balance",                                                   # partial
    "Lakshmi has not cleared her balance", "Lakshmi ne pura paisa nahi diya", "Lakshmi ella kottilla",  # not paid
    "Lakshmi will clear her balance tomorrow", "Lakshmi pura paisa kal dega",              # a promise
    "Did Lakshmi clear her balance?", "Has Lakshmi cleared her balance", "Who cleared their balance today",
    "Is Lakshmi's account settled", "What is Lakshmi's balance", "Lakshmi ka pura hisaab batao",  # questions
    "Lakshmi ko pura paisa diya", "I paid Lakshmi in full", "Lakshmi ge ella kotte",        # the shop paid
    "Lakshmi took everything on credit", "Lakshmi paid for all the groceries",              # goods
    "Lakshmi's cheque cleared", "Clear Lakshmi's balance", "Lakshmi cleared 200 in cash",
])
def test_anything_else_never_becomes_the_full_balance(khata, conn, db_file, text):
    before = rows(db_file)
    r = interpret(conn, text)
    assert (r.get("draft") or {}).get("amount_paise") != 70000, r
    assert rows(db_file) == before


def test_partial_with_no_amount_asks_how_much(khata, conn):
    r = interpret(conn, "Lakshmi cleared half her balance")
    assert r["kind"] == "transaction" and r["missing"] == ["amount", "method"]


def test_names_that_sound_like_full_are_still_names(khata, conn):
    add(conn, type="credit", amount_paise=9000, customer_name="Ella")
    r = interpret(conn, "Ella paid by cash")
    assert r["draft"]["customer_name"] == "Ella" and r["draft"]["amount_paise"] is None
    assert interpret(conn, "Ella cleared her balance in cash")["draft"]["amount_paise"] == 9000


def test_yesterday_is_kept(khata, conn):
    r = interpret(conn, "Lakshmi cleared her balance in cash yesterday")
    assert r["draft"]["amount_paise"] == 70000 and r["draft"]["occurred_at"]

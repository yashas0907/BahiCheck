"""Customer lifecycle: new customers, customer-only creation, unknown payers, balance checks.

Rules: never invent a balance, never save money against an unknown customer without an explicit
choice, never duplicate or merge customers, and adding a customer never writes a transaction.
"""
import pytest

from app import ledger
from app.assistant import interpret
from app.conversation import interpret_reply

from .conftest import rid
from .test_phase2_conversation import add, ask, count, pending_from


@pytest.fixture
def shop(conn):
    add(conn, type="credit", amount_paise=55000, customer_name="Ramesh")
    add(conn, type="credit", amount_paise=25000, customer_name="Suresh")
    add(conn, type="credit", amount_paise=10000, customer_name="Anil")
    add(conn, type="repayment", method="cash", amount_paise=10000, customer_name="Anil")  # owes 0
    add(conn, type="credit", amount_paise=70000, customer_name="Lakshmi")
    return conn


def customers(conn) -> list[str]:
    return [c["name"] for c in ledger.all_customers(conn)]


# --------------------------------------------- A. new customer takes credit --

def test_new_customer_credit_is_one_customer_and_one_entry(client):
    r = client.post("/api/interpret", json={"text": "Add 500 rupees udhaar for Ravi"}).json()
    assert r["status"] == "ready" and r["draft"]["is_new_customer"]
    assert (r["draft"]["type"], r["draft"]["amount_paise"], r["draft"]["customer_name"]) == ("credit", 50000, "Ravi")
    assert any("new customer will be added" in w for w in r["draft"]["warnings"])
    assert client.get("/api/customers").json()["customers"] == []  # nothing saved yet
    body = {"type": "credit", "amount_paise": 50000, "customer_name": "Ravi", "source": "voice",
            "client_request_id": rid(), "allow_new_customer": True}
    assert client.post("/api/transactions", json=body).status_code == 201
    assert client.post("/api/transactions", json=body).status_code == 200  # repeated yes: same entry
    cs = client.get("/api/customers").json()["customers"]
    assert [(c["name"], c["balance_paise"], c["entries"]) for c in cs] == [("Ravi", 50000, 1)]


def test_new_customer_is_never_created_without_explicit_permission(client):
    body = {"type": "credit", "amount_paise": 50000, "customer_name": "Ravi", "client_request_id": rid()}
    res = client.post("/api/transactions", json=body)
    assert res.status_code == 404 and res.json()["error"] == "customer_not_found"
    assert client.get("/api/customers").json()["customers"] == []


# ------------------------------------------- B. a customer without money --

@pytest.mark.parametrize("text,name", [
    ("Add a new customer named Ravi", "Ravi"),
    ("Create customer Kiran", "Kiran"),
    ("add customer Ravi Kumar", "Ravi Kumar"),
    ("naya customer Ravi jodo", "Ravi"),
    ("Ravi ko naya customer bana do", "Ravi"),
    ("hosa grahaka Ravi serisi", "Ravi"),
    ("ಹೊಸ ಗ್ರಾಹಕ ರವಿ ಸೇರಿಸಿ", "ರವಿ"),
    ("ರವಿಯನ್ನು ಹೊಸ ಗ್ರಾಹಕರಾಗಿ ಸೇರಿಸಿ", "ರವಿ"),
    ("open a khata for Ravi", "Ravi"),
])
def test_add_customer_command_asks_first(shop, text, name):
    before = count(shop)
    r = interpret(shop, text)
    assert r["kind"] == "customer" and r["customer_name"] == name
    assert "No money will be recorded" in r["question"] or "different customer" in r["question"]
    assert count(shop) == before and name not in customers(shop)  # nothing written by asking


def test_adding_a_customer_writes_no_transaction(client):
    n_before = len(client.get("/api/transactions").json()["transactions"])
    res = client.post("/api/customers", json={"name": "ravi"})
    assert res.status_code == 201 and res.json()["customer"]["name"] == "Ravi"
    assert len(client.get("/api/transactions").json()["transactions"]) == n_before
    c = client.get("/api/customers").json()
    assert [(x["name"], x["balance_paise"], x["entries"]) for x in c["customers"]] == [("Ravi", 0, 0)]
    assert c["total_outstanding_paise"] == 0
    detail = client.get(f"/api/customers/{res.json()['customer']['id']}").json()
    assert detail["entries"] == [] and detail["customer"]["balance_paise"] == 0


@pytest.mark.parametrize("again", ["Ravi", "RAVI", " ravi "])
def test_duplicate_customer_is_never_created(client, again):
    assert client.post("/api/customers", json={"name": "Ravi"}).status_code == 201
    res = client.post("/api/customers", json={"name": again})
    assert res.status_code == 409 and res.json()["error"] == "customer_exists"
    assert res.json()["customer"]["name"] == "Ravi"
    assert len(client.get("/api/customers").json()["customers"]) == 1


def test_add_existing_customer_by_voice_says_so(shop):
    r = interpret(shop, "Create customer Suresh")
    assert r["kind"] == "answer" and r["text"].startswith("Suresh is already in your khata")
    assert "owes you ₹250" in r["text"]


@pytest.mark.parametrize("text,existing", [("Add new customer Rmesh", "Ramesh"),
                                           ("Add new customer Laxmi", "Lakshmi"),
                                           ("add customer Ramesh Kumar", "Ramesh"),
                                           ("add new customer ರಮೇಶ್", "Ramesh")])
def test_look_alike_names_are_asked_about_not_merged(shop, text, existing):
    r = interpret(shop, text)
    assert r["kind"] == "customer" and existing in [c["name"] for c in r["similar_customers"]]
    assert r["question"].startswith(f"You already have {existing}")


def test_unrelated_names_are_not_suggested(shop):
    r = interpret(shop, "Add new customer Rmesh")
    assert [c["name"] for c in r["similar_customers"]] == ["Ramesh"]  # not Suresh


@pytest.mark.parametrize("text", ["add new customer", "add customers Ravi and Kiran"])
def test_add_customer_needs_exactly_one_name(shop, text):
    assert interpret(shop, text)["kind"] == "not_understood"


def test_customer_card_replies(shop):
    p = {"kind": "customer", "customer_name": "Ravi", "question": "Add Ravi as a new customer?"}
    assert interpret_reply(shop, "haudu", p)["action"] == "confirm"
    assert interpret_reply(shop, "ಬೇಡ", p)["action"] == "cancel"
    assert interpret_reply(shop, "undo", p)["action"] == "undo"
    r = interpret_reply(shop, "500 rupees", p)  # an amount is not an answer here
    assert r["action"] == "unclear" and "yes" in r["text"]
    assert "Ravi" not in customers(shop)


def test_customer_card_reply_endpoint(client):
    p = {"kind": "customer", "customer_name": "Ravi", "question": "Add Ravi as a new customer?"}
    r = client.post("/api/interpret/reply", json={"text": "yes", "pending": p})
    assert r.status_code == 200 and r.json()["action"] == "confirm"


def test_customers_question(shop):
    r = interpret(shop, "who are my customers")
    assert r["kind"] == "answer" and r["text"] == "You have 4 customers: Anil, Lakshmi, Ramesh, Suresh."


# ----------------------------------------------- C. unknown customer pays --

@pytest.mark.parametrize("text", ["XYZ paid me 500 rupees", "Xyz returned 500 cash", "Kiran paid 300 by UPI",
                                  "Kiran ne 300 wapas diye cash"])
def test_unknown_payer_is_asked_never_saved_as_repayment(shop, text):
    before = count(shop)
    r = interpret(shop, text)
    assert r["status"] == "needs_clarification" and r["draft"]["type"] is None
    assert "is not in your khata yet" in r["question"]
    assert any("no udhaar to repay" in n for n in r["notes"])
    assert count(shop) == before


def test_unknown_payer_answered_sale_becomes_a_sale_card(shop):
    p = ask(shop, "Kiran paid 300 by UPI")
    r = interpret_reply(shop, "sale", p)
    d = r["result"]["draft"]
    assert r["action"] == "update" and r["result"]["status"] == "ready"
    assert (d["type"], d["method"], d["customer_name"], d["is_new_customer"]) == ("sale", "upi", "Kiran", True)
    assert d["new_balance_paise"] == 0  # a sale never puts money on a khata


def test_unknown_payer_answered_repayment_is_explicit_advance(shop):
    r = interpret_reply(shop, "repayment", ask(shop, "Kiran paid 300 by UPI"))
    d = r["result"]["draft"]
    assert d["type"] == "repayment" and d["new_balance_paise"] == -30000
    assert any("advance" in w for w in d["warnings"])


# ------------------------------------------ D. payments by known customers --

def test_valid_repayment_goes_straight_to_confirmation(shop):
    r = interpret(shop, "Suresh paid 200 by UPI")
    assert r["status"] == "ready" and r["draft"]["new_balance_paise"] == 5000


@pytest.mark.parametrize("text", ["Anil paid 100 cash", "Anil repaid 100 cash", "Anil ne 100 wapas diye cash"])
def test_zero_balance_payment_is_asked(shop, text):
    r = interpret(shop, text)
    assert r["status"] == "needs_clarification" and r["draft"]["type"] is None
    assert r["question"] == "Anil owes nothing right now. Was this a sale?"


@pytest.mark.parametrize("text", ["Suresh paid 500 by UPI", "Suresh repaid 500 cash",
                                  "ಸುರೇಶ್ 500 ರೂಪಾಯಿ ಕೊಟ್ರು"])
def test_payment_above_balance_asks_which_amount(shop, text):
    r = interpret(shop, text)
    assert r["status"] == "needs_clarification" and "amount" in r["missing"]
    assert r["amount_candidates"] == [50000, 25000]
    assert r["question"] == "Suresh owes ₹250. Did Suresh pay ₹500 or ₹250?"


def test_overpayment_answer_keeps_the_context(shop):
    p = ask(shop, "Suresh paid 500 by UPI")
    r = interpret_reply(shop, "250", p)
    d = r["result"]["draft"]
    assert r["result"]["status"] == "ready"
    assert (d["type"], d["method"], d["customer_name"], d["amount_paise"], d["new_balance_paise"]) == \
        ("repayment", "upi", "Suresh", 25000, 0)
    r = interpret_reply(shop, "500 rupees", p)
    d = r["result"]["draft"]
    assert d["amount_paise"] == 50000 and d["new_balance_paise"] == -25000
    assert any("advance" in w for w in d["warnings"])


def test_balances_are_never_invented(shop):
    before = {c["name"]: c["balance_paise"] for c in ledger.customer_balances(shop)}
    for text in ["XYZ paid me 500 rupees", "Suresh paid 500 by UPI", "Anil paid 100 cash",
                 "Add a new customer named Ravi", "Add 500 rupees udhaar for Ravi"]:
        interpret(shop, text)
    assert {c["name"]: c["balance_paise"] for c in ledger.customer_balances(shop)} == before


# --------------------------------------------- E. similar names in entries --

def test_similar_name_in_an_entry_is_flagged_not_merged(shop):
    r = interpret(shop, "Laxmi took 100 on credit")
    d = r["draft"]
    assert d["customer_name"] == "Laxmi" and d["is_new_customer"]
    assert [c["name"] for c in d["similar_customers"]] == ["Lakshmi"]


def test_pending_context_survives_an_unclear_answer(shop):
    p = ask(shop, "Kiran paid 300 by UPI")
    r = interpret_reply(shop, "banana", p)
    assert r["action"] == "unclear" and "Kiran is not in your khata yet" in r["text"]
    assert pending_from(interpret(shop, "Kiran paid 300 by UPI"))["question"] == p["question"]


def test_overpayment_card_has_one_clear_note_not_three(shop):
    r = interpret(shop, "Suresh paid 500 by UPI")
    assert r["question"] == "Suresh owes ₹250. Did Suresh pay ₹500 or ₹250?"
    assert r["notes"] == ["If ₹500 is right, the extra ₹250 stays with you as an advance for Suresh."]


def test_inferred_repayment_still_explains_itself(shop):
    r = interpret(shop, "Suresh paid 200 by UPI")
    assert r["status"] == "ready" and any(n.startswith("Treated as a repayment because Suresh owes") for n in r["notes"])

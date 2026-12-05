"""The same person in two scripts (ರವಿ / Ravi) or two spellings (Laxmi / Lakshmi) is never added
twice by accident, and never merged. Adding one needs an explicit "different person" from the
shopkeeper, which the cards send only after showing the warning. Different names stay free."""
import pytest

from app import ledger
from app.assistant import interpret

from .conftest import rid


def names(client) -> list[str]:
    return sorted(c["name"] for c in client.get("/api/customers").json()["customers"])


@pytest.mark.parametrize("saved,new", [("Ravi", "ರವಿ"), ("ರವಿ", "Ravi"), ("Ravi", "Raavi"), ("Lakshmi", "Laxmi"),
                                       ("Lakshmi", "ಲಕ್ಷ್ಮಿ"), ("Shivakumar", "ಶಿವಕುಮಾರ್"), ("Manjunath", "ಮಂಜುನಾಥ")])
def test_same_sounding_customer_needs_confirmation(client, saved, new):
    assert client.post("/api/customers", json={"name": saved}).status_code == 201
    res = client.post("/api/customers", json={"name": new})
    assert res.status_code == 409 and res.json()["error"] == "similar_customer"
    assert [c["name"] for c in res.json()["similar_customers"]] == [saved]
    assert names(client) == [saved]  # nothing added, nothing merged
    ok = client.post("/api/customers", json={"name": new, "confirm_different": True})
    assert ok.status_code == 201 and names(client) == sorted([saved, new])


@pytest.mark.parametrize("new", ["Ravindra", "Kavi", "Ravi Shankar", "Ramesh", "ರಮೇಶ್", "Rani"])
def test_different_names_are_added_without_extra_questions(client, new):
    assert client.post("/api/customers", json={"name": "Ravi"}).status_code == 201
    assert client.post("/api/customers", json={"name": new}).status_code == 201


def test_entry_for_a_new_same_sounding_customer_needs_confirmation(client):
    client.post("/api/customers", json={"name": "Ravi"})
    body = {"type": "credit", "amount_paise": 10000, "customer_name": "ರವಿ", "client_request_id": rid(),
            "allow_new_customer": True}
    res = client.post("/api/transactions", json=body)
    assert res.status_code == 409 and res.json()["error"] == "similar_customer"
    assert client.get("/api/transactions").json()["transactions"] == [] and names(client) == ["Ravi"]
    ok = client.post("/api/transactions", json={**body, "confirm_different_customer": True})
    assert ok.status_code == 201 and names(client) == ["Ravi", "ರವಿ"]


def test_confirmation_flag_never_creates_a_customer_on_its_own(client):
    client.post("/api/customers", json={"name": "Ravi"})
    body = {"type": "credit", "amount_paise": 10000, "customer_name": "ರವಿ", "client_request_id": rid(),
            "confirm_different_customer": True}  # no allow_new_customer
    assert client.post("/api/transactions", json=body).status_code == 404
    assert names(client) == ["Ravi"]


@pytest.mark.parametrize("saved,said", [
    ("Ravi", "ರವಿಗೆ 100 ರೂಪಾಯಿ ಉದ್ರಿ ಹಾಕಿ"),     # Kannada script, -ge suffix
    ("Ravi", "ರವಿ 100 ರೂಪಾಯಿ ಸಾಲ"),
    ("ರವಿ", "Ravi took 100 on credit"),           # English
    ("ರವಿ", "Ravi ko 100 udhaar diya"),           # Hinglish
    ("ರವಿ", "ravi ge 100 udri haaku"),            # romanised Kannada
    ("Lakshmi", "ಲಕ್ಷ್ಮಿ ಗೆ 100 ಉದ್ರಿ"),
])
def test_cross_script_entry_uses_the_saved_customer_and_says_so(conn, saved, said):
    ledger.create_customer(conn, saved)
    r = interpret(conn, said)
    d = r["draft"]
    assert (d["customer_name"], d["is_new_customer"], d["amount_paise"], d["type"]) == (saved, False, 10000, "credit")
    assert any("matched it to your customer" in n for n in r["notes"])


def test_same_script_lookalike_is_a_warned_new_customer_not_a_merge(conn):
    ledger.create_customer(conn, "Lakshmi")
    d = interpret(conn, "Laxmi took 100 on credit")["draft"]
    assert d["customer_name"] == "Laxmi" and d["is_new_customer"]
    assert [c["name"] for c in d["similar_customers"]] == ["Lakshmi"]


@pytest.mark.parametrize("saved,said", [("Ravi", "add new customer ರವಿ"), ("ರವಿ", "add customer Ravi"),
                                        ("Ravi", "ಹೊಸ ಗ್ರಾಹಕ ರವಿ ಸೇರಿಸಿ")])
def test_add_customer_card_warns_about_the_other_script(conn, saved, said):
    ledger.create_customer(conn, saved)
    r = interpret(conn, said)
    assert r["kind"] == "customer" and [c["name"] for c in r["similar_customers"]] == [saved]
    assert r["question"].startswith(f"You already have {saved}")


def test_likely_same_person_is_listed_first_among_suggestions(conn):
    for n in ["Ravi", "Ravia", "Ravit", "Ravik"]:
        ledger.create_customer(conn, n, confirm_different=True)
    assert ledger.similar_customers(conn, "ರವಿ")[0]["name"] == "Ravi"

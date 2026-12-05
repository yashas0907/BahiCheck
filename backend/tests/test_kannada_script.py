"""Kannada mode: Chrome (kn-IN) writes every word in Kannada script.

Found in a real-microphone test: "Rameshaniಗೆ 500 ರೂಪಾಯಿ ಹಾಕು" asked "udhaar or repayment?"
(ಹಾಕು not known) and offered a NEW customer "Rameshani"; the spoken answer "udhaar" came back
as ಉದಾರ್ and was not understood.
"""
import pytest

from app.assistant import interpret
from app.conversation import classify_command, interpret_reply, is_method_only
from app.parser import KN_ALIAS, normalise
from app.queries import answer_query

from .test_phase2_conversation import add, ask, count


@pytest.fixture
def shop(conn):
    add(conn, type="credit", amount_paise=55000, customer_name="Ramesh")
    add(conn, type="credit", amount_paise=25000, customer_name="Suresh")
    return conn


def ready(r: dict) -> dict:
    assert r["kind"] == "transaction" and r["status"] == "ready", r
    return r["draft"]


# ------------------------------------------------------------ the reported bug --

@pytest.mark.parametrize("text", [
    "Rameshaniಗೆ 500 ರೂಪಾಯಿ ಹಾಕು",       # exactly what Chrome produced
    "ರಮೇಶನಿಗೆ 500 ರೂಪಾಯಿ ಹಾಕು",
    "ರಮೇಶಂಗೆ 500 ರೂಪಾಯಿ ಉದ್ರಿ ಹಾಕಿ",
    "ರಮೇಶ್‌ಗೆ 500 ರೂಪಾಯಿ ಹಾಕು",
    "Rameshanige 500 rupayi haaku",
    "Ramesh ge 500 ರೂಪಾಯಿ ಕ್ರೆಡಿಟ್ ಹಾಕು",
    "ರಮೇಶ್ 500ರೂಪಾಯಿ ಸಾಲ",
])
def test_kannada_credit_sentence_is_udhaar_for_saved_customer(shop, text):
    d = ready(interpret(shop, text))
    assert (d["type"], d["amount_paise"], d["customer_name"]) == ("credit", 50000, "Ramesh")
    assert not d["is_new_customer"]


def test_suffix_match_is_always_explained(shop):
    r = interpret(shop, "Rameshaniಗೆ 500 ರೂಪಾಯಿ ಹಾಕು")
    assert any("Rameshani" in n and "Ramesh" in n for n in r["notes"])


@pytest.mark.parametrize("answer", ["ಉದಾರ್", "ಉದಾರ", "ಉಧಾರ್", "ಉದ್ರಿ", "ಕ್ರೆಡಿಟ್", "ಸಾಲ", "udhaar"])
def test_spoken_udhaar_answer_in_kannada_script(shop, answer):
    pending = ask(shop, "Rameshaniಗೆ 500 ರೂಪಾಯಿ")
    assert pending["missing"] == ["type"] and pending["customer_name"] == "Ramesh"
    r = interpret_reply(shop, answer, pending)
    assert r["action"] == "update", r
    d = ready(r["result"])
    assert (d["type"], d["amount_paise"], d["customer_name"]) == ("credit", 50000, "Ramesh")
    assert count(shop) == 2  # nothing saved by a reply


# --------------------------------------------------------- other Kannada words --

@pytest.mark.parametrize("text,method", [
    ("ರಮೇಶ್ 200 ರೂಪಾಯಿ ಕೊಟ್ರು", None),
    ("ರಮೇಶ್ 200 ರೂಪಾಯಿ ಕೊಟ್ಟಿದ್ದಾನೆ", None),
    ("ರಮೇಶ್ 200 ರೂಪಾಯಿ ಯುಪಿಐ ಅಲ್ಲಿ ಕೊಟ್ಟ", "upi"),
    ("ರಮೇಶ್ 200 ರೂಪಾಯಿ ನಗದು ಕೊಟ್ಟ", "cash"),
    ("ರಮೇಶ್ 200 ರೂಪಾಯಿ ಕ್ಯಾಶ್ ಕೊಟ್ಟ", "cash"),
])
def test_kannada_repayment(shop, text, method):
    r = interpret(shop, text)
    d = r["draft"]
    assert (d["type"], d["amount_paise"], d["customer_name"], d["method"]) == \
        ("repayment", 20000, "Ramesh", method)
    assert r["missing"] == ([] if method else ["method"])


@pytest.mark.parametrize("answer,method", [("ಯುಪಿಐ", "upi"), ("ನಗದು", "cash"), ("ಕ್ಯಾಶ್", "cash"),
                                           ("ಗೂಗಲ್ ಪೇ", "upi"), ("ಫೋನ್ ಪೇ", "upi"), ("ಫೋನ್‌ಪೇ", "upi")])
def test_cash_or_upi_answer_in_kannada_script(shop, answer, method):
    r = interpret_reply(shop, answer, ask(shop, "Suresh paid 100 rupees"))
    assert r["action"] == "update" and r["result"]["draft"]["method"] == method
    assert is_method_only(answer)


@pytest.mark.parametrize("text", ["ಯೆಸ್", "ಓಕೆ", "ಹೌದು", "ಸರಿ", "ಹೂಂ", "ಕನ್ಫರ್ಮ್", "ಸೇವ್ ಮಾಡಿ"])
def test_kannada_script_yes(text):
    assert classify_command(text) == "confirm"


@pytest.mark.parametrize("text", ["ಬೇಡ", "ಬೇಡಾ", "ಕ್ಯಾನ್ಸಲ್", "ನೋ", "ಇಲ್ಲ", "ಕ್ಯಾನ್ಸಲ್ ಮಾಡಿ"])
def test_kannada_script_cancel(text):
    assert classify_command(text) == "cancel"


def test_kannada_script_undo(shop):
    assert classify_command("ಅನ್ಡು") == "undo"
    assert interpret_reply(shop, "ಲಾಸ್ಟ್ ಎಂಟ್ರಿ ಅನ್ಡು", ask(shop, "Ramesh 100 rupees credit"))["action"] == "undo"


def test_kannada_questions(shop):
    assert answer_query(shop, "ರಮೇಶ್ ಎಷ್ಟು ಬಾಕಿ ಇದೆ")["text"] == "Ramesh owes you ₹550."
    r = interpret(shop, "ಇವತ್ತು ಯಾರ್ ಯಾರ್ ಕ್ರೆಡಿಟ್ ತಗೊಂಡಿದ್ದಾರೆ")
    assert r["kind"] == "answer" and "Ramesh" in r["text"] and "Suresh" in r["text"]


# ------------------------------------------------------- names stay untouched --

@pytest.mark.parametrize("name", ["ರಮೇಶ್", "ಸುರೇಶ್", "ಲಕ್ಷ್ಮಿ", "ಅನಿಲ್", "ಮಂಜು", "ರಾಜು", "ಮಹೇಶ್",
                                  "ಗಣೇಶ್", "ಶ್ರೀನಿ", "ಕಾವ್ಯ", "ಪ್ರಕಾಶ್", "ವಿನಯ್"])
def test_kannada_names_are_never_turned_into_words(name):
    assert normalise(name) == name


def test_new_kannada_customer_keeps_its_name(conn):
    # ಶ್ರೀನಿಗೆ is "to Srini" (ಗೆ after a vowel sign), not "Shree" + ನಿಗೆ
    d = ready(interpret(conn, "ಶ್ರೀನಿಗೆ 300 ರೂಪಾಯಿ ಉದ್ರಿ"))
    assert d["customer_name"] == "ಶ್ರೀನಿ" and d["is_new_customer"]


def test_latin_name_with_glued_kannada_suffix_is_not_shortened_for_new_customer(conn):
    d = ready(interpret(conn, "Bhavaniಗೆ 300 ರೂಪಾಯಿ ಉದ್ರಿ"))
    assert d["customer_name"] == "Bhavani"


def test_loose_suffix_never_merges_two_different_latin_names(shop):
    add(shop, type="credit", amount_paise=1000, customer_name="Bhavani")
    d = ready(interpret(shop, "Bhavaniಗೆ 300 ರೂಪಾಯಿ ಉದ್ರಿ"))
    assert d["customer_name"] == "Bhavani"  # exact saved name wins, no "Bhav"


def test_ambiguous_sounds_are_not_aliased():
    assert all(len(k) >= 3 for k in KN_ALIAS)
    assert "tis" not in KN_ALIAS  # "this" / "tees" (30): never guessed

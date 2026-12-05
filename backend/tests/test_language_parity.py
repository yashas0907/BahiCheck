"""The same entry said in English, Hinglish, romanised Kannada, Kannada script or a mix gives the
same financial result: same type, method, amount (in paise) and customer. Anything a language
path cannot read with certainty is asked about, never saved with a partial amount."""
import pytest

from app.assistant import interpret
from app.conversation import classify_command, interpret_reply
from app.parser import parse_transaction
from app.dates import find_date

from .test_phase2_conversation import add, ask, count


@pytest.fixture
def shop(conn):
    add(conn, type="credit", amount_paise=55000, customer_name="Ramesh")
    add(conn, type="credit", amount_paise=25000, customer_name="Suresh")
    return conn


def result(r):
    d = r["draft"]
    return (r["status"], d["type"], d["method"], d["amount_paise"], d["customer_name"])


CREDIT_250_RAMESH = [
    "Ramesh took 250 rupees on credit",                 # English
    "Ramesh ne 250 rupaye udhaar liye",                 # Hinglish
    "Ramesh ko dhai sau udhaar diya",
    "Ramesh ge 250 rupayi udri haaku",                  # romanised Kannada
    "Ramesh ge innoora aivattu rupayi udri haaku",
    "ರಮೇಶ್ ಗೆ 250 ರೂಪಾಯಿ ಉದ್ರಿ ಹಾಕಿ",                     # Kannada script
    "ರಮೇಶ್ಗೆ ಇನ್ನೂರ ಐವತ್ತು ರೂಪಾಯಿ ಉದ್ರಿ",
    "ರಮೇಶ್ಗೆ ೨೫೦ ರೂಪಾಯಿ ಉದ್ರಿ",                           # Kannada digits
    "Ramesh ge 250 rupees credit haaku",                # code-switched
    "ರಮೇಶ್ 250 rupees credit",
]


@pytest.mark.parametrize("text", CREDIT_250_RAMESH)
def test_credit_is_the_same_in_every_language(shop, text):
    assert result(interpret(shop, text)) == ("ready", "credit", "credit", 25000, "Ramesh")


REPAY_200_SURESH_CASH = [
    "Suresh paid back 200 rupees in cash",
    "Suresh ne 200 rupaye cash mein wapas diye",
    "Suresh 200 rupayi nagadu kottaru",
    "ಸುರೇಶ್ 200 ರೂಪಾಯಿ ನಗದು ಕೊಟ್ರು",
    "ಸುರೇಶ್ 200 rupees cash kottru",
]


@pytest.mark.parametrize("text", REPAY_200_SURESH_CASH)
def test_repayment_is_the_same_in_every_language(shop, text):
    assert result(interpret(shop, text)) == ("ready", "repayment", "cash", 20000, "Suresh")


@pytest.mark.parametrize("text", ["Sold items worth 180 rupees by UPI", "180 rupaye ki bikri UPI se"])
def test_walk_in_sale(shop, text):
    assert result(interpret(shop, text)) == ("ready", "sale", "upi", 18000, None)


@pytest.mark.parametrize("text", [
    "Ramesh took two thousand five hundred rupees on credit", "Ramesh ne dhai hazaar udhaar liye",
    "Ramesh ge eradu saavirada aidu nooru udri", "ರಮೇಶ್ ಗೆ ೨೫೦೦ ರೂಪಾಯಿ ಉದ್ರಿ", "ರಮೇಶ್ಗೆ ಎರಡು ಸಾವಿರದ ಐನೂರು ರೂಪಾಯಿ ಉದ್ರಿ",
    "ರಮೇಶ್ಗೆ ಎರಡೂವರೆ ಸಾವಿರ ಉದ್ರಿ", "Ramesh ge 2500 rupayi udri"])
def test_compound_amounts_agree(shop, text):
    assert interpret(shop, text)["draft"]["amount_paise"] == 250000


@pytest.mark.parametrize("words,paise", [
    ("ನೂರ ಐವತ್ತು", 15000), ("ಐನೂರ ಐವತ್ತು", 55000), ("ಮುನ್ನೂರ ಇಪ್ಪತ್ತು", 32000), ("ಏಳ್ನೂರ ಐವತ್ತು", 75000),
    ("ಇಪ್ಪತ್ತೈದು", 2500), ("ಐವತ್ತೊಂದು", 5100), ("ತೊಂಬತ್ತೊಂಬತ್ತು", 9900), ("ಎಂಬತ್ತು", 8000),
    ("ಹದಿನೈದು", 1500), ("ಹನ್ನೆರಡು", 1200), ("ಮೂವತ್ತ್ ಐದು", 3500), ("ಏಳುನೂರು", 70000), ("ಎಂಟ್ನೂರು", 80000),
    ("ಎರಡ್ಸಾವಿರ", 200000), ("ಒಂದೂವರೆ ಸಾವಿರ", 150000), ("ಸಾವಿರದ ಇನ್ನೂರ ಐವತ್ತು", 125000), ("ಒಂದು ಲಕ್ಷ", 10000000),
])
def test_kannada_number_words(words, paise):
    d = parse_transaction(f"ರಮೇಶ್ಗೆ {words} ರೂಪಾಯಿ ಉದ್ರಿ", ["Ramesh"])
    assert d.amount_paise == paise and "amount" not in d.missing


@pytest.mark.parametrize("text", ["ರಮೇಶ್ಗೆ ಸಾವಿರದೈನೂರು ರೂಪಾಯಿ ಉದ್ರಿ", "ರಮೇಶ್ಗೆ ಏಳ್ನೂರೈವತ್ತು ರೂಪಾಯಿ ಉದ್ರಿ",
                                  "Ramesh ge saavirada-ainooru udri"])
def test_an_unknown_number_word_is_asked_never_partly_read(text):
    d = parse_transaction(text, ["Ramesh"])
    assert d.amount_paise is None and "amount" in d.missing


@pytest.mark.parametrize("text", ["Ramesh did not pay 200", "Ramesh ne 200 nahi diye", "Ramesh 200 kottilla",
                                  "Ramesh didn't take 200 on credit"])
def test_negation_is_never_saved_as_said(shop, text):
    before = count(shop)
    r = interpret(shop, text)
    assert r["status"] == "needs_clarification" and r["draft"]["type"] is None
    assert count(shop) == before


@pytest.mark.parametrize("text", ["How much does Ramesh owe me", "Ramesh ka kitna baaki hai", "Ramesh eshtu baaki",
                                  "ರಮೇಶ್ ಎಷ್ಟು ಬಾಕಿ", "ರಮೇಶ್ ಎಷ್ಟು ಕೊಡಬೇಕು"])
def test_balance_question_is_a_question_in_every_language(shop, text):
    r = interpret(shop, text)
    assert r["kind"] == "answer" and r["text"] == "Ramesh owes you ₹550."


@pytest.mark.parametrize("words,command", [
    (["yes", "haan", "haudu", "ಹೌದು", "sari", "ಸರಿ", "ok", "ಓಕೆ"], "confirm"),
    (["cancel", "nahi", "beda", "ಬೇಡ", "ಕ್ಯಾನ್ಸಲ್"], "cancel"),
    (["undo", "undo last entry", "ಅನ್ಡು"], "undo"),
])
def test_replies_in_every_language(words, command):
    for w in words:
        assert classify_command(w) == command, w


@pytest.mark.parametrize("answer", ["cash", "nagadu", "ನಗದು", "ಕ್ಯಾಶ್"])
def test_method_answer_in_every_language_keeps_the_card(shop, answer):
    r = interpret_reply(shop, answer, ask(shop, "Suresh paid 200 rupees"))
    d = r["result"]["draft"]
    assert (d["type"], d["method"], d["amount_paise"], d["customer_name"]) == ("repayment", "cash", 20000, "Suresh")


@pytest.mark.parametrize("text", ["ramesh took 250 yesterday", "ramesh ninne 250 tagondru", "ನಿನ್ನೆ ರಮೇಶ್ 250",
                                  "ramesh ne kal 250 liye"])
def test_yesterday_in_every_language(text):
    r = find_date(text)
    assert r.status == "date"


@pytest.mark.parametrize("text", ["ramesh took 250 last week", "naale ramesh 250", "ನಾಳೆ ರಮೇಶ್ 250", "ramesh 250 kal"])
def test_unclear_dates_in_every_language(text):
    assert find_date(text).status == "unclear"


@pytest.mark.parametrize("text", ["Add a new customer named Ravi", "naya customer Ravi jodo", "hosa grahaka Ravi serisi",
                                  "ಹೊಸ ಗ್ರಾಹಕ ರವಿ ಸೇರಿಸಿ"])
def test_customer_creation_is_a_card_in_every_language(shop, text):
    before = count(shop)
    assert interpret(shop, text)["kind"] == "customer" and count(shop) == before

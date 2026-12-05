"""Found in a broad phrase sweep before the finale: sentences that were understood wrongly."""
import pytest

from app.assistant import interpret

from .test_phase2_conversation import add


@pytest.fixture
def shop(conn):
    add(conn, type="credit", amount_paise=55000, customer_name="Ramesh")
    add(conn, type="credit", amount_paise=25000, customer_name="Suresh")
    add(conn, type="sale", amount_paise=18000, method="cash")
    return conn


# ------------------------------------------------ questions are not entries --

@pytest.mark.parametrize("text", ["Total udhaar", "total credit", "ottu baaki eshtu", "ಒಟ್ಟು ಬಾಕಿ ಎಷ್ಟು"])
def test_total_outstanding_questions(shop, text):
    r = interpret(shop, text)
    assert r["kind"] == "answer" and r["text"] == "Total outstanding udhaar is ₹800 from 2 customers."


@pytest.mark.parametrize("text", ["today's sales", "sales today", "aaj ki bikri", "ivattu sale",
                                  "ಇವತ್ತು ಮಾರಾಟ ಎಷ್ಟು"])
def test_sales_questions(shop, text):
    r = interpret(shop, text)
    assert r["kind"] == "answer" and r["intent"] == "sales", r


@pytest.mark.parametrize("text", ["ರಮೇಶ್ ಖಾತೆ ತೋರಿಸು", "ರಮೇಶ್ ಲೆಕ್ಕ ತೋರಿಸು"])
def test_show_khata_in_kannada(shop, text):
    r = interpret(shop, text)
    assert r["kind"] == "answer" and "recent entr" in r["text"]


@pytest.mark.parametrize("text", ["Ramesh took groceries on credit", "Ramesh took credit today"])
def test_entry_without_amount_still_asks_the_amount(shop, text):
    r = interpret(shop, text)
    assert r["kind"] == "transaction" and r["missing"] == ["amount"]


# -------------------------------------------------- never invent an amount --

def test_phone_number_is_not_an_amount(shop):
    r = interpret(shop, "Ramesh's number is 9876543210")
    assert r["kind"] != "transaction" or r["draft"]["amount_paise"] is None
    r = interpret(shop, "Ramesh took 300 on credit, number 9876543210")
    assert r["status"] == "ready" and r["draft"]["amount_paise"] == 30000


def test_amount_over_limit_is_never_on_the_card(shop):
    r = interpret(shop, "Ramesh took 15 lakh on credit")
    assert r["draft"]["amount_paise"] is None and "amount" in r["missing"]


@pytest.mark.parametrize("text", ["Ramesh paid 300 UPI 2 days ago", "Ramesh 2 din pehle 300 udhaar"])
def test_days_count_is_not_an_amount(shop, text):
    assert interpret(shop, text)["draft"]["amount_paise"] == 30000


# ------------------------------------------------ a promise is not money paid --

@pytest.mark.parametrize("text", ["Ramesh will pay 300 tomorrow", "Ramesh has to pay 300",
                                  "Ramesh ko 300 dena hai", "Ramesh naale 300 kodtane",
                                  "Suresh is going to pay 200 by UPI"])
def test_future_payment_is_not_recorded(shop, text):
    r = interpret(shop, text)
    assert r["status"] == "needs_clarification" and r["draft"]["type"] is None
    assert any("paid later" in n for n in r["notes"])


@pytest.mark.parametrize("text,typ", [("Ramesh took 300 on credit, will pay tomorrow", "credit"),
                                      ("Ramesh paid 300 cash, rest he will pay later", "repayment")])
def test_something_that_happened_plus_a_promise(shop, text, typ):
    assert interpret(shop, text)["draft"]["type"] == typ


# ------------------------------------------------------- dates are honest --

@pytest.mark.parametrize("text", ["Ramesh took 300 on credit last week",
                                  "Ramesh took 300 on credit tomorrow"])
def test_unclear_dates_are_asked_never_dated_today(shop, text):
    r = interpret(shop, text)
    assert r["status"] == "needs_clarification" and "date" in r["missing"]
    assert r["question"] == "Which day was this? Say today, yesterday, or a date like 3 December."


def test_day_before_yesterday_is_dated_correctly(shop):
    from datetime import datetime, timedelta
    from app.timeutil import IST
    r = interpret(shop, "Ramesh paid 200 cash day before yesterday")
    when = datetime.fromisoformat(r["draft"]["occurred_at"]).astimezone(IST).date()
    assert r["status"] == "ready" and when == datetime.now(IST).date() - timedelta(days=2)


def test_yesterday_still_works(shop):
    from datetime import datetime, timedelta
    from app.timeutil import IST
    r = interpret(shop, "Ramesh paid 200 cash yesterday")
    when = datetime.fromisoformat(r["draft"]["occurred_at"]).astimezone(IST).date()
    assert when == datetime.now(IST).date() - timedelta(days=1)

"""Full settlement: "Lakshmi cleared her balance", "pura paisa de diya", "ella kottidare".

The sentence has no amount, so the amount is the customer's real balance, shown and confirmed like any
other repayment. Only clear, completed, whole-balance wording counts: partial payments, promises,
questions, negations and money the shop paid out are left to the ordinary parser."""
from __future__ import annotations

import sqlite3

from . import ledger
from .dates import blank, find_date
from .money import format_inr
from .parser import (FUTURE_PHRASES, FUTURE_WORDS, INTERROGATIVES, ITEMS, QUERY_STARTERS, SALE_WORDS,
                     SHOP_SUBJECTS, TOOK_WORDS, _is_negated, _phrase_in, _shop_gives, find_numbers,
                     normalise, tokenize)

WHICH_CUSTOMER = "Which customer cleared the full balance? Please say one name."

# Already means "nothing left to pay"
CLEARED = {"cleared", "settled", "chukta", "teerisida", "teerisidaru", "teerisidale", "teerisidane",
           "teerisiddare", "tirisida", "ತೀರಿಸಿದ", "ತೀರಿಸಿದರು", "ತೀರಿಸಿದಳು", "ತೀರಿಸಿದ್ದಾರೆ"}
# "clear" alone can be an order; with one of these it has happened ("clear ho gaya")
CLEAR = {"clear", "saaf", "settle", "barabar", "ಕ್ಲಿಯರ್"}
HAPPENED = {"gaya", "gaye", "gayi", "hogaya", "diya", "diye", "kiya", "aaytu", "aytu", "ayitu", "aagide", "agide",
            "maadidaru", "madidaru", "maadidru", "madidru", "maadida", "maadidale", "maadidane", "maadiddare",
            "ಆಯ್ತು", "ಆಗಿದೆ", "ಮಾಡಿದರು", "ಮಾಡಿದ್ದಾರೆ"}
FULL = {"full", "fully", "entire", "whole", "everything", "all", "completely", "pura", "poora", "puura", "saara",
        "sab", "sabkuch", "पूरा", "सारा", "सब"}
FULL_KN = {"ella", "ellaa", "yella", "yellaa", "poorti", "purti", "poorthi", "purthi", "ಎಲ್ಲಾ", "ಎಲ್ಲ", "ಪೂರ್ತಿ", "ಪೂರ್ಣ", "ಪೂರಾ"}
GAVE = {"paid", "repaid", "returned", "payment", "repayment", "received", "got", "gave", "given", "sent",
        "transferred", "credited", "cleared", "settled", "diya", "diye", "dediya", "chukaya", "chukaye", "chuka",
        "lautaya", "lautaye", "jama", "mila", "दिया", "चुकाया"}
GAVE_KN = {"kotta", "kottaru", "kottru", "kotru", "kottidaru", "kottidru", "kottidare", "kottiddare", "kottidane",
           "kottiddane", "kottidale", "kottiddale", "kottlu", "ಕೊಟ್ಟ", "ಕೊಟ್ಟರು", "ಕೊಟ್ರು", "ಕೊಟ್ಟಳು", "ಕೊಟ್ಟಿದ್ದಾರೆ",
           "ಕೊಟ್ಟಿದ್ದಾನೆ", "ಕೊಟ್ಟಿದ್ದಾಳೆ"}
FULL_PHRASES = ("paid off", "in full", "paid up", "settled up")
# Any of these means it is not (or may not be) the whole current balance, or not a repayment at all
NOT_FULL = {"half", "some", "part", "partial", "partially", "partly", "little", "bit", "almost", "nearly", "most",
            "mostly", "except", "remaining", "installment", "advance", "last", "previous", "old", "earlier",
            "month", "month's", "week", "week's", "thoda", "thodi", "thode", "aadha", "adha", "aadhi", "kuch",
            "purana", "purane", "swalpa", "ardha", "hale", "ಸ್ವಲ್ಪ", "ಅರ್ಧ", "थोड़ा", "आधा",
            "cheque", "check", "bill", "stock", "order", "batao", "bolo", "kal"}
QUESTION_STARTS = {"has", "have", "had", "is", "was", "are", "were", "can", "could", "should", "if", "when"}
# Words about the settlement itself, removed before looking for the customer's name
ABOUT = {"balance", "debt", "debts", "dues", "due", "outstanding", "pending", "account", "khata", "khaata",
         "khate", "udhaar", "udhar", "hisaab", "hisab", "baaki", "baki", "bakki", "saala", "lekka", "loan", "off",
         "up", "in", "amount", "money", "paisa", "paise", "hana", "credit", "owed", "bill", "ho", "log", "people",
         "customer", "customers", "everyone", "everybody", "ellaru", "yellaru", "ಹಣ", "ಸಾಲ", "ಬಾಕಿ", "ಲೆಕ್ಕ", "ಎಲ್ಲರೂ"}
EVERYONE = {"everyone", "everybody", "ellaru", "yellaru", "customers", "ಎಲ್ಲರೂ"}


def settlement_names(text: str, known: list[str]) -> str | None:
    """None if this is not a completed full settlement; otherwise the sentence without the settlement
    words, for finding the customer, method and date."""
    norm = normalise(text)
    tokens = tokenize(norm)
    lows = [t.low for t in tokens]
    words, low = set(lows), norm.casefold()
    if not lows or norm.rstrip().endswith("?") or lows[0] in QUERY_STARTERS or lows[0] in QUESTION_STARTS \
            or words & INTERROGATIVES:
        return None
    if find_numbers(tokenize(blank(norm, find_date(norm).spans))):
        return None  # an amount was said: that amount is what counts
    if _is_negated(lows) or words & (FUTURE_WORDS | NOT_FULL | ITEMS | SALE_WORDS | TOOK_WORDS | SHOP_SUBJECTS) \
            or _phrase_in(low, FUTURE_PHRASES):
        return None
    names = {p for n in known for p in n.casefold().split()}
    if _shop_gives(tokens, words, names):
        return None
    said = words - names  # a customer may be called Ella
    # "Lakshmi clear her balance": speech recognition often drops the "-ed"
    name_clear = any(a in names and b in ("clear", "settle") for a, b in zip(lows, lows[1:]))
    full = (said & CLEARED or name_clear or said & CLEAR and said & HAPPENED or _phrase_in(low, FULL_PHRASES)
            or said & FULL and said & GAVE or said & FULL_KN and said & (GAVE | GAVE_KN))
    if not full:
        return None
    drop = CLEARED | CLEAR | HAPPENED | FULL | FULL_KN | GAVE | GAVE_KN | ABOUT
    return " ".join(t.raw for t in tokens if t.low in names or t.low not in drop)


def is_settlement(text: str | None, known: list[str]) -> bool:
    return bool(text) and settlement_names(text, known) is not None


def did_you_mean(conn: sqlite3.Connection, name: str) -> str | None:
    """The one customer whose name sounds the same, if that customer owes something."""
    similar = [] if ledger.find_customer(conn, name) else ledger.similar_customers(conn, name)
    return similar[0]["name"] if len(similar) == 1 and full_balance(conn, similar[0]["name"])[0] else None


def did_you_mean_question(conn: sqlite3.Connection, name: str, other: str) -> str:
    return f"{name} is not in your khata. Did you mean {other}, who owes {format_inr(full_balance(conn, other)[0])}?"


def full_balance(conn: sqlite3.Connection, name: str) -> tuple[int, str]:
    """(balance, question), or (0, reason) when there is nothing to settle."""
    customer = ledger.find_customer(conn, name)
    if customer is None:
        return 0, f"{name} is not in your khata, so there is no balance to clear. Nothing was recorded."
    who, bal = customer["name"], ledger.balance_of(conn, customer["id"])
    if bal <= 0:
        return 0, f"{who} owes nothing right now, so there is no balance to clear. Nothing was recorded."
    return bal, f"{who} owes {format_inr(bal)}. Did {who} repay the full {format_inr(bal)}, by cash or UPI?"

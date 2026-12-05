"""Answer natural-language business questions from the saved ledger.

Every number in an answer is computed from the database at question time;
nothing is hard-coded.
"""
from __future__ import annotations

import re
import sqlite3

from . import ledger
from .money import format_inr
from .parser import extract_name_candidates, match_known_customers, normalise, tokenize
from .timeutil import PERIOD_LABELS, period_range

PERIOD_WORDS = [
    ("yesterday", {"yesterday", "ninne", "ನಿನ್ನೆ"}),
    ("week", {"week", "weekly", "hafte", "hafta", "vaara", "7"}),
    ("month", {"month", "monthly", "mahina", "mahine", "tingalu"}),
    ("all", {"ever", "overall", "lifetime", "all-time"}),
]
LEDGER_WORDS = {"transactions", "transaction", "history", "khata", "ledger", "entries", "statement",
                "details", "hisaab", "hisab", "lekka", "ಖಾತೆ", "ಲೆಕ್ಕ"}
OWE_WORDS = {"owe", "owes", "owed", "owing", "baaki", "baki", "pending", "outstanding", "due", "dues",
             "udhaar", "udhar", "udri", "balance", "debt", "ಬಾಕಿ", "ಉದ್ರಿ"}
RECEIVE_WORDS = {"receive", "received", "receipts", "got", "collected", "collection", "came", "aaya",
                 "mila", "bantu", "income", "earned", "payments", "repayments", "repayment"}
SALES_WORDS = {"sale", "sales", "sold", "sell", "business", "becha", "bechi", "bikri", "vikri", "vyapar",
               "turnover", "maaratha", "maarata", "vyapara",
               "ಮಾರಾಟ"}
CREDIT_WORDS = {"credit", "udhaar", "udhar", "udaar", "udri", "udhari", "khata", "saala", "ಸಾಲ", "ಉದ್ರಿ"}
GIVE_WORDS = {"give", "gave", "given", "diya", "diye", "kottidini", "kotte", "extended"}
WHO_WORDS = {"who", "whom", "kaun", "kaunse", "kis", "kisne", "yaar", "yaaru", "yaru", "ಯಾರು", "ಯಾರ್", "कौन",
             "list", "customers", "debtors", "everyone", "people"}
# Owing words that never mean "took on credit" (unlike udhaar / udri)
OWE_STRICT = OWE_WORDS - {"udhaar", "udhar", "udri", "ಉದ್ರಿ"}
TOOK_WORDS = {"took", "take", "taken", "takes", "liya", "liye", "tagondru", "tagondu", "tagondidare",
              "tagondiddare", "tagondidane", "tagondiddane", "ತಗೊಂಡ", "ತಗೊಂಡರು", "ತಗೊಂಡಿದ್ದಾರೆ"}
PAID_WORDS = {"pay", "paid", "pays", "repaid", "repay", "returned", "return", "kotta", "kottidane",
              "kottiddane", "kottidare", "kottiddare", "kottaru", "kottidru", "kotru", "kottru", "diya",
              "diye", "jama",
              "wapas", "received", "receive", "got", "collected", "ಕೊಟ್ಟ", "ಕೊಟ್ಟರು",
              "ಕೊಟ್ಟಿದ್ದಾನೆ", "ಕೊಟ್ಟಿದ್ದಾರೆ"}
UPI_WORDS = {"upi", "gpay", "phonepe", "paytm", "online", "qr"}
CASH_WORDS = {"cash", "nagad", "nakad", "nagadu"}

SUGGESTIONS = [
    "How much does Ramesh owe me?",
    "Who still owes me money?",
    "How much did I receive through UPI today?",
    "Show me today's transactions",
    "How much credit did I give today?",
]


def _period(words: set[str], text: str) -> str:
    if "last 7 days" in text or "this week" in text:
        return "week"
    for name, keys in PERIOD_WORDS:
        if words & keys:
            return name
    return "today"


def _answer(intent: str, text: str, **data) -> dict:
    return {"kind": "answer", "intent": intent, "text": text, **data}


def answer_query(conn: sqlite3.Connection, question: str) -> dict:
    norm = normalise(question)
    low = norm.casefold()
    tokens = tokenize(norm)
    words = {t.low[:-2] if t.low.endswith("'s") else t.low for t in tokens}
    period = _period(words, low)
    label = PERIOD_LABELS[period]
    start, end = period_range(period)
    notes: list[str] = []
    names = match_known_customers(tokens, [c["name"] for c in ledger.all_customers(conn)], notes)

    # --- one customer's balance, payments, credit or ledger
    if names:
        customer = ledger.find_customer(conn, names[0]) if len(names) == 1 else None
        if customer is None:
            return _answer("ambiguous_customer",
                           f"Which customer do you mean: {' or '.join(names[:3])}?",
                           candidates=names, notes=notes)
        detail = ledger.customer_ledger(conn, customer["id"])
        bal = detail["customer"]["balance_paise"]
        if words & PAID_WORDS and not words & OWE_STRICT:
            return _customer_period(conn, detail, "repayment", period, notes)
        if words & TOOK_WORDS and not words & OWE_STRICT:
            return _customer_period(conn, detail, "credit", period, notes)
        if words & LEDGER_WORDS:
            entries = [e for e in detail["entries"] if not e["is_reversal"]][:10]
            text = (f"{customer['name']} has {len(entries)} recent entr{'y' if len(entries) == 1 else 'ies'}. "
                    + _balance_sentence(customer["name"], bal))
            return _answer("customer_ledger", text, customer=detail["customer"], transactions=entries)
        return _answer("customer_balance", _balance_sentence(customer["name"], bal), customer=detail["customer"])

    # unknown name in a "does X owe" style question
    if words & OWE_WORDS and not words & WHO_WORDS:
        m = re.search(r"(?:does|did|is|has)\s+([^\s?]+)\s+(?:owe|still|have|got)", low)
        cand = None
        if m:
            cand = m.group(1)
        else:
            c = extract_name_candidates(tokens, set())
            cand = c[0] if c else None
        if cand and cand not in ("he", "she", "it", "anyone", "everyone", "anybody", "i", "customer"):
            if not (words & {"total", "all", "overall", "market"}):
                return _answer("unknown_customer",
                               f"I couldn't find a customer named {cand.title()} in your khata.",
                               similar=ledger.similar_customers(conn, cand))

    totals = ledger.period_totals(conn, start, end)

    # --- who took credit in a period ("Who took credit today?", "Ivattu yaar yaar credit
    # tagondiddare?"): a list of today's udhaar entries, not everyone who still owes money
    if words & WHO_WORDS and not words & OWE_STRICT and (
            words & TOOK_WORDS or (words & CREDIT_WORDS and words & GIVE_WORDS)):
        return _credit_takers(conn, start, end, period, label)

    # --- who owes money
    if (words & WHO_WORDS and words & (OWE_WORDS | CREDIT_WORDS)) or words & {"debtors", "defaulters"}:
        owing = ledger.debtors(conn)
        if not owing:
            return _answer("debtors", "Nobody owes you money right now. All udhaar is cleared.", customers=[])
        total = sum(c["balance_paise"] for c in owing)
        top = ", ".join(f"{c['name']} {format_inr(c['balance_paise'])}" for c in owing[:5])
        more = f" and {len(owing) - 5} more" if len(owing) > 5 else ""
        text = (f"{len(owing)} customer{'s' if len(owing) != 1 else ''} owe you {format_inr(total)} in total: "
                f"{top}{more}.")
        return _answer("debtors", text, customers=owing, total_paise=total)

    # --- all customers ("who are my customers", "how many customers do I have")
    if words & {"customers", "grahakaru", "ಗ್ರಾಹಕರು"}:
        rows = ledger.customer_balances(conn)
        if not rows:
            return _answer("customers", "You have no customers in your khata yet.", customers=[])
        names = ", ".join(c["name"] for c in rows[:8])
        more = f" and {len(rows) - 8} more" if len(rows) > 8 else ""
        text = f"You have {len(rows)} customer{'s' if len(rows) != 1 else ''}: {names}{more}."
        return _answer("customers", text, customers=rows)

    # --- credit given in a period
    if words & CREDIT_WORDS and (words & GIVE_WORDS or (period != "today" or "today" in words)) \
            and not words & {"outstanding", "pending", "due", "owe", "owes"}:
        amt = totals["credit_given_paise"]
        rows = ledger.list_transactions(conn, start, end, txn_type="credit", include_reversals=False)
        rows = [r for r in rows if not r["voided"]]
        if not amt:
            text = f"You gave no udhaar {label}."
        else:
            text = f"You gave {format_inr(amt)} on udhaar {label} across {len(rows)} entr{'y' if len(rows) == 1 else 'ies'}."
        return _answer("credit_given", text, total_paise=amt, period=period, transactions=rows)

    # --- total outstanding
    if words & OWE_WORDS or words & CREDIT_WORDS:
        owing = ledger.debtors(conn)
        total = sum(c["balance_paise"] for c in owing)
        if not total:
            return _answer("total_outstanding", "There is no outstanding udhaar right now.", total_paise=0)
        return _answer("total_outstanding",
                       f"Total outstanding udhaar is {format_inr(total)} from {len(owing)} customer"
                       f"{'s' if len(owing) != 1 else ''}.", total_paise=total, customers=owing)

    # --- money received
    method = "upi" if words & UPI_WORDS else "cash" if words & CASH_WORDS else None
    if words & RECEIVE_WORDS or (method and not words & SALES_WORDS):
        if method == "upi":
            amt = totals["upi_received_paise"]
            text = (f"You received {format_inr(amt)} through UPI {label}"
                    f" ({format_inr(totals['sales_upi_paise'])} sales, "
                    f"{format_inr(totals['repayments_upi_paise'])} udhaar repayments).") if amt else \
                f"No UPI payments were recorded {label}."
        elif method == "cash":
            amt = totals["cash_received_paise"]
            text = (f"You received {format_inr(amt)} in cash {label}"
                    f" ({format_inr(totals['sales_cash_paise'])} sales, "
                    f"{format_inr(totals['repayments_cash_paise'])} udhaar repayments).") if amt else \
                f"No cash payments were recorded {label}."
        else:
            amt = totals["total_received_paise"]
            text = (f"You received {format_inr(amt)} {label}: {format_inr(totals['cash_received_paise'])} cash "
                    f"and {format_inr(totals['upi_received_paise'])} UPI.") if amt else \
                f"No payments were recorded {label}."
        return _answer("received", text, total_paise=amt, method=method, period=period, totals=totals)

    # --- sales
    if words & SALES_WORDS:
        amt = totals["total_sales_paise"]
        if not amt:
            text = f"No sales were recorded {label}."
        else:
            text = (f"Sales {label} were {format_inr(amt)}: {format_inr(totals['sales_paid_paise'])} paid "
                    f"by cash or UPI and {format_inr(totals['credit_given_paise'])} on udhaar.")
        return _answer("sales", text, total_paise=amt, period=period, totals=totals)

    # --- list transactions
    if words & (LEDGER_WORDS | {"show", "list", "display", "dikhao", "ತೋರಿಸು"}):
        rows = ledger.list_transactions(conn, start, end, limit=50)
        if not rows:
            text = f"No transactions were recorded {label}."
        else:
            active = [r for r in rows if not r["voided"] and not r["is_reversal"]]
            text = f"{len(active)} transaction{'s' if len(active) != 1 else ''} recorded {label}."
            if len(active) != len(rows):
                text += f" {len(rows) - len(active)} cancelled or reversal entr{'y is' if len(rows) - len(active) == 1 else 'ies are'} also listed."
        return _answer("transactions", text, period=period, transactions=rows, totals=totals)

    return {
        "kind": "not_understood",
        "text": "Sorry, I didn't understand that question. Try one of these.",
        "suggestions": SUGGESTIONS,
    }


def _balance_sentence(name: str, bal: int) -> str:
    if bal > 0:
        return f"{name} owes you {format_inr(bal)}."
    if bal < 0:
        return f"{name} has paid {format_inr(-bal)} in advance. Nothing is owed."
    return f"{name} owes you nothing. Their khata is clear."


def _sum(rows: list[dict], method: str | None = None) -> int:
    return sum(r["amount_paise"] for r in rows if method is None or r["method"] == method)


def _active(conn: sqlite3.Connection, start, end, **kw) -> list[dict]:
    rows = ledger.list_transactions(conn, start, end, include_reversals=False, **kw)
    return [r for r in rows if not r["voided"]]


def _customer_period(conn: sqlite3.Connection, detail: dict, txn_type: str, period: str,
                     notes: list[str]) -> dict:
    """What one customer paid (or took on udhaar) in a period, plus their balance."""
    c = detail["customer"]
    start, end = period_range(period)
    label = PERIOD_LABELS[period]
    rows = _active(conn, start, end, customer_id=c["id"], txn_type=txn_type)
    amt = _sum(rows)
    balance = _balance_sentence(c["name"], c["balance_paise"])
    if txn_type == "repayment":
        if not amt:
            text = f"No payment from {c['name']} was recorded {label}. {balance}"
        else:
            cash, upi = _sum(rows, "cash"), _sum(rows, "upi")
            how = f"{format_inr(cash)} cash and {format_inr(upi)} UPI" if cash and upi else                 ("cash" if cash else "UPI")
            text = f"{c['name']} paid you {format_inr(amt)} {label} ({how}). {balance}"
        intent = "customer_payments"
    else:
        text = (f"{c['name']} took {format_inr(amt)} on udhaar {label}. {balance}" if amt
                else f"{c['name']} took no udhaar {label}. {balance}")
        intent = "customer_credit"
    return _answer(intent, text, customer=c, transactions=rows, total_paise=amt, period=period, notes=notes)


def _credit_takers(conn: sqlite3.Connection, start, end, period: str, label: str) -> dict:
    rows = [r for r in _active(conn, start, end, txn_type="credit")]
    if not rows:
        return _answer("credit_takers", f"Nobody took udhaar {label}.", transactions=[], total_paise=0,
                       period=period)
    per: dict[str, int] = {}
    for r in rows:
        per[r["customer_name"]] = per.get(r["customer_name"], 0) + r["amount_paise"]
    ranked = sorted(per.items(), key=lambda kv: (-kv[1], kv[0]))
    total = sum(per.values())
    who = ", ".join(f"{n} {format_inr(a)}" for n, a in ranked[:6])
    more = f" and {len(ranked) - 6} more" if len(ranked) > 6 else ""
    n = len(ranked)
    text = (f"{n} customer{'s' if n != 1 else ''} took udhaar {label}, {format_inr(total)} in total: "
            f"{who}{more}.")
    return _answer("credit_takers", text, transactions=rows, total_paise=total, period=period)


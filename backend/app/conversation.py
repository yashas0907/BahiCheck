"""Follow-up answers in a voice conversation.

When a confirmation card is waiting (BahiCheck asked "Cash or UPI?", "Which customer?",
"How many rupees?" or "Add ₹250 to Ramesh's balance?"), whatever the shopkeeper says next
is an ANSWER to that card, never a new entry. ``interpret_reply`` is stateless: the browser
sends the pending card and the answer, and gets back exactly one action:

- ``update``  the answer filled or corrected a detail; a fresh card (nothing saved)
- ``confirm`` "yes / haan / haudu": the browser saves through the normal save path
- ``cancel``  "no / cancel / beda": discard the card, nothing saved
- ``undo``    "undo last entry": with a card open this just discards the card
- ``unclear`` anything else; the card is kept unchanged and the question is repeated

Nothing here writes to the database.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace

from .timeutil import IST

from . import ledger, reminders
from .dates import blank, find_date, label as date_label, occurred_at_for
from .money import format_inr
from .settlement import full_balance, is_settlement
from .parser import (CASH_WORDS, CREDIT_WORDS, CURRENCY, INTERROGATIVES, ITEMS, QUERY_STARTERS, NEGATIVE_WORDS, QUANTITY_UNITS, REPAYMENT_WORDS,
                     SALE_WORDS, UNCERTAIN_AMOUNT_WORDS, UPI_PHRASES, UPI_WORDS, _looks_like_name,
                     _phrase_in, find_numbers, is_keyword, looks_like_query, match_known_customers,
                     normalise, tokenize)

YES_WORDS = {
    "yes", "yeah", "yep", "yup", "ya", "ok", "okay", "confirm", "confirmed", "correct", "sure",
    "save", "done", "haan", "haa", "han", "haanji", "theek", "thik", "sahi", "haudu", "houdu",
    "howdu", "hawdu", "sari", "aaytu", "ayitu", "aytu", "ಹೌದು", "ಸರಿ", "ಆಯ್ತು", "हाँ", "हां", "ठीक",
}
NO_WORDS = {
    "no", "nope", "nah", "cancel", "cancelled", "stop", "don't", "dont", "nahi", "nahin", "mat",
    "beda", "bedaa", "illa", "venda", "ಬೇಡ", "ಇಲ್ಲ", "नहीं", "रद्द", "radd",
}
# Words that carry no meaning in a short answer ("yes please save it", "beda bidi")
POLITE_WORDS = {
    "please", "it", "this", "that", "the", "entry", "now", "ji", "sir", "bhai", "anna", "madam",
    "hai", "kar", "karo", "do", "maadi", "madi", "bidi", "go", "ahead", "is", "right", "fine", "good",
}
UNDO_PHRASES = ("undo", "cancel last entry", "cancel the last entry", "delete last entry",
                "delete the last entry", "remove last entry", "galat entry", "last entry cancel")
METHOD_ONLY_EXTRA = {"by", "via", "through", "in", "mein", "alli", "paid", "payment", "se"}
TYPE_FOR_WORD = (
    ("credit", CREDIT_WORDS),
    # not "paid": "paid by UPI" answers "cash or UPI?" and must not turn a sale into a repayment
    ("repayment", REPAYMENT_WORDS | {"repayment"}),
    ("sale", SALE_WORDS),
)


def classify_command(text: str) -> str | None:
    """'confirm', 'cancel' or 'undo' for a short command, else None."""
    low = normalise(text).casefold()
    words = [t.low for t in tokenize(low)]
    if not words:
        return None
    if _phrase_in(low, UNDO_PHRASES):
        return "undo"
    content = [w for w in words if w not in POLITE_WORDS]
    if not content:
        return None
    if all(w in YES_WORDS | NO_WORDS for w in content):
        # "don't save", "no no", "beda": a "no" always wins over a "yes"
        return "cancel" if any(w in NO_WORDS for w in content) else "confirm"
    return None


def is_method_only(text: str) -> bool:
    """'cash', 'by UPI', 'GPay': an answer to a question nobody asked."""
    low = normalise(text).casefold()
    words = {t.low for t in tokenize(low)}
    method = words & (CASH_WORDS | UPI_WORDS) or _phrase_in(low, UPI_PHRASES)
    rest = words - CASH_WORDS - UPI_WORDS - METHOD_ONLY_EXTRA - POLITE_WORDS - {"google", "phone", "pe", "g", "pay"}
    return bool(method) and not rest


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return dt if dt.tzinfo else None


def build_result(conn: sqlite3.Connection, fields: dict, *, transcript: str, notes: list[str],
                 name_candidates: list[str], amount_candidates: list[int]) -> dict:
    """A transaction card (same shape as /api/interpret) for the given fields."""
    typ = fields.get("type")
    method = fields.get("method")
    amount = fields.get("amount_paise")
    customer = (fields.get("customer_name") or "").strip() or None
    method = "credit" if typ == "credit" else (method if method in ("cash", "upi") else None)
    missing: list[str] = []
    if amount is None:
        missing.append("amount")
    if customer is None and typ in ("credit", "repayment"):
        missing.append("customer")
    if typ is None:
        missing.append("type")
    if typ in ("repayment", "sale") and method is None:
        missing.append("method")
    if fields.get("date_missing"):
        missing.append("date")
    draft = {
        "type": typ, "method": method, "amount_paise": amount, "customer_name": customer,
        "description": fields.get("description"), "occurred_at": fields.get("occurred_at"),
        "customer_id": None, "is_new_customer": False, "similar_customers": [],
        "current_balance_paise": None, "new_balance_paise": None, "warnings": [],
        "possible_duplicate": None,
    }
    if not missing:
        try:
            draft.update(ledger.preview(conn, ledger.TxnInput(
                type=typ, amount_paise=amount, method=method, customer_name=customer,
                description=fields.get("description"), occurred_at=_parse_time(fields.get("occurred_at")),
            )))
        except ledger.LedgerError as exc:
            notes.append(exc.message)
            missing.append("customer" if exc.code.startswith("name") else
                           "amount" if exc.code.startswith("amount") else "type")
    from .assistant import _question  # local import: assistant imports this module
    cands = name_candidates if "customer" in missing else []
    amts = amount_candidates if "amount" in missing else []
    return {
        "kind": "transaction",
        "status": "needs_clarification" if missing else "ready",
        "draft": draft,
        "missing": missing,
        "amount_candidates": amts,
        "name_candidates": cands,
        "question": _question(missing, SimpleNamespace(name_candidates=cands), amts),
        "notes": notes,
        "transcript": transcript,
    }


def _recheck_repayment(conn: sqlite3.Connection, fields: dict, patch: dict, pending: dict,
                       notes: list[str]) -> tuple[str | None, list[int] | None]:
    """An answer gets the same balance check as a first sentence. Returns (question, amounts) and
    clears the detail that has to be asked again."""
    name = (fields.get("customer_name") or "").strip()
    if fields.get("type") != "repayment" or not name or not patch.keys() & {"type", "amount_paise", "customer_name"}:
        return None, None
    missing = pending.get("missing") or []
    customer = ledger.find_customer(conn, name)
    bal = ledger.balance_of(conn, customer["id"]) if customer else 0
    if bal <= 0 and "type" in missing and patch.get("type") == "repayment":
        return None, None  # asked "was this a sale?", answered "repayment": a deliberate advance
    if "amount" in missing and fields.get("amount_paise") \
            and list(pending.get("amount_candidates") or []) == [fields["amount_paise"], bal]:
        return None, None  # asked "₹900 or ₹250?" about this very balance, answered "900"
    from .assistant import _check_money_received  # local import: assistant imports this module
    d = SimpleNamespace(type="repayment", type_reason=None, customer_name=name, missing=[],
                        amount_paise=fields.get("amount_paise"), amount_candidates=None)
    question = _check_money_received(conn, d, notes)
    if question:
        fields.update(type=d.type, amount_paise=d.amount_paise)
    return question, d.amount_candidates


def _unclear(text: str, pending: dict) -> dict:
    question = pending.get("question") or ""
    return {"kind": "reply", "action": "unclear", "text": f"{text} {question}".strip()}


def interpret_reply(conn: sqlite3.Connection, text: str, pending: dict) -> dict:
    text = (text or "").strip()[:500]
    norm = normalise(text)
    low = norm.casefold()
    tokens = tokenize(norm)
    lows = [t.low for t in tokens]
    lowset = set(lows)
    if not tokens:
        return _unclear("I didn't hear an answer.", pending)
    if _phrase_in(low, UNDO_PHRASES):
        return {"kind": "reply", "action": "undo"}
    if pending.get("kind") == "customer":
        # Adding a customer has nothing to fill in: only yes or cancel resolves it.
        command = classify_command(text)
        if command:
            return {"kind": "reply", "action": command}
        name = pending.get("customer_name") or "this customer"
        return _unclear(f"Say “yes” to add {name}, or “cancel”.", pending)
    if pending.get("kind") == "reminder":
        return reminders.interpret_reply(conn, text, pending, classify_command(text))
    if reminders.is_reminder(text):  # "Remind Ramesh" must not put Ramesh's name on the open entry
        return _unclear("Let's finish this entry first. Say “yes” to save it or “cancel”.", pending)

    # A date ("yesterday", "3 December") is read first so its numbers are never an amount.
    when = find_date(norm)
    if when.status == "unclear":
        return _unclear(when.note or "I couldn't tell the day.", pending)
    if when.spans:
        tokens = tokenize(blank(norm, when.spans))
        lows = [t.low for t in tokens]
        lowset = set(lows)

    # A question is not an answer, even if it names a customer or an amount.
    if lows and (lows[0] in QUERY_STARTERS or " ".join(lows[:2]) in QUERY_STARTERS or lowset & INTERROGATIVES):
        return _unclear("Let's finish this entry first. Say “yes” to save it or “cancel”.", pending)

    patch: dict = {}
    notes: list[str] = []
    missing = set(pending.get("missing") or [])
    if when.status == "date":
        patch["occurred_at"] = occurred_at_for(when.day).isoformat()

    # ---- cash / UPI
    upi = bool(lowset & UPI_WORDS) or _phrase_in(low, UPI_PHRASES)
    cash = bool(lowset & CASH_WORDS)
    if upi and cash:
        return _unclear("I heard both cash and UPI.", pending)
    if upi or cash:
        if pending.get("type") == "credit":
            return _unclear("This is an udhaar entry, so it has no cash or UPI. "
                            "If the customer paid you, say “repayment”.", pending)
        patch["method"] = "upi" if upi else "cash"

    # ---- amount
    if lowset & NEGATIVE_WORDS or any(w[:1] in "-−" and w[1:2].isdigit() for w in lows):
        return _unclear("Amounts can't be negative.", pending)
    values: list[Decimal] = []
    for s in find_numbers(tokens):
        after = lows[s.end] if s.end < len(lows) else ""
        before = lows[s.start - 1] if s.start > 0 else ""
        if after in QUANTITY_UNITS or after in ITEMS:
            continue
        # "the first one", "ondu": a small number word is not an amount correction
        has_currency = before in CURRENCY or after in CURRENCY
        if "amount" not in missing and s.value < 10 and not has_currency and not lows[s.start].isdigit():
            continue
        if s.bare_scale and before and not is_keyword(before) \
                and before not in YES_WORDS | NO_WORDS | POLITE_WORDS:
            return _unclear("I may have missed part of the amount.", pending)
        if s.value not in values:
            values.append(s.value)
    if len(values) > 1:
        return _unclear("I heard more than one amount.", pending)
    if values:
        v = values[0]
        if v <= 0 or v != v.quantize(Decimal("0.01")) or v > 1_000_000:
            return _unclear("That isn't a valid amount.", pending)
        if lowset & UNCERTAIN_AMOUNT_WORDS:
            return _unclear("I need the exact amount.", pending)
        patch["amount_paise"] = int(v * 100)

    # ---- entry type
    types = {t for t, words in TYPE_FOR_WORD if lowset & words}
    if len(types) > 1:
        return _unclear("I heard more than one kind of entry.", pending)
    if types:
        patch["type"] = types.pop()
        if patch["type"] == "credit":
            patch.pop("method", None)

    # ---- customer
    known = list(dict.fromkeys([*(pending.get("name_candidates") or []),
                                *(c["name"] for c in ledger.all_customers(conn))]))
    names = match_known_customers(tokens, known, notes)
    if len(names) > 1:
        return _unclear(f"Which one: {' or '.join(names[:3])}?", {})
    if names:
        patch["customer_name"] = names[0]
    elif "customer" in missing:
        words = [t.raw for t in tokens if not is_keyword(t.low) and t.low not in YES_WORDS | NO_WORDS
                 and t.low not in POLITE_WORDS and _looks_like_name(t.raw)]
        if 1 <= len(words) <= 3:
            patch["customer_name"] = " ".join(words)

    # "Did you mean Lakshmi?" → "yes"
    offered = list(pending.get("name_candidates") or [])
    if not patch and "customer" in missing and len(offered) == 1 and classify_command(text) == "confirm" \
            and is_settlement(pending.get("transcript"), known):
        patch["customer_name"] = offered[0]

    # ---- a whole new entry is not an answer
    changed = [k for k, v in patch.items() if pending.get(k) not in (None, "") and pending.get(k) != v]
    if len(changed) >= 2:
        return _unclear("That sounds like a different entry. Say “cancel” first if you want to "
                        "start a new one.", pending)

    if patch:
        fields = {k: pending.get(k) for k in ("type", "method", "amount_paise", "customer_name",
                                              "description", "occurred_at")}
        fields.update(patch)
        fields["date_missing"] = "date" in missing and "occurred_at" not in patch
        settled = None
        if "customer_name" in patch and "amount_paise" not in patch and pending.get("type") == "repayment" \
                and is_settlement(pending.get("transcript"), known):
            # "She cleared her debt" → "Lakshmi", or a corrected name: that customer's own balance
            old = pending.get("customer_name")
            if pending.get("amount_paise") in (None, full_balance(conn, old)[0] if old else None):
                amount, settled = full_balance(conn, patch["customer_name"])
                if not amount:
                    return _unclear(settled, pending)
                fields["amount_paise"] = amount
        question, amounts = _recheck_repayment(conn, fields, patch, pending, notes)
        question = question or settled
        result = build_result(conn, fields, transcript=pending.get("transcript") or text, notes=notes,
                              name_candidates=list(pending.get("name_candidates") or []),
                              amount_candidates=amounts or list(pending.get("amount_candidates") or []))
        if question is None and not patch.keys() & {"type", "amount_paise", "customer_name"} \
                and result["missing"][:1] == (pending.get("missing") or [])[:1]:
            question = pending.get("question")  # "cash" answered; the amount question is still the open one
        if question and result["missing"]:
            result["question"] = question
        return {"kind": "reply", "action": "update", "understood": _describe(patch), "result": result}

    command = classify_command(text)
    if command:
        return {"kind": "reply", "action": command}
    if looks_like_query(text):
        return _unclear("Let's finish this entry first. Say “yes” to save it or “cancel”.", pending)
    return _unclear("Sorry, I didn't understand that answer.", pending)


def _describe(patch: dict) -> str:
    parts = []
    if "amount_paise" in patch:
        parts.append(format_inr(patch["amount_paise"]))
    if "type" in patch:
        parts.append({"credit": "udhaar", "repayment": "repayment", "sale": "sale"}[patch["type"]])
    if "method" in patch:
        parts.append("paid by " + ("UPI" if patch["method"] == "upi" else "cash"))
    if "customer_name" in patch:
        parts.append(f"customer {patch['customer_name']}")
    if "occurred_at" in patch:
        parts.append("dated " + date_label(datetime.fromisoformat(patch["occurred_at"]).astimezone(IST).date()))
    return ", ".join(parts)

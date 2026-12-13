"""Turn a transcript into either a transaction draft (for confirmation) or an
answer computed from the ledger. Nothing here writes to the database."""
from __future__ import annotations

import sqlite3

from . import ledger, reminders
from .money import format_inr
from .conversation import classify_command, is_method_only
from .parser import looks_like_query, parse_new_customer, parse_transaction
from .queries import answer_query
from .settlement import EVERYONE, WHICH_CUSTOMER, did_you_mean, did_you_mean_question, full_balance, settlement_names
from .dates import label as date_label, occurred_at_for, today_ist

COMMAND_TEXT = {
    "confirm": "There is nothing waiting to be confirmed. Say an entry, like “Ramesh took 250 rupees on credit”.",
    "cancel": "There is nothing to cancel.",
    "undo": "Undo the last entry.",
    "answer": "Nothing is waiting for an answer. Say the whole entry, like “Suresh paid 500 rupees by UPI”.",
}
DATE_QUESTION = "Which day was this? Say today, yesterday, or a date like 3 December."
TYPE_LABELS = {"credit": "udhaar (credit)", "repayment": "repayment", "sale": "sale"}


def _question(missing: list[str], draft, amount_candidates: list[int]) -> str:
    if "amount" in missing:
        if len(amount_candidates) == 1:
            return f"Please confirm the exact amount. Was it {format_inr(amount_candidates[0])}?"
        if amount_candidates:
            opts = " or ".join(format_inr(a) for a in amount_candidates[:3])
            return f"I heard more than one amount. Was it {opts}?"
        return "I couldn't catch the amount. How many rupees?"
    if "customer" in missing:
        if len(draft.name_candidates) > 1:
            return f"Which customer — {' or '.join(draft.name_candidates[:3])}?"
        return "Which customer is this for?"
    if "type" in missing:
        return "Is this udhaar (credit), a repayment, or a cash/UPI sale?"
    if "method" in missing:
        return "Was it paid by cash or UPI?"
    if "date" in missing:
        return DATE_QUESTION
    return ""


def _check_money_received(conn: sqlite3.Connection, d, notes: list[str]) -> str | None:
    """Money from a named customer must fit what they actually owe. Never invents a balance:
    an unknown name, a clear khata or more than is owed is asked about, not saved as said."""
    name = d.customer_name
    customer = ledger.find_customer(conn, name)
    if customer is None:
        d.type, d.type_reason = None, None
        d.missing.append("type")
        notes.append(f"{name} is not in your khata, so {name} has no udhaar to repay. If this was a "
                     f"sale, choose Sale: {name} will be added as a new customer.")
        return f"{name} is not in your khata yet. Was this a sale to {name}?"
    bal = ledger.balance_of(conn, customer["id"])
    if bal <= 0:
        d.type, d.type_reason = None, None
        d.missing.append("type")
        notes.append(f"{customer['name']} owes nothing right now. Choose Sale if {customer['name']} "
                     "bought something, or Repayment to keep it as an advance.")
        return f"{customer['name']} owes nothing right now. Was this a sale?"
    if d.type == "repayment" and d.amount_paise and d.amount_paise > bal:
        paid = d.amount_paise
        d.amount_paise = None
        d.amount_candidates = [paid, bal]
        d.missing.append("amount")
        who = customer["name"]
        notes.append(f"If {format_inr(paid)} is right, the extra {format_inr(paid - bal)} stays with you as "
                     f"an advance for {who}.")
        return f"{who} owes {format_inr(bal)}. Did {who} pay {format_inr(paid)} or {format_inr(bal)}?"
    return None


def customer_card(conn: sqlite3.Connection, names: list[str], text: str) -> dict:
    """'Add a new customer named Ravi': a card that only adds the customer, after a yes."""
    if not names:
        return {"kind": "not_understood", "transcript": text,
                "text": "Please say the customer's name too, like “Add a new customer named Ravi”."}
    if len(names) > 1:
        return {"kind": "not_understood", "transcript": text,
                "text": "Please add one customer at a time, like “Add a new customer named Ravi”."}
    try:
        name = ledger.clean_name(names[0])
    except ledger.LedgerError as exc:
        return {"kind": "not_understood", "transcript": text, "text": exc.message}
    existing = ledger.find_customer(conn, name)
    if existing:
        bal = ledger.balance_of(conn, existing["id"])
        owes = f" {existing['name']} owes you {format_inr(bal)}." if bal > 0 else ""
        return {"kind": "answer", "intent": "customer_exists", "transcript": text,
                "text": f"{existing['name']} is already in your khata, so I didn't add it again.{owes}"}
    similar = ledger.similar_customers(conn, name)
    notes = []
    if similar:
        others = " or ".join(c["name"] for c in similar)
        notes.append(f"You already have {others}. Add {name} only if this is a different person.")
        question = f"You already have {others}. Add {name} as a different customer?"
    else:
        question = f"Add {name} as a new customer? No money will be recorded."
    return {"kind": "customer", "status": "ready", "customer_name": name, "similar_customers": similar,
            "question": question, "notes": notes, "transcript": text}


def interpret(conn: sqlite3.Connection, text: str) -> dict:
    text = (text or "").strip()
    if not text:
        return {"kind": "not_understood", "text": "I didn't hear anything. Please try again."}
    if len(text) > 500:
        text = text[:500]
    # A bare "yes" / "cancel" / "undo" / "cash" with no card waiting is a command, not an entry.
    command = classify_command(text)
    if command or is_method_only(text):
        return {"kind": "command", "command": command or "answer", "text": COMMAND_TEXT[command or "answer"],
                "transcript": text}
    is_add, names = parse_new_customer(text)
    if is_add:
        return customer_card(conn, names, text)
    reminder = reminders.interpret(conn, text)
    if reminder:
        return reminder
    known = [c["name"] for c in ledger.all_customers(conn)]
    settled = settlement_names(text, known)
    if settled is None and looks_like_query(text):
        return answer_query(conn, text)

    d = parse_transaction(text if settled is None else settled, known)
    notes = list(d.notes)

    question = None
    inferred = None
    if settled is not None:  # "Lakshmi cleared her balance": the amount is what Lakshmi really owes
        everyone = set(text.casefold().split()) & EVERYONE
        name = None if everyone else d.customer_name
        d.type, d.type_reason, d.customer_name, d.missing = "repayment", None, name, []
        other = did_you_mean(conn, name) if name else None
        if other:
            question = did_you_mean_question(conn, name, other)
            d.customer_name, d.name_candidates = None, [other]
            d.missing += ["amount", "customer"]
        elif name:
            d.amount_paise, question = full_balance(conn, name)
            if not d.amount_paise:
                return {"kind": "answer", "intent": "settlement", "transcript": text, "text": question}
        else:
            question = WHICH_CUSTOMER
            d.missing += ["amount", "customer"]
        if not d.method:
            d.missing.append("method")
    # "Suresh paid 500 through UPI": repayment if Suresh owes money, else a sale.
    if d.type is None and d.type_reason == "payment":
        customer = ledger.find_customer(conn, d.customer_name) if d.customer_name else None
        bal = ledger.balance_of(conn, customer["id"]) if customer else 0
        if customer and bal > 0:
            d.type = "repayment"
            inferred = (f"Treated as a repayment because {customer['name']} owes {format_inr(bal)}. "
                        "Change it if this was a new sale.")
            notes.append(inferred)
        elif d.customer_name:
            question = _check_money_received(conn, d, notes)  # unknown or owes nothing: ask
        else:
            d.type = "sale"  # "received 500 by UPI": a walk-in sale
        if "customer" in d.missing and d.type == "sale" and not d.name_candidates:
            d.missing.remove("customer")
    # Any repayment, said or inferred, with or without an amount yet: check it against the real balance
    if d.type == "repayment" and question is None and d.customer_name:
        question = _check_money_received(conn, d, notes)
        if question and inferred in notes:
            notes.remove(inferred)  # the question already says what is owed: one message, not three

    if d.type in ("credit", "repayment") and not d.customer_name and "customer" not in d.missing:
        d.missing.append("customer")

    draft = {
        "type": d.type,
        "method": d.method,
        "amount_paise": d.amount_paise,
        "customer_name": d.customer_name,
        "description": d.description,
        "occurred_at": None,
        "customer_id": None,
        "is_new_customer": False,
        "similar_customers": [],
        "current_balance_paise": None,
        "new_balance_paise": None,
        "warnings": [],
        "possible_duplicate": None,
    }
    when = None
    if d.date_status == "date" and d.day != today_ist():
        when = occurred_at_for(d.day)
        draft["occurred_at"] = when.isoformat()
        notes.append(f"Dated {date_label(d.day)}, as you said.")

    missing = list(dict.fromkeys(d.missing))
    if d.date_status == "unclear":
        missing.append("date")  # never quietly dated today
    if not missing:
        try:
            prev = ledger.preview(conn, ledger.TxnInput(
                type=d.type, amount_paise=d.amount_paise, method=d.method,
                customer_name=d.customer_name, description=d.description,
                occurred_at=when,
            ))
            draft.update(prev)
        except ledger.LedgerError as exc:
            notes.append(exc.message)
            if exc.code.startswith("name"):
                missing.append("customer")
            elif exc.code.startswith("amount"):
                missing.append("amount")
            else:
                missing.append("type")

    # A name on its own is not a transaction: require an amount or a transaction word.
    nothing_found = d.amount_paise is None and not d.amount_candidates and d.type is None \
        and d.type_reason is None and question is None
    if nothing_found:
        return {
            "kind": "not_understood",
            "text": "Sorry, I couldn't understand that as an entry or a question. Try: "
                    "“Ramesh took 250 rupees on credit”.",
            "transcript": text,
        }
    return {
        "kind": "transaction",
        "status": "needs_clarification" if missing else "ready",
        "draft": draft,
        "missing": missing,
        "amount_candidates": d.amount_candidates,
        "name_candidates": d.name_candidates if "customer" in missing else [],
        "question": question if question and missing else _question(missing, d, d.amount_candidates),
        "notes": notes,
        "transcript": text,
    }

"""Turn a transcript into either a transaction draft (for confirmation) or an
answer computed from the ledger. Nothing here writes to the database."""
from __future__ import annotations

import sqlite3
from datetime import timedelta

from . import ledger
from .money import format_inr
from .conversation import classify_command, is_method_only
from .parser import looks_like_query, parse_transaction
from .queries import answer_query
from .timeutil import now_utc

COMMAND_TEXT = {
    "confirm": "There is nothing waiting to be confirmed. Say an entry, like “Ramesh took 250 rupees on credit”.",
    "cancel": "There is nothing to cancel.",
    "undo": "Undo the last entry.",
    "answer": "Nothing is waiting for an answer. Say the whole entry, like “Suresh paid 500 rupees by UPI”.",
}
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
    return ""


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
    if looks_like_query(text):
        return answer_query(conn, text)

    known = [c["name"] for c in ledger.all_customers(conn)]
    d = parse_transaction(text, known)
    notes = list(d.notes)

    # "Suresh paid 500 through UPI": repayment if Suresh owes money, else a sale.
    if d.type is None and d.type_reason == "payment":
        customer = ledger.find_customer(conn, d.customer_name) if d.customer_name else None
        bal = ledger.balance_of(conn, customer["id"]) if customer else 0
        if customer and bal > 0:
            d.type = "repayment"
            notes.append(f"Recorded as a repayment because {customer['name']} owes {format_inr(bal)}. "
                         "Change it if this was a new sale.")
        else:
            d.type = "sale"
            if d.customer_name:
                notes.append(f"{d.customer_name} has no outstanding udhaar, so this is recorded as a sale.")
        if "customer" in d.missing and d.type == "sale" and not d.name_candidates:
            d.missing.remove("customer")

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
    if d.yesterday:
        draft["occurred_at"] = (now_utc() - timedelta(days=1)).isoformat()
        notes.append("Dated yesterday, as you said.")

    missing = list(dict.fromkeys(d.missing))
    if not missing:
        try:
            prev = ledger.preview(conn, ledger.TxnInput(
                type=d.type, amount_paise=d.amount_paise, method=d.method,
                customer_name=d.customer_name, description=d.description,
                occurred_at=(now_utc() - timedelta(days=1)) if d.yesterday else None,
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
        and d.type_reason is None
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
        "question": _question(missing, d, d.amount_candidates),
        "notes": notes,
        "transcript": text,
    }

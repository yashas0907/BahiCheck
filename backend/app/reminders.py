"""Balance reminders on WhatsApp.

A reminder never touches the ledger: it reads the live balance and writes only `customer_contacts` and
`whatsapp_reminders`. Preparing one writes nothing. Sending needs the shopkeeper's yes to exactly the
customer, number, balance and message on the card, checked again here at the moment of sending."""
from __future__ import annotations

import re
import sqlite3
from urllib.parse import quote

from . import ledger, whatsapp
from .db import write_tx
from .ledger import LedgerError
from .money import format_inr
from .parser import (ENGLISH_PAID, TOOK_WORDS, _is_negated, _looks_like_name, find_numbers, is_keyword,
                     match_known_customers, normalise, tokenize)
from .timeutil import iso_ist, now_utc, to_ts

# How far a message has got. An update only ever moves it forward, whatever order webhooks arrive in.
# 'delivered' and 'read' outrank 'failed': they are proof that the message arrived.
RANK = {"pending": 0, "submitted": 1, "sent": 2, "failed": 3, "delivered": 4, "read": 5}
REPEAT_HOURS = 24
NO_ANSWER = ("WhatsApp didn't answer, so I don't know whether this was sent. "
             "Check with the customer before sending another.")


# ----------------------------------------------------------- phone, consent --

def clean_phone(raw: str) -> str:
    """An Indian mobile number as 91XXXXXXXXXX. Never guesses a missing or extra digit."""
    text = re.sub(r"[\s().\-]", "", (raw or "").strip())
    m = re.fullmatch(r"(?:\+91|91|0)?([6-9][0-9]{9})", text)
    if not m or len(set(m.group(1))) == 1:
        raise LedgerError("Enter a 10-digit Indian mobile number.", "phone_invalid")
    return "91" + m.group(1)


def show_phone(phone: str) -> str:
    return f"+91 {phone[2:7]} {phone[7:]}"


def get_contact(conn: sqlite3.Connection, customer_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM customer_contacts WHERE customer_id = ?", (customer_id,)).fetchone()
    return dict(row) if row else None


def show_contact(conn: sqlite3.Connection, customer_id: int) -> dict:
    get_customer(conn, customer_id)
    contact = get_contact(conn, customer_id)
    return {"phone": show_phone(contact["phone"]) if contact else None,
            "consent": bool(contact and contact["consent_at"])}


def get_customer(conn: sqlite3.Connection, customer_id: int) -> dict:
    customer = ledger.get_customer(conn, customer_id)
    if customer is None:
        raise LedgerError("This customer doesn't exist.", "customer_not_found", 404)
    return customer


def save_contact(conn: sqlite3.Connection, customer_id: int, phone: str, consent: bool) -> None:
    """The shopkeeper's record that this customer gave this number and agreed to reminders on it.
    A yes belongs to one number: a different number needs its own."""
    number, now = clean_phone(phone), to_ts(now_utc())
    with write_tx(conn):
        get_customer(conn, customer_id)
        old = get_contact(conn, customer_id)
        since = old["consent_at"] if old and old["phone"] == number and old["consent_at"] else now
        conn.execute(
            """INSERT INTO customer_contacts (customer_id, phone, consent_at, updated_at) VALUES (?, ?, ?, ?)
               ON CONFLICT (customer_id) DO UPDATE SET phone = excluded.phone, consent_at = excluded.consent_at,
                                                       updated_at = excluded.updated_at""",
            (customer_id, number, since if consent else None, now))


def delete_contact(conn: sqlite3.Connection, customer_id: int) -> None:
    with write_tx(conn):
        conn.execute("DELETE FROM customer_contacts WHERE customer_id = ?", (customer_id,))


# ------------------------------------------------------------------ records --

def _row(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"], "customer_id": row["customer_id"], "customer_name": row["customer_name"],
        "phone": show_phone(row["phone"]), "balance_paise": row["balance_paise"], "message": row["message"],
        "channel": row["channel"], "state": row["state"], "error": row["error"],
        "created_at": iso_ist(row["created_at"]), "updated_at": iso_ist(row["updated_at"]),
    }


def get_reminder(conn: sqlite3.Connection, reminder_id: int) -> dict:
    row = conn.execute("SELECT * FROM whatsapp_reminders WHERE id = ?", (reminder_id,)).fetchone()
    if row is None:
        raise LedgerError("This reminder doesn't exist.", "reminder_not_found", 404)
    return _row(row)


def list_reminders(conn: sqlite3.Connection, customer_id: int, limit: int = 20) -> list[dict]:
    get_customer(conn, customer_id)
    return [_row(r) for r in conn.execute(
        "SELECT * FROM whatsapp_reminders WHERE customer_id = ? ORDER BY id DESC LIMIT ?", (customer_id, limit))]


def _recent(conn: sqlite3.Connection, customer_id: int) -> dict | None:
    """The last reminder of the past day that went out, or may have."""
    row = conn.execute(
        "SELECT * FROM whatsapp_reminders WHERE customer_id = ? AND state <> 'failed' AND created_at > ? "
        "ORDER BY id DESC LIMIT 1", (customer_id, to_ts(now_utc()) - REPEAT_HOURS * 3600)).fetchone()
    return _row(row) if row else None


# ------------------------------------------------------------------ prepare --

def _ask_customer(text: str, question: str, candidates: list[str]) -> dict:
    return {"kind": "reminder", "status": "needs_customer", "customer": None, "balance_paise": None,
            "message": None, "phone": None, "channel": None, "recent": None, "question": question,
            "notes": [], "name_candidates": candidates, "transcript": text}


def prepare(conn: sqlite3.Connection, customer: dict, text: str = "", notes: list[str] | None = None) -> dict:
    """The card: who, which number, the exact message. Writes nothing."""
    who, bal = customer["name"], ledger.balance_of(conn, customer["id"])
    if bal <= 0:
        return {"kind": "answer", "intent": "reminder", "transcript": text,
                "text": f"{who} owes nothing right now, so there is nothing to remind {who} about."}
    s, contact, notes = whatsapp.settings(), get_contact(conn, customer["id"]), list(notes or [])
    recent = _recent(conn, customer["id"])
    channel = "api" if s.configured else "manual"
    phone = contact["phone"] if contact else None
    if phone:
        shared = [r["name"] for r in conn.execute(
            "SELECT c.name FROM customer_contacts k JOIN customers c ON c.id = k.customer_id "
            "WHERE k.phone = ? AND k.customer_id <> ?", (phone, customer["id"]))]
        if shared:
            notes.append(f"This number is also saved for {' and '.join(shared)}. Check that it is right.")
    owes = f"{who} owes {format_inr(bal)}."
    if not phone:
        status, question = "needs_contact", f"{owes} What is {who}'s WhatsApp number?"
    elif not contact["consent_at"]:
        status, question = "needs_contact", f"{owes} Has {who} agreed to get reminders on WhatsApp?"
    else:
        status = "ready"
        question = f"{owes} Shall I send this reminder?" if channel == "api" else \
            f"{owes} Shall I prepare this reminder for you to send on WhatsApp yourself?"
        if recent:
            did = "prepared a reminder for" if recent["channel"] == "manual" else "reminded"
            question = f"You already {did} {who} in the last day. {question}"
    return {
        "kind": "reminder", "status": status, "customer": {"id": customer["id"], "name": who},
        "balance_paise": bal, "message": whatsapp.render(s.message, who, format_inr(bal)),
        "phone": show_phone(phone) if phone else None, "channel": channel, "recent": recent,
        "question": question, "notes": notes, "name_candidates": [], "transcript": text,
    }


# ------------------------------------------------------------------- speech --

_REMIND = re.compile(r"\bremind(?:er|ers)?\b|\byaad dila|\bnenapis|ರಿಮೈಂಡರ್|ನೆನಪಿಸಿ|रिमाइंडर")
_WHATSAPP = re.compile(r"\bwh?at'?s ?app\b|ವಾಟ್ಸಾಪ್|ವಾಟ್ಸಪ್|व्हाट्सएप|व्हाट्सऐप")
_SEND = {"send", "message", "msg", "text", "bhejo", "bhej", "bhejna", "kalisi", "kalsi", "kaluhisi",
         "ಕಳಿಸಿ", "ಕಳುಹಿಸಿ", "भेजो"}
_ASKS = {"did", "has", "have", "was", "is", "when"}
_EVERYONE = {"everyone", "everybody", "all", "sab", "sabko", "ellarigu", "ellaru", "customers"}
_STOP = {"don't", "dont", "beda", "mat", "nahi", "cancel", "stop"}
_ABOUT = _SEND | _ASKS | _EVERYONE | _STOP | {
    "remind", "reminder", "reminders", "whatsapp", "whats", "app", "what's", "what'sapp", "watsapp", "dilao",
    "dila", "yaad", "nenapisi", "his", "her", "their", "him", "them", "balance", "payment", "pending", "about",
    "please", "a", "an", "the", "to", "on", "in", "for", "of", "with", "by", "via", "customer", "me", "my", "now",
    "today", "i", "you", "can", "could", "money", "due", "dues", "udhaar", "khata", "pe", "par", "ko", "ge", "ka",
    "ki", "karo", "kar", "do", "maadi", "madi", "that", "he", "she", "owes", "amount", "and", "again", "polite",
    "ರಿಮೈಂಡರ್", "ನೆನಪಿಸಿ", "ವಾಟ್ಸಾಪ್", "ವಾಟ್ಸಪ್", "ನಲ್ಲಿ", "रिमाइंडर", "व्हाट्सएप", "व्हाट्सऐप"}


def is_reminder(text: str) -> bool:
    low = " ".join((text or "").casefold().replace("’", "'").split())
    words = {w.strip(".,!?") for w in low.split()}
    return bool(_REMIND.search(low) or _WHATSAPP.search(low) and (words & _SEND or _WHATSAPP.match(low)))


def interpret(conn: sqlite3.Connection, text: str) -> dict | None:
    """'Send Ramesh a WhatsApp reminder' → a card. None when the sentence is not about a reminder.
    The customer is never guessed, and the amount is always the real balance."""
    if not is_reminder(text):
        return None
    tokens = tokenize(normalise(text))
    lows = [t.low for t in tokens]
    words = set(lows)

    def answer(message: str) -> dict:
        return {"kind": "answer", "intent": "reminder", "transcript": text, "text": message}

    if re.search(r"\bremind me\b", text.casefold()):
        return answer("I can't set reminders for you. I can remind a customer about their balance, "
                      "like “Remind Ramesh”.")
    if _is_negated(lows) or words & _STOP:
        return answer("Okay. No reminder was prepared or sent.")
    numbers = [n.value for n in find_numbers(tokens)]
    if numbers and words & (TOOK_WORDS | ENGLISH_PAID | {"gave"}):
        return answer("I can do one thing at a time, so nothing was saved or sent. Say the entry first. "
                      "Then ask for the reminder.")
    notes: list[str] = []
    names = match_known_customers(tokens, [c["name"] for c in ledger.all_customers(conn)], notes)
    if not names and words & _EVERYONE:
        return answer("I can remind one customer at a time. Say a name, like “Remind Ramesh”.")
    if len(names) > 1:
        return _ask_customer(text, f"Which customer should I remind: {' or '.join(names[:3])}?", names[:3])
    if not names:
        spoken = " ".join(t.raw for t in tokens if t.low not in _ABOUT and not is_keyword(t.low)
                          and _looks_like_name(t.raw))
        similar = [c["name"] for c in ledger.similar_customers(conn, spoken)] if spoken else []
        if similar:
            return _ask_customer(text, f"{spoken} is not in your khata. Did you mean {' or '.join(similar)}?", similar)
        lead = f"{spoken} is not in your khata. " if spoken else ""
        return _ask_customer(text, f"{lead}Which customer should I remind?", [])
    customer = ledger.find_customer(conn, names[0])
    if lows[0] in _ASKS:
        last = list_reminders(conn, customer["id"], 1)
        return answer(_status_sentence(customer["name"], last[0] if last else None))
    bal = ledger.balance_of(conn, customer["id"])
    wrong = next((int(n * 100) for n in numbers if 0 < n <= 1_000_000 and int(n * 100) != bal), None)
    if bal > 0 and wrong:
        notes.append(f"You said {format_inr(wrong)}, but {customer['name']} owes {format_inr(bal)}. "
                     "The reminder uses the real balance.")
    return prepare(conn, customer, text, notes)


def _status_sentence(who: str, r: dict | None) -> str:
    if r is None:
        return f"No reminder has been prepared for {who}."
    return f"Last reminder for {who}: " + {
        "manual": "prepared for you to send yourself. I can't see whether you sent it.",
        "pending": "I don't know whether WhatsApp sent it.",
        "submitted": "given to WhatsApp, but not confirmed as sent yet.",
        "sent": "sent by WhatsApp, but not confirmed as delivered yet.",
        "delivered": "delivered.", "read": "delivered and read.",
        "failed": "it failed and was not delivered."}[r["state"]]


def interpret_reply(conn: sqlite3.Connection, text: str, pending: dict, command: str | None) -> dict:
    """An answer to the open reminder card: yes, cancel, or another customer. Never writes."""
    if command in ("cancel", "undo"):
        return {"kind": "reply", "action": command}
    tokens = tokenize(normalise(text))
    lows = [t.low for t in tokens]
    missing = pending.get("missing") or []
    offered = list(pending.get("name_candidates") or [])
    question = pending.get("question") or "Shall I send this reminder?"
    notes: list[str] = []
    names = match_known_customers(tokens, [c["name"] for c in ledger.all_customers(conn)], notes)
    if "customer" in missing and command == "confirm" and len(offered) == 1:
        names = offered
    if len(names) > 1:
        return {"kind": "reply", "action": "unclear", "text": f"Which one: {' or '.join(names[:3])}?"}
    if _is_negated(lows) or set(lows) & _STOP:  # "don't send it", but "not Ramesh" is not a clear answer
        return {"kind": "reply", "action": "unclear", "text": f"Nothing was sent. {question}"} if names else \
            {"kind": "reply", "action": "cancel"}
    customer = ledger.find_customer(conn, names[0]) if names else None
    if customer and customer["name"] != pending.get("customer_name"):
        result = prepare(conn, customer, pending.get("transcript") or text, notes)
        if result["kind"] == "answer":
            return {"kind": "reply", "action": "unclear", "text": result["text"]}
        return {"kind": "reply", "action": "update", "understood": customer["name"], "result": result}
    said_send = set(lows) & {"send", "bhejo", "kalisi", "ಕಳಿಸಿ"} and len(lows) <= 4 and not find_numbers(tokens)
    if (command == "confirm" or said_send) and not missing:
        return {"kind": "reply", "action": "confirm"}
    return {"kind": "reply", "action": "unclear", "text": question if missing else f"I didn't catch that. {question}"}


# --------------------------------------------------------------------- send --

def send(conn: sqlite3.Connection, *, customer_id: int, client_request_id: str, channel: str, phone: str,
         message: str, expected_balance_paise: int, confirm_repeat: bool) -> tuple[dict, bool]:
    """After the shopkeeper's yes. Returns (reminder, duplicate). The record is committed as 'pending'
    before WhatsApp is called, so a second tap, a retry or a crash can never send it twice."""
    number, s, now = clean_phone(phone), whatsapp.settings(), to_ts(now_utc())
    with write_tx(conn):
        row = conn.execute("SELECT * FROM whatsapp_reminders WHERE client_request_id = ?",
                           (client_request_id,)).fetchone()
        if row:
            if row["customer_id"] != customer_id or row["phone"] != number or row["channel"] != channel:
                raise LedgerError("This request was already used for a different reminder.", "request_reused", 409)
            return _row(row), True
        who, bal = get_customer(conn, customer_id)["name"], ledger.balance_of(conn, customer_id)
        contact = get_contact(conn, customer_id)
        if bal <= 0 or bal != expected_balance_paise or contact is None or contact["phone"] != number \
                or channel != ("api" if s.configured else "manual") \
                or message != whatsapp.render(s.message, who, format_inr(bal)):
            raise LedgerError("Something changed while this reminder was open, so nothing was sent. "
                              "Please check it again.", "reminder_changed", 409)
        if not contact["consent_at"]:
            raise LedgerError(f"{who} has not agreed to WhatsApp reminders. Nothing was sent.", "no_consent", 409)
        if _recent(conn, customer_id) and not confirm_repeat:
            raise LedgerError(f"You already reminded {who} in the last day. Nothing more was sent.",
                              "recently_reminded", 409)
        reminder_id = conn.execute(
            """INSERT INTO whatsapp_reminders (customer_id, customer_name, phone, balance_paise, message, channel,
                                               state, client_request_id, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (customer_id, who, number, bal, message, channel, "pending" if channel == "api" else "manual",
             client_request_id, now, now)).lastrowid
    if channel == "manual":
        return get_reminder(conn, reminder_id), False
    try:
        message_id = whatsapp.send_template(s, to=number, name=who, balance=format_inr(bal),
                                            reference=client_request_id)
    except whatsapp.NotSent as exc:
        _advance(conn, reminder_id, "failed", code=exc.code, error=exc.message)
    except whatsapp.NoAnswer:
        with write_tx(conn):
            conn.execute("UPDATE whatsapp_reminders SET error = ? WHERE id = ? AND state = 'pending'",
                         (NO_ANSWER, reminder_id))
    else:
        _advance(conn, reminder_id, "submitted", message_id=message_id)
    return get_reminder(conn, reminder_id), False


def manual_link(reminder: dict) -> str | None:
    """Opens WhatsApp with the message filled in. The shopkeeper presses Send there, not BahiCheck."""
    if reminder["channel"] != "manual":
        return None
    return f"https://wa.me/{clean_phone(reminder['phone'])}?text={quote(reminder['message'], safe='')}"


def _advance(conn: sqlite3.Connection, reminder_id: int, state: str, *, message_id: str | None = None,
             code: str | None = None, error: str | None = None) -> bool:
    """Move a reminder forward, never back. A webhook can arrive before the send call returns."""
    with write_tx(conn):
        row = conn.execute("SELECT state FROM whatsapp_reminders WHERE id = ? AND channel = 'api'",
                           (reminder_id,)).fetchone()
        if row is None:
            return False
        if message_id:
            conn.execute("UPDATE whatsapp_reminders SET wa_message_id = COALESCE(wa_message_id, ?) WHERE id = ?",
                         (message_id, reminder_id))
        if RANK[state] <= RANK[row["state"]]:
            return False
        conn.execute("UPDATE whatsapp_reminders SET state = ?, error_code = ?, error = ?, updated_at = ? "
                     "WHERE id = ?", (state, code, error, to_ts(now_utc()), reminder_id))
        return True


def apply_statuses(conn: sqlite3.Connection, statuses: list[dict]) -> int:
    """Signed delivery updates from WhatsApp. Repeated, late or unknown ones change nothing."""
    changed = 0
    for st in statuses:
        row = conn.execute("SELECT id FROM whatsapp_reminders WHERE wa_message_id = ?", (st["id"],)).fetchone()
        if row is None and st["reference"]:  # our send call never got its answer
            row = conn.execute("SELECT id FROM whatsapp_reminders WHERE channel = 'api' AND wa_message_id IS NULL "
                               "AND client_request_id = ?", (st["reference"],)).fetchone()
        if row:
            error = "WhatsApp could not deliver this message." if st["state"] == "failed" else None
            changed += _advance(conn, row["id"], st["state"], message_id=st["id"] or None, code=st["code"],
                                error=error)
    return changed

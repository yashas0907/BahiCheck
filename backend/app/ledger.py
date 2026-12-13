"""Ledger business logic: customers, append-only transactions, balances.

Outstanding balance of a customer =
    sum(active credit entries) - sum(active repayment entries)
Ordinary cash/UPI sales never change a customer's balance.
"""
from __future__ import annotations

import difflib
import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta

from .db import write_tx
from .money import AmountError, format_inr, validate_paise
from .timeutil import iso_ist, now_utc, period_range, to_ts
from .translit import phonetic_key

TXN_TYPES = ("credit", "repayment", "sale")
METHODS = ("credit", "cash", "upi")
SOURCES = ("voice", "text", "manual", "sample")

_ZW = dict.fromkeys(map(ord, "‌‍﻿"), None)


class LedgerError(Exception):
    """Validation or business-rule error with a user-presentable message."""

    def __init__(self, message: str, code: str = "invalid", status: int = 422, extra: dict | None = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status
        self.extra = extra or {}


# ---------------------------------------------------------------- customers --

def clean_name(raw: str) -> str:
    """Normalise a customer name for display; raise LedgerError if invalid."""
    if raw is None:
        raise LedgerError("Customer name is required", "name_required")
    name = unicodedata.normalize("NFC", str(raw)).translate(_ZW)
    name = re.sub(r"\s+", " ", name).strip(" .,-'")
    if not name:
        raise LedgerError("Customer name is required", "name_required")
    if len(name) > 40:
        raise LedgerError("Customer name is too long (max 40 characters)", "name_invalid")
    for ch in name:
        cat = unicodedata.category(ch)
        if not (cat[0] in ("L", "M") or ch in " .'-"):
            raise LedgerError("Customer name can only contain letters", "name_invalid")
    if name.isascii():
        name = " ".join(p[:1].upper() + p[1:] for p in name.split(" "))
    return name


def name_key(name: str) -> str:
    return clean_name(name).casefold()


def row_to_customer(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "name": row["name"], "is_sample": bool(row["is_sample"])}


def find_customer(conn: sqlite3.Connection, name: str) -> dict | None:
    try:
        key = name_key(name)
    except LedgerError:
        return None
    row = conn.execute("SELECT * FROM customers WHERE name_key = ?", (key,)).fetchone()
    return row_to_customer(row) if row else None


def get_customer(conn: sqlite3.Connection, customer_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
    return row_to_customer(row) if row else None


def all_customers(conn: sqlite3.Connection) -> list[dict]:
    return [row_to_customer(r) for r in conn.execute("SELECT * FROM customers ORDER BY name")]


def similar_customers(conn: sqlite3.Connection, name: str, limit: int = 3) -> list[dict]:
    try:
        key = name_key(name)
    except LedgerError:
        return []
    customers = all_customers(conn)
    # The same-sounding name in either script (ರಮೇಶ್ / Ramesh, Laxmi / Lakshmi) comes first: it is
    # the likely same person (likely_same_customers). Only ever shown; customers are never merged.
    out = likely_same_customers(conn, name)[:limit]
    keys = {c["name"].casefold(): c for c in customers}
    for m in difflib.get_close_matches(key, list(keys), n=limit, cutoff=0.8):
        if len(out) < limit and m != key and keys[m] not in out:
            out.append(keys[m])
    # "Ramesh Kumar" when "Ramesh" is saved (or the other way round)
    words = set(key.split())
    for c in customers:
        other = set(c["name"].casefold().split())
        if len(out) < limit and c not in out and other != words and (words & other) \
                and (len(words) > 1 or len(other) > 1):
            out.append(c)
    return out


def likely_same_customers(conn: sqlite3.Connection, name: str) -> list[dict]:
    """Saved customers whose name sounds the same as `name`, in either script: ರವಿ / Ravi / Raavi,
    ಲಕ್ಷ್ಮಿ / Lakshmi / Laxmi. Adding one of these as a new customer needs an explicit
    "this is a different person" from the shopkeeper."""
    try:
        key = name_key(name)
    except LedgerError:
        return []
    pk = phonetic_key(name)
    if len(pk) < 3:
        return []
    return [c for c in all_customers(conn)
            if c["name"].casefold() != key and phonetic_key(c["name"]) == pk]


def _check_not_same_person(conn: sqlite3.Connection, name: str, confirmed_different: bool) -> None:
    if confirmed_different:
        return
    same = likely_same_customers(conn, name)
    if same:
        others = " or ".join(c["name"] for c in same)
        raise LedgerError(f"{name} sounds like {others}, who is already in your khata. Confirm that "
                          f"{name} is a different person before adding.", "similar_customer", 409,
                          {"similar_customers": same})


def _create_customer(conn: sqlite3.Connection, name: str, is_sample: bool = False) -> dict:
    display = clean_name(name)
    cur = conn.execute(
        "INSERT INTO customers (name, name_key, is_sample, created_at) VALUES (?, ?, ?, ?)",
        (display, display.casefold(), int(is_sample), to_ts(now_utc())),
    )
    return {"id": cur.lastrowid, "name": display, "is_sample": is_sample}


def create_customer(conn: sqlite3.Connection, name: str, confirm_different: bool = False) -> dict:
    """Add a customer with no entries (no zero-value transaction is ever written).

    An existing customer with the same name is never duplicated: that is a 409 carrying the
    existing customer, so a repeated "yes" is harmless. A same-sounding name in either script
    (ರವಿ when Ravi exists) is a 409 too, unless the shopkeeper confirmed a different person.
    """
    display = clean_name(name)
    with write_tx(conn):
        existing = find_customer(conn, display)
        if existing:
            raise LedgerError(f"{existing['name']} is already in your khata.", "customer_exists", 409,
                              {"customer": existing})
        _check_not_same_person(conn, display, confirm_different)
        return _create_customer(conn, display)


# ------------------------------------------------------------- transactions --

def balance_of(conn: sqlite3.Connection, customer_id: int) -> int:
    row = conn.execute(
        """SELECT COALESCE(SUM(CASE type WHEN 'credit' THEN amount_paise
                                           WHEN 'repayment' THEN -amount_paise
                                           ELSE 0 END), 0) AS bal
           FROM active_transactions WHERE customer_id = ?""",
        (customer_id,),
    ).fetchone()
    return int(row["bal"])


@dataclass
class TxnInput:
    type: str
    amount_paise: int
    method: str | None = None
    customer_name: str | None = None
    description: str | None = None
    source: str = "manual"
    transcript: str | None = None
    occurred_at: datetime | None = None
    client_request_id: str | None = None
    allow_new_customer: bool = False
    confirm_different_customer: bool = False   # a same-sounding customer exists; shopkeeper said "different"
    expected_balance_paise: int | None = None  # the balance the card showed; a repayment is refused if it changed
    # Yes to keeping the extra as an advance, for exactly this entry:
    # {customer_name, amount_paise, advance_paise, client_request_id}
    advance_confirmation: dict | None = None
    is_sample: bool = False


def _clean_text(value: str | None, max_len: int) -> str | None:
    if value is None:
        return None
    value = re.sub(r"[\x00-\x1f\x7f]", " ", str(value))
    value = re.sub(r"\s+", " ", value).strip()
    return value[:max_len] or None


def normalise_input(t: TxnInput) -> TxnInput:
    """Validate a transaction draft. Raises LedgerError with a clear message."""
    if t.type not in TXN_TYPES:
        raise LedgerError("Transaction type must be credit, repayment or sale", "type_invalid")
    try:
        validate_paise(t.amount_paise)
    except AmountError as exc:
        raise LedgerError(str(exc), "amount_invalid") from exc
    if t.type == "credit":
        if t.method not in (None, "credit"):
            raise LedgerError("Udhaar (credit) entries have no cash/UPI payment method", "method_invalid")
        t.method = "credit"
    elif t.method not in ("cash", "upi"):
        raise LedgerError("Payment method must be cash or UPI", "method_required")
    if t.source not in SOURCES:
        raise LedgerError("Invalid source", "source_invalid")
    if t.customer_name is not None and not str(t.customer_name).strip():
        t.customer_name = None
    if t.type in ("credit", "repayment") and not t.customer_name:
        raise LedgerError("Customer name is required for udhaar and repayments", "name_required")
    if t.customer_name:
        t.customer_name = clean_name(t.customer_name)
    t.description = _clean_text(t.description, 120)
    t.transcript = _clean_text(t.transcript, 500)
    now = now_utc()
    if t.occurred_at is None:
        t.occurred_at = now
    elif t.occurred_at.tzinfo is None:
        raise LedgerError("Transaction time must include a timezone", "time_invalid")
    elif t.occurred_at > now + timedelta(minutes=5):
        raise LedgerError("Transaction time cannot be in the future", "time_invalid")
    elif t.occurred_at < now - timedelta(days=366):
        raise LedgerError("Transaction time is more than a year old", "time_invalid")
    if t.client_request_id is not None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", t.client_request_id):
            raise LedgerError("Invalid request id", "request_id_invalid")
    return t


# A second identical entry within this window is probably the same sentence said twice.
DUPLICATE_WINDOW = timedelta(minutes=15)


def _entry_label(t: TxnInput) -> str:
    amt = format_inr(t.amount_paise)
    how = "UPI" if t.method == "upi" else "cash"
    if t.type == "credit":
        return f"{amt} udhaar for {t.customer_name}"
    if t.type == "repayment":
        return f"{amt} {how} repayment from {t.customer_name}"
    return f"{amt} {how} sale" + (f" to {t.customer_name}" if t.customer_name else "")


def possible_duplicate(conn: sqlite3.Connection, t: TxnInput, customer: dict | None) -> dict | None:
    """The most recent identical, still-active entry saved in the last few minutes, if any.

    Only a warning: a shopkeeper can legitimately record the same amount twice.
    Sample data and cancelled entries are ignored.
    """
    if t.customer_name and not customer:
        return None  # a brand-new customer has no earlier entries
    now = now_utc()
    row = conn.execute(
        """SELECT id, created_at FROM active_transactions
           WHERE type = ? AND method = ? AND amount_paise = ? AND customer_id IS ?
             AND source != 'sample' AND created_at >= ?
           ORDER BY created_at DESC, id DESC LIMIT 1""",
        (t.type, t.method, t.amount_paise, customer["id"] if customer else None,
         to_ts(now - DUPLICATE_WINDOW)),
    ).fetchone()
    if not row:
        return None
    minutes = max(0, (to_ts(now) - row["created_at"]) // 60)
    return {"id": row["id"], "minutes_ago": minutes}


def preview(conn: sqlite3.Connection, t: TxnInput) -> dict:
    """Validate a draft without saving; return what *would* happen."""
    t = normalise_input(t)
    customer = find_customer(conn, t.customer_name) if t.customer_name else None
    current = balance_of(conn, customer["id"]) if customer else 0
    delta = {"credit": t.amount_paise, "repayment": -t.amount_paise}.get(t.type, 0)
    warnings: list[str] = []
    similar: list[dict] = []
    if t.customer_name and not customer:
        similar = similar_customers(conn, t.customer_name)
        warnings.append(f"{t.customer_name} is not in your khata yet — a new customer will be added.")
    if t.type == "repayment" and t.amount_paise > current:
        if current <= 0:
            warnings.append(f"{t.customer_name} has no outstanding udhaar. This will be recorded as an advance.")
        else:
            warnings.append("Repayment is more than the outstanding amount; the extra becomes an advance.")
    dup = possible_duplicate(conn, t, customer)
    if dup:
        mins = dup["minutes_ago"]
        when = "just now" if mins < 1 else f"{mins} minute{'s' if mins != 1 else ''} ago"
        warnings.insert(0, f"This looks like a repeat: the same {_entry_label(t)} was saved {when} "
                           f"(entry #{dup['id']}). Save it again only if it is a separate entry.")
    return {
        "type": t.type,
        "method": t.method,
        "amount_paise": t.amount_paise,
        "customer_name": t.customer_name,
        "customer_id": customer["id"] if customer else None,
        "is_new_customer": bool(t.customer_name and not customer),
        "similar_customers": similar,
        "description": t.description,
        "occurred_at": iso_ist(to_ts(t.occurred_at)),
        "current_balance_paise": current,
        "new_balance_paise": current + delta,
        "warnings": warnings,
        "possible_duplicate": dup,
    }


def _same_request(row: sqlite3.Row, t: TxnInput, customer_id: int | None) -> bool:
    return (
        row["type"] == t.type
        and row["method"] == t.method
        and row["amount_paise"] == t.amount_paise
        and row["customer_id"] == customer_id
    )


def _check_repayment(t: TxnInput, current: int) -> None:
    """Refuse a repayment that no longer fits the live balance. Must run inside the write
    transaction that saves it, so the balance cannot change between the check and the save."""
    who = t.customer_name
    extra = {"customer_name": who, "balance_paise": current}
    now = f"owes {format_inr(current)}" if current > 0 else "owes nothing"
    if t.expected_balance_paise is not None and t.expected_balance_paise != current:
        raise LedgerError(f"{who}'s balance changed while this entry was open: {who} now {now}. "
                          "Nothing was saved.", "balance_changed", 409, extra)
    advance = t.amount_paise - max(current, 0)
    if advance <= 0:
        return
    c = t.advance_confirmation or {}
    confirmed = (
        t.client_request_id is not None
        and c.get("client_request_id") == t.client_request_id
        and str(c.get("customer_name") or "").strip().casefold() == who.casefold()
        and c.get("amount_paise") == t.amount_paise
        and c.get("advance_paise") == advance
    )
    if not confirmed:
        raise LedgerError(f"{who} {now}, so {format_inr(advance)} of this would be an advance. "
                          "Confirm the advance first. Nothing was saved.",
                          "advance_not_confirmed", 409, {**extra, "advance_paise": advance})


def create_transaction(conn: sqlite3.Connection, t: TxnInput) -> tuple[dict, bool]:
    """Persist a confirmed transaction. Returns (transaction, was_duplicate).

    A repeated client_request_id (double tap, network retry) returns the
    already-saved entry instead of writing a second one. That check comes first, so a retry
    still succeeds after the entry itself has changed the balance.
    """
    t = normalise_input(t)
    with write_tx(conn):
        customer = None
        if t.customer_name:
            customer = find_customer(conn, t.customer_name)
        if t.client_request_id:
            existing = conn.execute(
                "SELECT * FROM transactions WHERE client_request_id = ?", (t.client_request_id,)
            ).fetchone()
            if existing:
                if not _same_request(existing, t, customer["id"] if customer else None):
                    raise LedgerError("This request id was already used for a different entry", "conflict", 409)
                return get_transaction(conn, existing["id"]), True
        if t.type == "repayment" and (customer or t.allow_new_customer):
            _check_repayment(t, balance_of(conn, customer["id"]) if customer else 0)
        if t.customer_name and not customer:
            if not t.allow_new_customer:
                raise LedgerError(
                    f"No customer named {t.customer_name} in your khata. Confirm adding a new customer.",
                    "customer_not_found",
                    404,
                    {"similar_customers": similar_customers(conn, t.customer_name)},
                )
            _check_not_same_person(conn, t.customer_name, t.confirm_different_customer)
            customer = _create_customer(conn, t.customer_name, is_sample=t.is_sample)
        now_ts = to_ts(now_utc())
        cur = conn.execute(
            """INSERT INTO transactions (customer_id, type, method, amount_paise, description, source,
                   transcript, occurred_at, created_at, client_request_id, is_sample)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                customer["id"] if customer else None,
                t.type,
                t.method,
                t.amount_paise,
                t.description,
                t.source,
                t.transcript,
                to_ts(t.occurred_at),
                now_ts,
                t.client_request_id,
                int(t.is_sample),
            ),
        )
        txn_id = cur.lastrowid
    return get_transaction(conn, txn_id), False


def void_transaction(conn: sqlite3.Connection, txn_id: int, reason: str | None) -> dict:
    """Cancel an entry by appending an audited reversal row. Nothing is deleted."""
    reason = _clean_text(reason, 120) or "Cancelled by shopkeeper"
    with write_tx(conn):
        orig = conn.execute("SELECT * FROM transactions WHERE id = ?", (txn_id,)).fetchone()
        if not orig:
            raise LedgerError("Transaction not found", "not_found", 404)
        if orig["reverses_id"] is not None:
            raise LedgerError("A reversal entry cannot itself be reversed", "invalid")
        if conn.execute("SELECT 1 FROM transactions WHERE reverses_id = ?", (txn_id,)).fetchone():
            raise LedgerError("This entry was already cancelled", "already_voided", 409)
        now_ts = to_ts(now_utc())
        conn.execute(
            """INSERT INTO transactions (customer_id, type, method, amount_paise, description, source,
                   occurred_at, created_at, reverses_id, void_reason, is_sample)
               VALUES (?, ?, ?, ?, ?, 'manual', ?, ?, ?, ?, ?)""",
            (
                orig["customer_id"],
                orig["type"],
                orig["method"],
                orig["amount_paise"],
                orig["description"],
                now_ts,
                now_ts,
                txn_id,
                reason,
                orig["is_sample"],
            ),
        )
    return get_transaction(conn, txn_id)


_TXN_SELECT = """
SELECT t.*, c.name AS customer_name,
       (SELECT r.id FROM transactions r WHERE r.reverses_id = t.id) AS reversed_by
FROM transactions t LEFT JOIN customers c ON c.id = t.customer_id
"""


def _row_to_txn(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "type": row["type"],
        "method": row["method"],
        "amount_paise": row["amount_paise"],
        "customer_id": row["customer_id"],
        "customer_name": row["customer_name"],
        "description": row["description"],
        "source": row["source"],
        "occurred_at": iso_ist(row["occurred_at"]),
        "created_at": iso_ist(row["created_at"]),
        "is_sample": bool(row["is_sample"]),
        "is_reversal": row["reverses_id"] is not None,
        "reverses_id": row["reverses_id"],
        "void_reason": row["void_reason"],
        "voided": row["reversed_by"] is not None,
        "voided_by": row["reversed_by"],
    }


def get_transaction(conn: sqlite3.Connection, txn_id: int) -> dict:
    row = conn.execute(_TXN_SELECT + " WHERE t.id = ?", (txn_id,)).fetchone()
    if not row:
        raise LedgerError("Transaction not found", "not_found", 404)
    return _row_to_txn(row)


def list_transactions(
    conn: sqlite3.Connection,
    start: int | None = None,
    end: int | None = None,
    customer_id: int | None = None,
    txn_type: str | None = None,
    limit: int = 200,
    include_reversals: bool = True,
) -> list[dict]:
    where, args = [], []
    if start is not None:
        where.append("t.occurred_at >= ?")
        args.append(start)
    if end is not None:
        where.append("t.occurred_at < ?")
        args.append(end)
    if customer_id is not None:
        where.append("t.customer_id = ?")
        args.append(customer_id)
    if txn_type:
        where.append("t.type = ?")
        args.append(txn_type)
    if not include_reversals:
        where.append("t.reverses_id IS NULL")
    sql = _TXN_SELECT + (" WHERE " + " AND ".join(where) if where else "")
    sql += " ORDER BY t.occurred_at DESC, t.id DESC LIMIT ?"
    args.append(max(1, min(limit, 1000)))
    return [_row_to_txn(r) for r in conn.execute(sql, args)]


# --------------------------------------------------------------- reporting --

def customer_balances(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """SELECT c.id, c.name, c.is_sample,
                  COALESCE(SUM(CASE a.type WHEN 'credit' THEN a.amount_paise END), 0) AS credit_total,
                  COALESCE(SUM(CASE a.type WHEN 'repayment' THEN a.amount_paise END), 0) AS repaid_total,
                  MAX(a.occurred_at) AS last_activity,
                  COUNT(a.id) AS entries
           FROM customers c LEFT JOIN active_transactions a ON a.customer_id = c.id
           GROUP BY c.id ORDER BY c.name"""
    ).fetchall()
    out = []
    for r in rows:
        out.append(
            {
                "id": r["id"],
                "name": r["name"],
                "is_sample": bool(r["is_sample"]),
                "credit_total_paise": int(r["credit_total"]),
                "repaid_total_paise": int(r["repaid_total"]),
                "balance_paise": int(r["credit_total"]) - int(r["repaid_total"]),
                "last_activity": iso_ist(r["last_activity"]) if r["last_activity"] else None,
                "entries": int(r["entries"]),
            }
        )
    return out


def debtors(conn: sqlite3.Connection) -> list[dict]:
    return sorted(
        (c for c in customer_balances(conn) if c["balance_paise"] > 0),
        key=lambda c: (-c["balance_paise"], c["name"]),
    )


def customer_ledger(conn: sqlite3.Connection, customer_id: int) -> dict:
    customer = get_customer(conn, customer_id)
    if not customer:
        raise LedgerError("Customer not found", "not_found", 404)
    entries = list(reversed(list_transactions(conn, customer_id=customer_id, limit=1000)))
    running = 0
    for e in entries:
        if not e["voided"] and not e["is_reversal"]:
            running += {"credit": e["amount_paise"], "repayment": -e["amount_paise"]}.get(e["type"], 0)
        e["running_balance_paise"] = running
    entries.reverse()
    summary = next(c for c in customer_balances(conn) if c["id"] == customer_id)
    return {"customer": summary, "entries": entries}


def period_totals(conn: sqlite3.Connection, start: int | None, end: int | None) -> dict:
    where, args = [], []
    if start is not None:
        where.append("occurred_at >= ?")
        args.append(start)
    if end is not None:
        where.append("occurred_at < ?")
        args.append(end)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    rows = conn.execute(
        f"""SELECT type, method, COUNT(*) AS n, SUM(amount_paise) AS total
            FROM active_transactions{clause} GROUP BY type, method""",
        args,
    ).fetchall()
    t = {(r["type"], r["method"]): (int(r["total"]), int(r["n"])) for r in rows}

    def amt(k: tuple[str, str]) -> int:
        return t.get(k, (0, 0))[0]

    sales_cash, sales_upi = amt(("sale", "cash")), amt(("sale", "upi"))
    rep_cash, rep_upi = amt(("repayment", "cash")), amt(("repayment", "upi"))
    credit = amt(("credit", "credit"))
    return {
        "sales_paid_paise": sales_cash + sales_upi,  # cash + UPI sales
        "credit_given_paise": credit,  # goods given on udhaar
        "total_sales_paise": sales_cash + sales_upi + credit,  # everything sold
        "sales_cash_paise": sales_cash,
        "sales_upi_paise": sales_upi,
        "repayments_paise": rep_cash + rep_upi,
        "repayments_cash_paise": rep_cash,
        "repayments_upi_paise": rep_upi,
        "cash_received_paise": sales_cash + rep_cash,
        "upi_received_paise": sales_upi + rep_upi,
        "total_received_paise": sales_cash + sales_upi + rep_cash + rep_upi,
        "entry_count": sum(n for _, n in t.values()),
    }


def dashboard(conn: sqlite3.Connection) -> dict:
    start, end = period_range("today")
    owing = debtors(conn)
    has_sample = conn.execute(
        "SELECT EXISTS(SELECT 1 FROM transactions WHERE is_sample = 1) AS s"
    ).fetchone()["s"]
    return {
        "today": period_totals(conn, start, end),
        "total_outstanding_paise": sum(c["balance_paise"] for c in owing),
        "debtor_count": len(owing),
        "customer_count": conn.execute("SELECT COUNT(*) AS n FROM customers").fetchone()["n"],
        "debtors": owing[:6],
        "recent": list_transactions(conn, limit=8),
        "has_sample_data": bool(has_sample),
        "generated_at": iso_ist(to_ts(now_utc())),
    }

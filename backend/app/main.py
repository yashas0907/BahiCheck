"""BahiCheck HTTP API + static frontend host (single port)."""
from __future__ import annotations

import hmac
import json
import logging
import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from . import assistant, conversation, ledger, reminders, seed, whatsapp
from .db import connect, init_db
from .timeutil import iso_ist, now_utc, period_range, to_ts

log = logging.getLogger("bahicheck")
VERSION = "1.0.0"
STATIC_DIR = Path(os.environ.get("BAHICHECK_STATIC_DIR",
                                 Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"))


def _truthy(name: str, default: str) -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


def bootstrap(conn: sqlite3.Connection) -> None:
    init_db(conn)
    first_run = conn.execute("SELECT value FROM meta WHERE key = 'initialised'").fetchone() is None
    if first_run:
        if _truthy("SEED_DEMO_DATA", "true") and seed.is_empty(conn):
            seed.seed_sample(conn)
            log.info("Loaded sample demo data")
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('initialised', ?)",
                     (iso_ist(to_ts(now_utc())),))


@asynccontextmanager
async def lifespan(app: FastAPI):
    conn = connect()
    bootstrap(conn)
    conn.close()
    log.info("Database ready")
    yield


app = FastAPI(title="BahiCheck API", version=VERSION, lifespan=lifespan,
              docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)


def get_conn():
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


@app.exception_handler(ledger.LedgerError)
async def ledger_error(_: Request, exc: ledger.LedgerError):
    return JSONResponse(status_code=exc.status,
                        content={"error": exc.code, "message": exc.message, **exc.extra})


# ------------------------------------------------------------------ schemas --

class AdvanceConfirmation(BaseModel):
    """The shopkeeper's yes to an advance. It counts only for exactly this entry."""
    customer_name: str = Field(min_length=1, max_length=60)
    amount_paise: int = Field(gt=0)
    advance_paise: int = Field(gt=0)
    client_request_id: str = Field(min_length=8, max_length=64)


class TransactionIn(BaseModel):
    type: Literal["credit", "repayment", "sale"]
    amount_paise: int = Field(gt=0)
    method: Literal["credit", "cash", "upi"] | None = None
    customer_name: str | None = Field(default=None, max_length=60)
    description: str | None = Field(default=None, max_length=200)
    source: Literal["voice", "text", "manual"] = "manual"
    transcript: str | None = Field(default=None, max_length=1000)
    occurred_at: datetime | None = None
    client_request_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    allow_new_customer: bool = False
    confirm_different_customer: bool = False
    expected_balance_paise: int | None = None   # the balance the card showed (repayments)
    advance_confirmation: AdvanceConfirmation | None = None

    def to_input(self) -> ledger.TxnInput:
        return ledger.TxnInput(**self.model_dump())


class PreviewIn(BaseModel):
    type: Literal["credit", "repayment", "sale"]
    amount_paise: int = Field(gt=0)
    method: Literal["credit", "cash", "upi"] | None = None
    customer_name: str | None = Field(default=None, max_length=60)
    description: str | None = Field(default=None, max_length=200)
    occurred_at: datetime | None = None


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    language: str | None = Field(default=None, max_length=16)

    @field_validator("text")
    @classmethod
    def not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("text is empty")
        return v


class PendingIn(BaseModel):
    """The confirmation card that is waiting for an answer."""
    kind: Literal["transaction", "customer", "reminder"] = "transaction"
    type: Literal["credit", "repayment", "sale"] | None = None
    method: Literal["credit", "cash", "upi"] | None = None
    amount_paise: int | None = Field(default=None, gt=0)
    customer_name: str | None = Field(default=None, max_length=60)
    description: str | None = Field(default=None, max_length=200)
    occurred_at: str | None = Field(default=None, max_length=40)
    missing: list[str] = Field(default_factory=list, max_length=10)
    name_candidates: list[str] = Field(default_factory=list, max_length=10)
    amount_candidates: list[int] = Field(default_factory=list, max_length=10)
    question: str | None = Field(default=None, max_length=300)
    transcript: str | None = Field(default=None, max_length=1000)


class ReplyIn(TextIn):
    pending: PendingIn


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    confirm_different: bool = False   # the card warned about a same-sounding customer


class VoidIn(BaseModel):
    reason: str | None = Field(default=None, max_length=200)


class ContactIn(BaseModel):
    phone: str = Field(min_length=1, max_length=30)
    consent: bool   # the customer agreed to reminders on this number


class ReminderIn(BaseModel):
    """The shopkeeper's yes to one reminder, exactly as the card showed it."""
    customer_id: int
    channel: Literal["api", "manual"]
    phone: str = Field(min_length=1, max_length=30)
    message: str = Field(min_length=1, max_length=1000)
    expected_balance_paise: int = Field(gt=0)
    client_request_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    confirm_repeat: bool = False   # the card said this customer was reminded in the last day


class ResetIn(BaseModel):
    mode: Literal["sample", "empty"]


# ------------------------------------------------------------------- routes --

@app.get("/api/health")
def health(conn: sqlite3.Connection = Depends(get_conn)):
    conn.execute("SELECT 1").fetchone()
    return {"status": "ok", "version": VERSION, "database": "ok", "time": iso_ist(to_ts(now_utc()))}


@app.get("/api/dashboard")
def dashboard(conn: sqlite3.Connection = Depends(get_conn)):
    return ledger.dashboard(conn)


@app.get("/api/customers")
def customers(conn: sqlite3.Connection = Depends(get_conn)):
    rows = ledger.customer_balances(conn)
    rows.sort(key=lambda c: (-max(c["balance_paise"], 0), c["name"]))
    return {"customers": rows, "total_outstanding_paise": sum(max(c["balance_paise"], 0) for c in rows)}


@app.post("/api/customers", status_code=201)
def create_customer(body: CustomerIn, conn: sqlite3.Connection = Depends(get_conn)):
    """Add a customer with no entries, after the shopkeeper confirmed. Never duplicates a name."""
    return {"customer": ledger.create_customer(conn, body.name, body.confirm_different)}


@app.get("/api/customers/{customer_id}")
def customer_detail(customer_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    return ledger.customer_ledger(conn, customer_id)


@app.get("/api/transactions")
def transactions(
    period: Literal["today", "yesterday", "week", "month", "all"] = "all",
    customer_id: int | None = None,
    type: Literal["credit", "repayment", "sale"] | None = None,
    limit: int = Query(200, ge=1, le=1000),
    conn: sqlite3.Connection = Depends(get_conn),
):
    start, end = period_range(period)
    rows = ledger.list_transactions(conn, start, end, customer_id=customer_id, txn_type=type, limit=limit)
    return {"period": period, "transactions": rows, "totals": ledger.period_totals(conn, start, end)}


@app.post("/api/transactions/preview")
def preview(body: PreviewIn, conn: sqlite3.Connection = Depends(get_conn)):
    return ledger.preview(conn, ledger.TxnInput(**body.model_dump()))


@app.post("/api/transactions", status_code=201)
def create(body: TransactionIn, conn: sqlite3.Connection = Depends(get_conn)):
    txn, duplicate = ledger.create_transaction(conn, body.to_input())
    balance = ledger.balance_of(conn, txn["customer_id"]) if txn["customer_id"] else None
    payload = {"transaction": txn, "duplicate": duplicate, "customer_balance_paise": balance}
    return JSONResponse(status_code=200 if duplicate else 201, content=payload)


@app.post("/api/transactions/{txn_id}/void")
def void(txn_id: int, body: VoidIn, conn: sqlite3.Connection = Depends(get_conn)):
    txn = ledger.void_transaction(conn, txn_id, body.reason)
    balance = ledger.balance_of(conn, txn["customer_id"]) if txn["customer_id"] else None
    return {"transaction": txn, "customer_balance_paise": balance}


@app.post("/api/interpret")
def interpret(body: TextIn, conn: sqlite3.Connection = Depends(get_conn)):
    return assistant.interpret(conn, body.text)


@app.post("/api/interpret/reply")
def interpret_reply(body: ReplyIn, conn: sqlite3.Connection = Depends(get_conn)):
    """An answer to the card that is waiting. Never writes and never starts a new entry."""
    return conversation.interpret_reply(conn, body.text, body.pending.model_dump())


# ------------------------------------------------------ WhatsApp reminders --

@app.get("/api/whatsapp/status")
def whatsapp_status():
    s = whatsapp.settings()
    return {"configured": s.configured, "delivery_updates": s.configured and s.delivery_updates}


@app.get("/api/customers/{customer_id}/reminder")
def reminder_card(customer_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    """The reminder as it would be sent now. Writes nothing."""
    return reminders.prepare(conn, reminders.get_customer(conn, customer_id))


@app.get("/api/customers/{customer_id}/reminders")
def customer_reminders(customer_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    return {"reminders": reminders.list_reminders(conn, customer_id)}


@app.get("/api/customers/{customer_id}/whatsapp")
def customer_contact(customer_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    return reminders.show_contact(conn, customer_id)


@app.put("/api/customers/{customer_id}/whatsapp")
def set_contact(customer_id: int, body: ContactIn, conn: sqlite3.Connection = Depends(get_conn)):
    reminders.save_contact(conn, customer_id, body.phone, body.consent)
    return reminders.prepare(conn, reminders.get_customer(conn, customer_id))


@app.delete("/api/customers/{customer_id}/whatsapp", status_code=204)
def remove_contact(customer_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    reminders.delete_contact(conn, customer_id)


@app.post("/api/reminders", status_code=201)
def send_reminder(body: ReminderIn, conn: sqlite3.Connection = Depends(get_conn)):
    reminder, duplicate = reminders.send(conn, **body.model_dump())
    return JSONResponse(status_code=200 if duplicate else 201, content={
        "reminder": reminder, "duplicate": duplicate, "link": reminders.manual_link(reminder)})


@app.get("/api/reminders/{reminder_id}")
def reminder_detail(reminder_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    return reminders.get_reminder(conn, reminder_id)


@app.get("/api/whatsapp/webhook", include_in_schema=False)
def whatsapp_verify(request: Request):
    """Meta's one-time check that this address is ours."""
    q, token = request.query_params, whatsapp.settings().verify_token
    if not token or q.get("hub.mode") != "subscribe" \
            or not hmac.compare_digest(q.get("hub.verify_token", "").encode(), token.encode()):
        raise HTTPException(status_code=403, detail="Not verified")
    return PlainTextResponse(q.get("hub.challenge", "")[:200])


@app.post("/api/whatsapp/webhook", include_in_schema=False)
async def whatsapp_webhook(request: Request, conn: sqlite3.Connection = Depends(get_conn)):
    """Delivery updates. Only a body signed with the app secret is read."""
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > 1_000_000:
            raise HTTPException(status_code=413, detail="Too large")
    s = whatsapp.settings()
    if not whatsapp.valid_signature(s, body, request.headers.get("x-hub-signature-256")):
        raise HTTPException(status_code=403, detail="Bad signature")
    try:
        payload = json.loads(body)
    except ValueError:
        raise HTTPException(status_code=400, detail="Not JSON") from None
    await run_in_threadpool(reminders.apply_statuses, conn, whatsapp.parse_statuses(s, payload))
    return {"status": "ok"}


@app.post("/api/demo/reset")
def demo_reset(body: ResetIn, conn: sqlite3.Connection = Depends(get_conn)):
    seed.clear_all(conn)
    count = seed.seed_sample(conn) if body.mode == "sample" else 0
    return {"status": "ok", "mode": body.mode, "sample_transactions": count}


@app.get("/api/{rest:path}", include_in_schema=False)
def api_not_found(rest: str):
    raise HTTPException(status_code=404, detail="Not found")


# ------------------------------------------------------------ static files --

if (STATIC_DIR / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/welcome", include_in_schema=False)
    def landing_page():
        page = STATIC_DIR / "landing.html"
        return FileResponse(page if page.is_file() else STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        candidate = (STATIC_DIR / path).resolve()
        if path and candidate.is_file() and STATIC_DIR.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})
else:
    @app.get("/", include_in_schema=False)
    def no_frontend():
        return HTMLResponse(
            "<h1>BahiCheck API is running</h1><p>The frontend has not been built. "
            "Run <code>npm run build</code> in <code>frontend/</code>, or use "
            "<code>docker compose up</code>.</p><p><a href='/api/docs'>API docs</a></p>"
        )


"""WhatsApp reminders. The Cloud API is replaced by a small local HTTP server, so the app's real HTTP
code runs; nothing here contacts Meta. Claims about what was saved are checked against SQLite."""
import hashlib
import hmac
import json
import socket
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from app import ledger, reminders, whatsapp
from app.assistant import interpret
from app.conversation import interpret_reply
from app.db import connect
from app.ledger import LedgerError

from .conftest import rid
from .test_phase2_conversation import add

PHONE = "98450 12345"
TOKEN, SECRET, VERIFY = "test-token-not-real", "test-app-secret", "test-verify"
SENT_OK = (200, {"messaging_product": "whatsapp", "messages": [{"id": "wamid.TEST1"}]})


class FakeGraph:
    """Stands in for graph.facebook.com and records what it was asked."""

    def __init__(self):
        self.calls, self.reply, self.delay = [], SENT_OK, 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.calls.append({"path": self.path, "auth": self.headers["Authorization"], "body": body})
                time.sleep(outer.delay)
                status, data = outer.reply
                raw = data if isinstance(data, bytes) else json.dumps(data).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except OSError:
                    pass  # the app stopped waiting

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture(autouse=True)
def no_real_settings(monkeypatch):
    for name in ("ACCESS_TOKEN", "PHONE_NUMBER_ID", "TEMPLATE_NAME", "TEMPLATE_LANGUAGE", "TEMPLATE_TEXT",
                 "GRAPH_VERSION", "APP_SECRET", "WEBHOOK_VERIFY_TOKEN"):
        monkeypatch.delenv(f"WHATSAPP_{name}", raising=False)
    monkeypatch.setattr(whatsapp, "GRAPH_URL", "http://127.0.0.1:9")  # never Meta, even by mistake


@pytest.fixture
def graph(monkeypatch):
    g = FakeGraph()
    monkeypatch.setattr(whatsapp, "GRAPH_URL", g.url)
    for name, value in (("ACCESS_TOKEN", TOKEN), ("PHONE_NUMBER_ID", "1234567890"), ("TEMPLATE_NAME", "balance_reminder"),
                        ("APP_SECRET", SECRET), ("WEBHOOK_VERIFY_TOKEN", VERIFY)):
        monkeypatch.setenv(f"WHATSAPP_{name}", value)
    yield g
    g.server.shutdown()
    g.server.server_close()


@pytest.fixture
def shop(client, conn):
    """Ramesh owes 550 and Suresh 250; Anil's khata is clear. `client` and `conn` share one file."""
    add(conn, type="credit", amount_paise=55000, customer_name="Ramesh")
    add(conn, type="credit", amount_paise=25000, customer_name="Suresh")
    add(conn, type="credit", amount_paise=10000, customer_name="Anil")
    add(conn, type="repayment", method="cash", amount_paise=10000, customer_name="Anil")
    return client


def cid(conn, name="Ramesh"):
    return ledger.find_customer(conn, name)["id"]


def contact(shop, conn, name="Ramesh", phone=PHONE, consent=True):
    r = shop.put(f"/api/customers/{cid(conn, name)}/whatsapp", json={"phone": phone, "consent": consent})
    assert r.status_code == 200, r.text
    return r.json()


def body(card, **kw):
    return {"customer_id": card["customer"]["id"], "channel": card["channel"], "phone": card["phone"],
            "message": card["message"], "expected_balance_paise": card["balance_paise"],
            "client_request_id": rid(), "confirm_repeat": False, **kw}


def records(db_file):
    con = sqlite3.connect(db_file)
    con.row_factory = sqlite3.Row
    out = [dict(r) for r in con.execute("SELECT * FROM whatsapp_reminders ORDER BY id")]
    con.close()
    return out


def money(db_file):
    con = sqlite3.connect(db_file)
    out = con.execute("SELECT * FROM transactions ORDER BY id").fetchall()
    con.close()
    return out


def webhook(shop, *statuses, secret=SECRET, number="1234567890"):
    raw = json.dumps({"object": "whatsapp_business_account", "entry": [{"id": "1", "changes": [{"field": "messages",
                      "value": {"metadata": {"phone_number_id": number}, "statuses": list(statuses)}}]}]}).encode()
    sign = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return shop.post("/api/whatsapp/webhook", content=raw, headers={"X-Hub-Signature-256": f"sha256={sign}"})


# ------------------------------------------------- customer, balance, message --

@pytest.mark.parametrize("text", [
    "Send Ramesh his balance reminder on WhatsApp", "Send Ramesh a WhatsApp reminder.", "send ramesh a reminder",
    "Remind Ramesh", "Please remind Ramesh about his pending balance", "Ramesh ko reminder bhejo",
    "WhatsApp Ramesh", "Send a message to Ramesh on what's app", "Ramesh ge reminder kalisi",
    "ರಮೇಶ್‌ಗೆ ರಿಮೈಂಡರ್ ಕಳಿಸಿ"])
def test_a_sentence_prepares_the_reminder_with_the_real_balance_and_writes_nothing(shop, conn, db_file, text):
    contact(shop, conn)
    before = money(db_file)
    r = interpret(conn, text)
    assert (r["kind"], r["status"], r["customer"]["name"], r["balance_paise"]) == ("reminder", "ready", "Ramesh", 55000)
    assert r["message"] == ("Namaste Ramesh ji! Your pending balance at our shop is ₹550. "
                            "Kindly let us know when you can make the payment. Thank you!")
    assert records(db_file) == [] and money(db_file) == before


def test_the_balance_is_read_live_each_time(shop, conn):
    contact(shop, conn)
    add(conn, type="repayment", method="cash", amount_paise=30000, customer_name="Ramesh")
    assert "₹250" in interpret(conn, "Remind Ramesh")["message"]


def test_a_wrong_spoken_amount_is_never_used(shop, conn):
    contact(shop, conn)
    r = interpret(conn, "Remind Ramesh about 900 rupees")
    assert r["balance_paise"] == 55000 and "900" not in r["message"]
    assert r["notes"] == ["You said ₹900, but Ramesh owes ₹550. The reminder uses the real balance."]


def test_nothing_owed_means_no_reminder(shop, conn):
    r = interpret(conn, "Send Anil a WhatsApp reminder")
    assert r["kind"] == "answer" and "owes nothing" in r["text"]


@pytest.mark.parametrize("text, question, names", [
    ("Send a WhatsApp reminder", "Which customer should I remind?", []),
    ("Remind Ramesh and Suresh", "Which customer should I remind: ", {"Ramesh", "Suresh"}),
    ("Remind Rameshh", "Did you mean Ramesh?", {"Ramesh"}),
    ("Remind Kiran", "Kiran is not in your khata. Which customer", [])])
def test_the_recipient_is_asked_for_never_guessed(shop, conn, text, question, names):
    r = interpret(conn, text)
    assert r["status"] == "needs_customer" and question in r["question"]
    assert set(r["name_candidates"]) == set(names) and r["customer"] is None and r["message"] is None


@pytest.mark.parametrize("text, says", [
    ("Don't send Ramesh a reminder", "No reminder"), ("Remind everyone", "one customer at a time"),
    ("Remind me to call Ramesh", "can't set reminders for you"),
    ("Ramesh took 250 on credit and send him a reminder", "nothing was saved or sent"),
    ("Did I remind Ramesh?", "No reminder has been prepared")])
def test_sentences_that_must_not_open_a_reminder(shop, conn, text, says):
    r = interpret(conn, text)
    assert r["kind"] == "answer" and says in r["text"]


@pytest.mark.parametrize("text, kind", [
    ("Suresh paid 200 by UPI", "transaction"), ("Ramesh sent 200 on WhatsApp", "transaction"),
    ("How much does Ramesh owe me?", "answer"), ("Ramesh took 250 on credit", "transaction")])
def test_ordinary_sentences_are_not_reminders(shop, conn, text, kind):
    r = interpret(conn, text)
    assert r["kind"] == kind and r.get("intent") != "reminder"


# ------------------------------------------------------------ phone, consent --

@pytest.mark.parametrize("raw", ["9845012345", "98450 12345", "+91 98450-12345", "919845012345", "09845012345"])
def test_phone_formats(raw):
    assert reminders.clean_phone(raw) == "919845012345"


@pytest.mark.parametrize("raw", ["", "12345", "5845012345", "98450123456", "984501234", "9999999999", "+1 9845012345",
                                 "98450x2345", "9845012345 9845012346", "९८४५०१२३४५"])
def test_bad_numbers_are_refused_and_not_saved(shop, conn, raw):
    r = shop.put(f"/api/customers/{cid(conn)}/whatsapp", json={"phone": raw, "consent": True})
    assert r.status_code == 422
    assert reminders.get_contact(conn, cid(conn)) is None


def test_no_number_or_no_consent_is_asked_for(shop, conn):
    assert interpret(conn, "Remind Ramesh")["question"] == "Ramesh owes ₹550. What is Ramesh's WhatsApp number?"
    card = contact(shop, conn, consent=False)
    assert card["status"] == "needs_contact" and "Has Ramesh agreed" in card["question"]


def test_consent_is_enforced_by_the_server(shop, conn, graph, db_file):
    card = contact(shop, conn, consent=False)
    r = shop.post("/api/reminders", json=body(card))
    assert (r.status_code, r.json()["error"]) == (409, "no_consent")
    assert graph.calls == [] and records(db_file) == []


def test_consent_belongs_to_one_number_and_can_be_withdrawn(shop, conn):
    contact(shop, conn)
    card = contact(shop, conn, phone="9845099999", consent=False)
    assert card["status"] == "needs_contact"
    assert shop.delete(f"/api/customers/{cid(conn)}/whatsapp").status_code == 204
    assert reminders.get_contact(conn, cid(conn)) is None


def test_a_number_shared_by_two_customers_is_pointed_out(shop, conn):
    contact(shop, conn, "Suresh")
    assert contact(shop, conn)["notes"] == ["This number is also saved for Suresh. Check that it is right."]


# ------------------------------------------------------- the yes, and replies --

def pending(card, **kw):
    return {"kind": "reminder", "customer_name": (card["customer"] or {}).get("name"), "question": card["question"],
            "missing": ["customer"] if card["status"] == "needs_customer" else [],
            "name_candidates": card["name_candidates"], "transcript": card["transcript"], **kw}


@pytest.mark.parametrize("said, action", [
    ("yes", "confirm"), ("haan", "confirm"), ("send it", "confirm"), ("no", "cancel"), ("cancel", "cancel"),
    ("don't send", "cancel"), ("do not send it", "cancel"), ("not Ramesh", "unclear"), ("maybe", "unclear"), ("500", "unclear"),
    ("send 500", "unclear")])
def test_replies_to_the_card(shop, conn, db_file, said, action):
    contact(shop, conn)
    assert interpret_reply(conn, said, pending(interpret(conn, "Remind Ramesh")))["action"] == action
    assert records(db_file) == []


def test_another_name_changes_the_card_and_needs_its_own_yes(shop, conn):
    contact(shop, conn)
    r = interpret_reply(conn, "no, Suresh", pending(interpret(conn, "Remind Ramesh")))
    assert r["action"] == "update" and r["result"]["customer"]["name"] == "Suresh"
    assert r["result"]["balance_paise"] == 25000 and r["result"]["status"] == "needs_contact"


def test_yes_accepts_the_one_offered_name_but_not_a_missing_one(shop, conn):
    r = interpret_reply(conn, "yes", pending(interpret(conn, "Remind Rameshh")))
    assert r["action"] == "update" and r["result"]["customer"]["name"] == "Ramesh"
    assert interpret_reply(conn, "yes", pending(interpret(conn, "Send a reminder")))["action"] == "unclear"


def test_asking_for_a_reminder_does_not_change_an_open_entry(shop, conn):
    entry = {"kind": "transaction", "type": "repayment", "amount_paise": 20000, "customer_name": "Suresh",
             "method": None, "missing": ["method"], "question": "Was it paid by cash or UPI?"}
    r = interpret_reply(conn, "Send Ramesh a WhatsApp reminder", entry)
    assert r["action"] == "unclear" and "finish this entry first" in r["text"]


# ------------------------------------------------------------- sending by API --

def test_api_send_uses_the_approved_template_and_is_only_submitted(shop, conn, graph, db_file):
    before = money(db_file)
    card = contact(shop, conn)
    assert card["channel"] == "api" and card["question"] == "Ramesh owes ₹550. Shall I send this reminder?"
    assert graph.calls == []
    b = body(card)
    r = shop.post("/api/reminders", json=b)
    assert r.status_code == 201 and r.json()["reminder"]["state"] == "submitted" and r.json()["link"] is None
    [call] = graph.calls
    assert call["path"] == "/v27.0/1234567890/messages" and call["auth"] == f"Bearer {TOKEN}"
    assert call["body"] == {
        "messaging_product": "whatsapp", "recipient_type": "individual", "to": "919845012345", "type": "template",
        "template": {"name": "balance_reminder", "language": {"code": "en"}, "components": [
            {"type": "body", "parameters": [{"type": "text", "text": "Ramesh"}, {"type": "text", "text": "₹550"}]}]},
        "biz_opaque_callback_data": b["client_request_id"]}
    [row] = records(db_file)
    assert (row["state"], row["wa_message_id"], row["balance_paise"]) == ("submitted", "wamid.TEST1", 55000)
    assert money(db_file) == before and ledger.balance_of(conn, cid(conn)) == 55000


def test_template_values_follow_the_order_in_the_message(shop, conn, graph, monkeypatch):
    monkeypatch.setenv("WHATSAPP_TEMPLATE_TEXT", "Hi, {balance} is pending, {name}. Thanks!")
    card = contact(shop, conn)
    assert card["message"] == "Hi, ₹550 is pending, Ramesh. Thanks!"
    shop.post("/api/reminders", json=body(card))
    assert [p["text"] for p in graph.calls[0]["body"]["template"]["components"][0]["parameters"]] == ["₹550", "Ramesh"]


def test_the_same_request_sends_once(shop, conn, graph, db_file):
    b = body(contact(shop, conn))
    first, again = shop.post("/api/reminders", json=b), shop.post("/api/reminders", json=b)
    assert (first.status_code, again.status_code, again.json()["duplicate"]) == (201, 200, True)
    assert len(graph.calls) == len(records(db_file)) == 1


@pytest.mark.parametrize("same_id", [True, False])
def test_simultaneous_confirms_send_once(shop, conn, graph, db_file, same_id):
    card = contact(shop, conn)
    graph.delay = 0.2
    shared = body(card)
    gate, outcomes = threading.Barrier(6), []

    def go():
        c = connect()
        b = shared if same_id else body(card)
        gate.wait()
        try:
            outcomes.append(reminders.send(c, **b)[1])
        except LedgerError as exc:
            outcomes.append(exc.code)
        c.close()

    threads = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(graph.calls) == len(records(db_file)) == 1
    assert sorted(map(str, outcomes)) == sorted(["False"] + ["True" if same_id else "recently_reminded"] * 5)


def test_a_second_reminder_in_a_day_needs_its_own_yes(shop, conn, graph):
    shop.post("/api/reminders", json=body(contact(shop, conn)))
    card = interpret(conn, "Remind Ramesh")
    assert card["question"].startswith("You already reminded Ramesh in the last day.")
    assert shop.post("/api/reminders", json=body(card)).json()["error"] == "recently_reminded"
    graph.reply = (200, {"messages": [{"id": "wamid.TEST2"}]})
    assert shop.post("/api/reminders", json=body(card, confirm_repeat=True)).status_code == 201
    assert len(graph.calls) == 2


@pytest.mark.parametrize("change", [
    lambda conn, shop: add(conn, type="repayment", method="cash", amount_paise=10000, customer_name="Ramesh"),
    lambda conn, shop: add(conn, type="repayment", method="cash", amount_paise=55000, customer_name="Ramesh"),
    lambda conn, shop: contact(shop, conn, phone="9845099999"),
    lambda conn, shop: reminders.delete_contact(conn, cid(conn))])
def test_anything_that_changed_after_the_card_stops_the_send(shop, conn, graph, db_file, change):
    card = contact(shop, conn)
    change(conn, shop)
    r = shop.post("/api/reminders", json=body(card))
    assert (r.status_code, r.json()["error"]) == (409, "reminder_changed")
    assert graph.calls == [] and records(db_file) == []


def test_a_message_the_card_did_not_show_is_refused(shop, conn, graph):
    card = contact(shop, conn)
    assert shop.post("/api/reminders", json=body(card, message="Pay now!")).json()["error"] == "reminder_changed"
    assert graph.calls == []


# --------------------------------------------------------------- API failures --

@pytest.mark.parametrize("status, code, says", [
    (401, 190, "access token"), (400, 130429, "limiting messages"), (429, None, "limiting messages"),
    (404, 132001, "template"), (400, 131030, "allowed list"), (400, 131026, "can't deliver"), (400, 100, "refused")])
def test_a_refusal_is_recorded_as_failed_and_can_be_tried_again(shop, conn, graph, db_file, status, code, says):
    graph.reply = (status, {"error": {"code": code, "message": f"secret detail {TOKEN}"}} if code else b"busy")
    card = contact(shop, conn)
    r = shop.post("/api/reminders", json=body(card)).json()["reminder"]
    assert r["state"] == "failed" and says in r["error"] and "Nothing was sent." in r["error"]
    assert TOKEN not in json.dumps(records(db_file))
    graph.reply = SENT_OK
    assert shop.post("/api/reminders", json=body(card)).json()["reminder"]["state"] == "submitted"


@pytest.mark.parametrize("reply", [(500, {"error": {}}), (200, b"<html>"), (200, {"messages": []})])
def test_an_unusable_answer_is_unknown_not_sent_and_not_failed(shop, conn, graph, reply):
    graph.reply = reply
    r = shop.post("/api/reminders", json=body(contact(shop, conn))).json()["reminder"]
    assert r["state"] == "pending" and "I don't know whether this was sent" in r["error"]


def test_a_timeout_is_unknown_is_not_retried_and_a_webhook_settles_it(shop, conn, graph, db_file, monkeypatch):
    monkeypatch.setattr(whatsapp, "TIMEOUT_SECONDS", 0.2)
    graph.delay = 0.6
    b = body(contact(shop, conn))
    assert shop.post("/api/reminders", json=b).json()["reminder"]["state"] == "pending"
    assert shop.post("/api/reminders", json=b).json()["duplicate"] is True
    assert len(graph.calls) == 1
    webhook(shop, {"id": "wamid.LATE", "status": "delivered", "biz_opaque_callback_data": b["client_request_id"]})
    [row] = records(db_file)
    assert (row["state"], row["wa_message_id"], row["error"]) == ("delivered", "wamid.LATE", None)


def test_no_connection_is_certainly_not_sent(shop, conn, graph, monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    monkeypatch.setattr(whatsapp, "GRAPH_URL", f"http://127.0.0.1:{port}")
    r = shop.post("/api/reminders", json=body(contact(shop, conn))).json()["reminder"]
    assert r["state"] == "failed" and "Nothing was sent." in r["error"]


# -------------------------------------------------------------------- webhook --

def test_webhook_address_check(shop, graph):
    q = {"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "777"}
    r = shop.get("/api/whatsapp/webhook", params=q)
    assert (r.status_code, r.text) == (200, "777") and r.headers["content-type"].startswith("text/plain")
    assert shop.get("/api/whatsapp/webhook", params={**q, "hub.verify_token": "wrong"}).status_code == 403


def test_without_secrets_the_webhook_refuses_everything(shop):
    assert shop.get("/api/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": ""}).status_code == 403
    assert webhook(shop, secret="").status_code == 403


@pytest.mark.parametrize("order, end", [
    (["sent", "delivered", "read"], "read"), (["read", "delivered", "sent"], "read"), (["sent", "sent"], "sent"),
    (["sent", "failed"], "failed"), (["failed", "sent"], "failed"), (["delivered", "failed"], "delivered")])
def test_statuses_only_move_forward_and_never_touch_money(shop, conn, graph, db_file, order, end):
    shop.post("/api/reminders", json=body(contact(shop, conn)))
    before = money(db_file)
    for state in order:
        assert webhook(shop, {"id": "wamid.TEST1", "status": state, "errors": [{"code": 131026}]}).status_code == 200
    assert records(db_file)[0]["state"] == end and money(db_file) == before


def test_forged_foreign_and_broken_webhooks_change_nothing(shop, conn, graph, db_file):
    shop.post("/api/reminders", json=body(contact(shop, conn)))
    update = {"id": "wamid.TEST1", "status": "read"}
    assert webhook(shop, update, secret="wrong").status_code == 403
    assert shop.post("/api/whatsapp/webhook", content=b"{}").status_code == 403
    assert webhook(shop, update, number="999").status_code == 200
    assert webhook(shop, {"id": "wamid.OTHER", "status": "read"}, {"status": ["x"]}, {"id": "wamid.TEST1", "status": "odd"}).status_code == 200
    for raw in (b"[]", b'{"entry": 5}', b'{"entry": [{"changes": [{"value": null}]}]}'):
        sign = hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
        assert shop.post("/api/whatsapp/webhook", content=raw, headers={"X-Hub-Signature-256": f"sha256={sign}"}).status_code == 200
    assert records(db_file)[0]["state"] == "submitted"


# ---------------------------------------------------- not set up: do it by hand --

def test_without_settings_the_shopkeeper_sends_it_themselves(shop, conn, db_file):
    assert shop.get("/api/whatsapp/status").json() == {"configured": False, "delivery_updates": False}
    card = contact(shop, conn)
    assert card["channel"] == "manual" and "send on WhatsApp yourself" in card["question"]
    r = shop.post("/api/reminders", json=body(card)).json()
    assert r["reminder"]["state"] == "manual"
    link = urlsplit(r["link"])
    assert (link.scheme, link.netloc, link.path) == ("https", "wa.me", "/919845012345")
    assert parse_qs(link.query) == {"text": [card["message"]]}
    assert "can't see whether you sent it" in interpret(conn, "Did I remind Ramesh?")["text"]
    with pytest.raises(sqlite3.IntegrityError):  # a hand-sent message can never be marked as delivered
        conn.execute("UPDATE whatsapp_reminders SET state = 'delivered'")


def test_without_settings_an_api_send_is_refused(shop, conn, db_file):
    card = contact(shop, conn)
    assert shop.post("/api/reminders", json=body(card, channel="api")).json()["error"] == "reminder_changed"
    assert records(db_file) == []


@pytest.mark.parametrize("name, value", [
    ("PHONE_NUMBER_ID", "../me"), ("ACCESS_TOKEN", "a b"), ("TEMPLATE_NAME", "Bad Name"), ("GRAPH_VERSION", "x"),
    ("TEMPLATE_TEXT", "No placeholders"), ("TEMPLATE_TEXT", "{name} owes {balance}")])
def test_a_wrong_setting_means_not_configured(shop, graph, monkeypatch, name, value):
    monkeypatch.setenv(f"WHATSAPP_{name}", value)
    assert whatsapp.settings().problems == (f"WHATSAPP_{name}",)
    assert shop.get("/api/whatsapp/status").json()["configured"] is False


def test_secrets_never_leave_the_server(shop, conn, graph):
    card = contact(shop, conn)
    sent = shop.post("/api/reminders", json=body(card))
    everything = "".join([json.dumps(card), sent.text, shop.get("/api/whatsapp/status").text, repr(whatsapp.settings()),
                          shop.get(f"/api/customers/{cid(conn)}/reminders").text, shop.get("/api/openapi.json").text])
    assert not any(x in everything for x in (TOKEN, SECRET, VERIFY))


# ------------------------------------------------------------------ migration --

def test_an_existing_khata_gains_the_tables_and_keeps_every_entry(tmp_path):
    from app.db import SCHEMA, init_db
    path = tmp_path / "old.db"
    old = connect(path)
    old.executescript(SCHEMA.split("-- WhatsApp reminders")[0])  # the schema before this feature
    add(old, type="credit", amount_paise=55000, customer_name="Ramesh")
    dump = [l for l in old.iterdump() if "INSERT" in l]
    init_db(old)
    init_db(old)
    assert [l for l in old.iterdump() if "INSERT" in l] == dump
    reminders.save_contact(old, 1, PHONE, True)
    old.executescript("DROP TABLE whatsapp_reminders; DROP TABLE customer_contacts;")  # the way back
    assert [l for l in old.iterdump() if "INSERT" in l] == dump
    old.close()


def test_resetting_the_sample_data_still_works_and_forgets_numbers(shop, conn, db_file):
    card = contact(shop, conn)
    shop.post("/api/reminders", json=body(card))
    assert shop.post("/api/demo/reset", json={"mode": "sample"}).status_code == 200
    assert records(db_file) == [] and conn.execute("SELECT COUNT(*) FROM customer_contacts").fetchone()[0] == 0


def test_the_settings_files_hold_placeholders_only():
    """Every setting the code reads is documented, passed to Docker, and left empty."""
    import re
    from pathlib import Path
    root = Path(__file__).parents[2]
    if not (root / ".env.example").exists():
        pytest.skip("project files are not in this image")
    used = set(re.findall(r'"(WHATSAPP_[A-Z_]+)"', (root / "backend/app/whatsapp.py").read_text("utf-8")))
    example = dict(re.findall(r"^(WHATSAPP_[A-Z_]+)=(.*)$", (root / ".env.example").read_text("utf-8"), re.M))
    compose = set(re.findall(r"^\s+(WHATSAPP_[A-Z_]+):", (root / "docker-compose.yml").read_text("utf-8"), re.M))
    assert used == set(example) == compose
    assert {k: v.strip() for k, v in example.items() if v.strip()} == {
        "WHATSAPP_TEMPLATE_LANGUAGE": "en", "WHATSAPP_GRAPH_VERSION": "v27.0"}


# ----------------------------------------------------------- changing a number --

def number(shop, conn, name="Ramesh"):
    return shop.get(f"/api/customers/{cid(conn, name)}/whatsapp").json()


def test_changing_a_number_is_used_next_and_keeps_history_money_and_other_customers(shop, conn, db_file):
    assert number(shop, conn) == {"phone": None, "consent": False}
    contact(shop, conn, "Suresh", phone="98861 11111")
    shop.post("/api/reminders", json=body(contact(shop, conn)))
    before, history = money(db_file), records(db_file)
    card = contact(shop, conn, phone="+91 98860 54321")
    assert card["phone"] == "+91 98860 54321" and records(db_file) == history and money(db_file) == before
    assert number(shop, conn) == {"phone": "+91 98860 54321", "consent": True}
    assert number(shop, conn, "Suresh") == {"phone": "+91 98861 11111", "consent": True}
    r = shop.post("/api/reminders", json=body(card, confirm_repeat=True)).json()
    assert r["link"].startswith("https://wa.me/919886054321?")
    assert [x["phone"] for x in records(db_file)] == ["919845012345", "919886054321"]
    assert money(db_file) == before and ledger.balance_of(conn, cid(conn)) == 55000


def test_a_new_number_without_agreement_turns_reminders_off(shop, conn, db_file):
    contact(shop, conn)
    card = contact(shop, conn, phone="9886054321", consent=False)
    assert number(shop, conn) == {"phone": "+91 98860 54321", "consent": False}
    assert card["status"] == "needs_contact"
    assert shop.post("/api/reminders", json=body(card)).json()["error"] == "no_consent" and records(db_file) == []


@pytest.mark.parametrize("raw", ["12345", "+1 415 555 0100", "5845012345", "+91 98860 5432"])
def test_an_invalid_change_keeps_the_old_number_and_agreement(shop, conn, raw):
    contact(shop, conn)
    assert shop.put(f"/api/customers/{cid(conn)}/whatsapp", json={"phone": raw, "consent": True}).status_code == 422
    assert number(shop, conn) == {"phone": "+91 98450 12345", "consent": True}


def test_an_unknown_customer_has_no_number(shop):
    assert shop.get("/api/customers/999/whatsapp").status_code == 404
    assert shop.put("/api/customers/999/whatsapp", json={"phone": PHONE, "consent": True}).status_code == 404

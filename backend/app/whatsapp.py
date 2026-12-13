"""Meta's WhatsApp Cloud API: settings from the environment, one send call, and webhook parsing.

Nothing here touches the database, and nothing here pretends: `send_template` either returns the message
id WhatsApp gave us, raises `NotSent` (it was certainly not sent), or raises `NoAnswer` (we cannot know)."""
from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import logging
import os
import re
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass, field

log = logging.getLogger("bahicheck.whatsapp")

GRAPH_URL = "https://graph.facebook.com"
TIMEOUT_SECONDS = 12
DEFAULT_MESSAGE = ("Namaste {name} ji! Your pending balance at our shop is {balance}. "
                   "Kindly let us know when you can make the payment. Thank you!")


class NotSent(Exception):
    """WhatsApp refused the message, or was never reached."""

    def __init__(self, message: str, code: str):
        super().__init__(message)
        self.message, self.code = message, code


class NoAnswer(Exception):
    """The request left, but no usable answer came back. It may or may not have been sent."""


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


@dataclass(frozen=True)
class Settings:
    token: str = field(repr=False)  # never printed or logged
    app_secret: str = field(repr=False)
    verify_token: str = field(repr=False)
    phone_number_id: str
    template: str
    language: str
    version: str
    message: str
    problems: tuple[str, ...]  # setting names only, never values

    @property
    def configured(self) -> bool:
        return not self.problems

    @property
    def delivery_updates(self) -> bool:
        return bool(self.app_secret and self.verify_token)


def _valid_message(text: str) -> bool:
    """{name} and {balance} once each, not at the very start or end (a Meta template rule)."""
    return sorted(re.findall(r"\{(\w*)\}", text)) == ["balance", "name"] and len(text) <= 900 \
        and not text.startswith("{") and not text.endswith("}") and "\n" not in text


def settings() -> Settings:
    token, phone_id = _env("WHATSAPP_ACCESS_TOKEN"), _env("WHATSAPP_PHONE_NUMBER_ID")
    template, language = _env("WHATSAPP_TEMPLATE_NAME"), _env("WHATSAPP_TEMPLATE_LANGUAGE", "en")
    version, message = _env("WHATSAPP_GRAPH_VERSION", "v27.0"), _env("WHATSAPP_TEMPLATE_TEXT", DEFAULT_MESSAGE)
    checks = {
        "WHATSAPP_ACCESS_TOKEN": bool(token) and not re.search(r"\s", token),
        "WHATSAPP_PHONE_NUMBER_ID": bool(re.fullmatch(r"[0-9]{5,30}", phone_id)),
        "WHATSAPP_TEMPLATE_NAME": bool(re.fullmatch(r"[a-z0-9_]{1,512}", template)),
        "WHATSAPP_TEMPLATE_LANGUAGE": bool(re.fullmatch(r"[a-z]{2,3}(_[A-Z]{2})?", language)),
        "WHATSAPP_GRAPH_VERSION": bool(re.fullmatch(r"v[0-9]{1,3}\.[0-9]", version)),
        "WHATSAPP_TEMPLATE_TEXT": _valid_message(message),
    }
    return Settings(token=token, app_secret=_env("WHATSAPP_APP_SECRET"),
                    verify_token=_env("WHATSAPP_WEBHOOK_VERIFY_TOKEN"), phone_number_id=phone_id,
                    template=template, language=language, version=version,
                    message=message if _valid_message(message) else DEFAULT_MESSAGE,
                    problems=tuple(k for k, ok in checks.items() if not ok))


def render(message: str, name: str, balance: str) -> str:
    values = {"name": name, "balance": balance}
    return re.sub(r"\{(name|balance)\}", lambda m: values[m.group(1)], message)


def _refusal(status: int, code: int | None) -> NotSent:
    if code == 190 or status == 401:
        text = "WhatsApp rejected the access token. It may have expired."
    elif code in (4, 80007, 130429, 131048, 131056) or status == 429:
        text = "WhatsApp is limiting messages right now. Try again later."
    elif code is not None and 132000 <= code < 133000:
        text = "WhatsApp did not accept the message template. Check that it is approved and matches."
    elif code == 131030:
        text = "This number is not on the WhatsApp test account's allowed list."
    elif code == 131026:
        text = "WhatsApp can't deliver to this number. It may not be on WhatsApp."
    else:
        text = "WhatsApp refused the message."
    return NotSent(f"{text} Nothing was sent.", str(code or f"http_{status}"))


def send_template(s: Settings, *, to: str, name: str, balance: str, reference: str) -> str:
    """Send the approved template once and return WhatsApp's message id. Never retries: a retry could
    send the same reminder twice, because the Cloud API documents no idempotency key."""
    if not s.configured:
        raise NotSent("WhatsApp sending is not set up. Nothing was sent.", "not_configured")
    values = {"name": name, "balance": balance}
    order = re.findall(r"\{(\w+)\}", s.message)  # {{1}}, {{2}} in the approved template
    body = {
        "messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "template",
        "template": {"name": s.template, "language": {"code": s.language}, "components": [
            {"type": "body", "parameters": [{"type": "text", "text": values[k]} for k in order]}]},
        "biz_opaque_callback_data": reference,  # comes back in webhooks, so a lost answer can be matched
    }
    req = urllib.request.Request(
        f"{GRAPH_URL}/{s.version}/{s.phone_number_id}/messages", data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": f"Bearer {s.token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as res:
            data = json.loads(res.read(200_000))
    except urllib.error.HTTPError as exc:
        if exc.code >= 500:
            log.warning("WhatsApp server error: http %s", exc.code)
            raise NoAnswer from None
        try:
            code = int(json.loads(exc.read(200_000))["error"]["code"])
        except (OSError, ValueError, KeyError, TypeError):
            code = None
        log.warning("WhatsApp refused a message: http %s, code %s", exc.code, code)
        raise _refusal(exc.code, code) from None
    except urllib.error.URLError as exc:
        # Never connected: certainly not sent. Anything else (a timeout after connecting) is unknown.
        if isinstance(exc.reason, (socket.gaierror, ConnectionRefusedError)):
            raise NotSent("Can't reach WhatsApp. Check the internet connection. Nothing was sent.",
                          "unreachable") from None
        raise NoAnswer from None
    except (OSError, ValueError, http.client.HTTPException):
        raise NoAnswer from None
    try:
        message_id = data["messages"][0]["id"]
    except (KeyError, IndexError, TypeError):
        raise NoAnswer from None
    if not isinstance(message_id, str) or not message_id:
        raise NoAnswer
    return message_id


# ----------------------------------------------------------------- webhook --

def valid_signature(s: Settings, body: bytes, header: str | None) -> bool:
    """X-Hub-Signature-256: HMAC-SHA256 of the raw body with the app secret. No secret: refuse all."""
    if not s.app_secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(s.app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), header[7:].encode())


def _dicts(value: object) -> list[dict]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def parse_statuses(s: Settings, payload: object) -> list[dict]:
    """[{id, reference, state, code}] for our own number. Anything unexpected is skipped."""
    out = []
    for entry in _dicts(payload.get("entry")) if isinstance(payload, dict) else []:
        for change in _dicts(entry.get("changes")):
            value = change.get("value")
            meta = value.get("metadata") if isinstance(value, dict) else None
            if not isinstance(meta, dict) or str(meta.get("phone_number_id")) != s.phone_number_id:
                continue
            for st in _dicts(value.get("statuses")):
                if st.get("status") not in ("sent", "delivered", "read", "failed"):
                    continue
                errors = _dicts(st.get("errors"))
                out.append({"id": str(st.get("id") or ""), "state": st["status"],
                            "reference": str(st.get("biz_opaque_callback_data") or ""),
                            "code": str(errors[0].get("code") or "")[:40] or None if errors else None})
    return out

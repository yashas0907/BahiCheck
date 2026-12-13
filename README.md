# BahiCheck

**Your shop's khata. Just speak.**

BahiCheck is a voice-first bookkeeping assistant for Indian kirana shopkeepers. Say
*"Ramesh took 250 rupees worth of groceries on credit"* or *"Ramesh ge 250 rupees udhaar haaku"*,
check what BahiCheck understood, tap **Confirm**, and the customer's khata (udhaar balance) is
updated. Ask *"Who still owes me money?"* and get an answer computed from your saved records.

Built for **Scaler × Wispr Flow — India Runs on Voice, Round 2 (Build)**.
Theme: livelihoods & small business · State: Karnataka.

---

## Live demo

**https://bahicheck.onrender.com** (Render free tier). The first visit after a quiet period can take up to a minute while the service wakes up. The demo resets to the labelled sample data whenever it restarts, so entries are not kept permanently (see [the guide, §13](docs/ARCHITECTURE_AND_DATABASE_GUIDE.md#13-render-persistence-after-restart-or-redeploy)). The hosted demo runs whatever was last deployed; work on unmerged branches is not on it. Use Chrome and allow the microphone for voice; typing works everywhere.

## Quick start (evaluators)

```bash
git clone -b sprint-financial-safety https://github.com/yashas0907/BahiCheck bahicheck
cd bahicheck
docker compose up --build
```

The latest work, including WhatsApp reminders and the landing page, is on the branch
`sprint-financial-safety`. The default branch, `main`, is older and does not have it.

Open **http://localhost:8000** (landing page: **http://localhost:8000/welcome**). No `.env`, API keys, or extra services are needed.
The first build takes a few minutes (Node + Python images); later starts are fast.
To rebuild after code changes: `docker compose up --build` (always use `--build` after pulling new code: plain `up` reuses an older image if one exists).

Demo-day instructions, the verified demo sequence and claims to avoid: **[docs/FINAL_DEMO_READINESS.md](docs/FINAL_DEMO_READINESS.md)**.

The app starts with **clearly-labelled sample data** (customers Ramesh, Suresh, Lakshmi, Anil,
each entry tagged *Sample*). Use **"Start with an empty khata"** on the dashboard to wipe it and
record your own. Your own entries are never marked as sample.

> **Voice input — use Google Chrome (recommended)** and allow microphone access.
> Voice relies on the browser's Web Speech API (`SpeechRecognition` / `webkitSpeechRecognition`),
> which not every browser provides. BahiCheck checks for it at runtime: if it is present the mic
> is enabled; if it is missing (for example in Firefox) the app says so and the text box keeps
> working. Other browsers that expose the API, such as Edge or Safari, may work but have
> **not been tested** with BahiCheck.
> `http://localhost` counts as a secure origin, so the mic works there. If you open the app
> from another device by LAN IP (plain `http://192.168…`), browsers block the microphone —
> use the text box instead, or serve over HTTPS.

---

## What works

| Flow | Status |
|---|---|
| Tap mic → speak → live transcript (Web Speech API, `en-IN`, `kn-IN` beta) | Implemented |
| Idle / listening / processing / error / unsupported / permission-denied states | Implemented + unit-tested |
| Text input fallback (same pipeline as voice) | Implemented + tested |
| Deterministic parsing: customer, amount, udhaar / repayment / sale, cash / UPI, items | Implemented + tested |
| Entry dates: today, yesterday, day before yesterday, "3 days ago", weekdays, "3 December" (English / Hindi / Kannada); shown with the weekday on the card; unclear dates are asked about, never dated today | Implemented + tested |
| Add a customer with no money ("Add a new customer named Ravi", "ಹೊಸ ಗ್ರಾಹಕ ರವಿ ಸೇರಿಸಿ") after a yes; never duplicated | Implemented + tested |
| Payments checked against the real balance: unknown payer, customer who owes nothing, or more than owed → asked, never saved as said | Implemented + tested |
| Clarification when amount / name / type / method is unclear (never guesses) | Implemented + tested |
| WhatsApp balance reminder by voice, typing or from a khata: real balance, exact message shown, customer's agreement recorded, nothing without a yes, never changes the ledger | Implemented + tested. **By hand** (BahiCheck opens WhatsApp, the shopkeeper presses Send) without setup. **Automatic** sending needs a WhatsApp Business account and an approved template, and has been tested only against a local stand-in ([setup](docs/WHATSAPP_SETUP.md)) |
| Landing page at `/welcome` | Implemented |
| Confirmation card with Confirm & save / Edit / Cancel, live balance preview | Implemented |
| Nothing is saved before Confirm; double-tap protection (idempotent request id) | Implemented + tested |
| Undo / cancel an entry via an audited reversal (history is never rewritten) | Implemented + tested |
| Questions answered from the database ("How much does Ramesh owe me?", "Who still owes me money?", "How much did I receive through UPI today?", "Show me today's transactions", "How much credit did I give today?") | Implemented + tested |
| Spoken replies (browser speech synthesis, can be turned off) | Implemented |
| Dashboard, Khata (customer ledgers with running balance), Transactions history | Implemented |
| Docker Compose single-port deployment with persistent volume | Implemented |

---

## Architecture

```
Browser (React + TypeScript, Vite build)
  │  Web Speech API  → transcript text (audio never reaches BahiCheck)
  │  speechSynthesis → spoken reply
  ▼  same-origin /api/* (JSON)
FastAPI (Python 3.12)  ── serves the built UI on the same port
  ├─ parser.py     deterministic speech → draft transaction (no paid APIs, no LLM)
  ├─ assistant.py  routes a transcript to "draft for confirmation" or "answer a question"
  ├─ queries.py    natural-language questions → SQL over saved records
  ├─ ledger.py     validation, append-only entries, reversals, balances, totals
  └─ db.py         SQLite (WAL, foreign keys, CHECK constraints)
SQLite file on a Docker named volume (/data/bahicheck.db)
```

One container, one port (8000). The frontend calls `/api/...` on the same origin, so there is no
CORS or proxy configuration to get wrong.

### Money & data integrity

- All amounts are **integer paise** (`INTEGER CHECK (amount_paise > 0)`); conversion from text uses `Decimal`. No floats touch the ledger.
- **Outstanding balance = Σ confirmed udhaar − Σ confirmed repayments.** Cash/UPI sales never change a balance.
- Entries are **append-only**. "Cancel" / "Undo" inserts a reversal row linked to the original (`reverses_id`, unique) with a reason; the original stays visible, marked *Cancelled*. Totals and balances exclude both.
- Database constraints enforce valid types/methods, a customer for udhaar/repayments, and positive amounts — even if the API layer had a bug.
- **Idempotent saves:** every confirmation card carries a `client_request_id`; a retried or double-tapped save returns the existing entry instead of writing twice.
- A **new customer is only created** when the confirmation card showed "new customer" and the shopkeeper confirmed. Close name matches ("Rameshh" → "Ramesh") are suggested.
- Times stored as UTC epoch seconds; "today"/"yesterday" use **India Standard Time** (UTC+05:30).
- A payment from a customer who is not in the khata, who owes nothing, or who pays more than they owe is **asked about**, never saved as heard. An advance (negative balance) only happens when the shopkeeper explicitly picks the larger amount or *Repayment*.
- **Adding a customer writes no transaction** (no ₹0 entries). A same-name customer is never created twice (409). A **same-sounding** name in either script (ರವಿ when Ravi exists, Laxmi when Lakshmi exists) is refused by the server (409 `similar_customer`) unless the card showed the warning and the shopkeeper still confirmed a different person. Other look-alikes (Rmesh/Ramesh) are suggested. Customers are never merged.
- An entry's date (`occurred_at`) is what was said; `created_at` is when it was saved. Past dates are stored at 12:00 IST. Future dates and dates over a year old are refused.

### API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Health check (DB reachable) |
| GET | `/api/dashboard` | Today's totals, total outstanding, debtors, recent entries |
| GET | `/api/customers` | Customers with balances |
| GET | `/api/customers/{id}` | Customer ledger with running balance |
| GET | `/api/transactions?period=today\|yesterday\|week\|month\|all&type=` | History + period totals |
| POST | `/api/customers` | Add a customer with no entries (409 if the name exists, or a same-sounding one exists and `confirm_different` is not set) |
| POST | `/api/interpret` | Transcript → draft transaction, customer card **or** computed answer (never writes) |
| POST | `/api/interpret/reply` | An answer to the open card → update / confirm / cancel / undo / unclear (never writes) |
| POST | `/api/transactions/preview` | Validate an edited draft, show balance change (never writes) |
| POST | `/api/transactions` | Save a confirmed entry (idempotent on `client_request_id`) |
| POST | `/api/transactions/{id}/void` | Cancel via audited reversal |
| PUT / DELETE | `/api/customers/{id}/whatsapp` | Save or change a customer's WhatsApp number with their agreement, or withdraw it |
| GET | `/api/customers/{id}/reminder` | The reminder card: live balance, number, agreement, exact message (never writes) |
| GET | `/api/customers/{id}/reminders` · `/api/reminders/{id}` | Past reminders, or one of them |
| POST | `/api/reminders` | After a yes: prepare the WhatsApp link, or send it if WhatsApp Business is set up |
| GET | `/api/whatsapp/status` | Whether automatic sending is set up (no values shown) |
| GET / POST | `/api/whatsapp/webhook` | Meta's delivery updates, signature required |
| POST | `/api/demo/reset` | `{"mode":"sample"}` reload sample data · `{"mode":"empty"}` clear all (**unauthenticated**) |

Interactive docs: http://localhost:8000/api/docs

Full detail, with what was verified and what was not: **[docs/ARCHITECTURE_AND_DATABASE_GUIDE.md](docs/ARCHITECTURE_AND_DATABASE_GUIDE.md)**.

---

## Voice recognition — what it is and isn't

- Speech-to-text is done by the **browser's Web Speech API** (`SpeechRecognition` / `webkitSpeechRecognition`). In Chrome this sends audio to Google's speech service; BahiCheck's server only ever receives the resulting text. This is stated in the UI.
- **Languages offered:** English (India) `en-IN` (recommended — also understands common Hinglish and romanised Kannada bookkeeping words such as *udhaar, baaki, haaku, wapas, kotta, nagadu*) and Kannada `kn-IN` (**beta**: a small set of Kannada-script keywords such as ಉದ್ರಿ, ಬಾಕಿ, ಸಾಲ, ನಗದು, ರೂಪಾಯಿ and Kannada digits are parsed; this has only been tested with typed Kannada text, not with real Kannada speech).
- No accuracy claims are made for accents, noisy shops, or other languages. Replies are spoken in English.
- If recognition is unavailable, denied, or hears nothing, BahiCheck shows why and the text box works identically. Transcripts are never invented.
- Wispr Flow is **not** required by shopkeepers or evaluators.

## Transaction parsing — behaviour and limits

The parser (`backend/app/parser.py`) is rule-based and deterministic:

- **Amount:** digits (`250`, `1,500`, `1,50,000`, `₹99.50`, `1.5k`), English number words ("two hundred and fifty"), *dedh/dhai sau*, Hindi number words (*paanch sau*, *do hazaar*), Kannada number words in Latin or Kannada script (*innoora aivattu*, ಇನ್ನೂರ ಐವತ್ತು, ಇಪ್ಪತ್ತೈದು, ಎರಡೂವರೆ ಸಾವಿರ), Kannada/Devanagari digits. An unrecognised word that contains a Kannada number part makes BahiCheck ask for the amount rather than read part of it. Quantities like "2 kg" or "3 packets" are ignored. **If more than one candidate amount is heard, BahiCheck asks** instead of choosing.
- **Type:** repayment words (*repaid, returned, paid back, wapas, jama, kotta…*) → repayment; udhaar words (*credit, udhaar, baaki, khata, haaku, udri…*) → udhaar; sale words → sale. A bare "Suresh paid 500 via UPI" becomes a **repayment if Suresh owes money, otherwise a sale** — and the card says which rule was applied so the shopkeeper can change it.
- **Method:** cash / UPI (GPay, PhonePe, Paytm, QR…). Asked for if missing or contradictory.
- **Customer:** matched against existing customers first (case-insensitive, handles "Ramesh's", "Ramesh ge", ರಮೇಶ್‌ಗೆ), then by sentence position ("X took…", "from X").
- **Limits:** one entry per sentence; complex sentences ("Ramesh and Suresh each took 100") are not split; homonyms of names and items can confuse it; a longer spoken name that contains a saved one ("Ramesh Kumar" when Ramesh is saved) is asked about: "Which customer — Ramesh or Ramesh Kumar?".

---

## Local development (without Docker)

Requirements: Python 3.12+ and Node 20+.

```bash
# backend (terminal 1)
cd backend
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000

# frontend (terminal 2) — dev server with hot reload, proxies /api to :8000
cd frontend
npm install
npm run dev                     # http://localhost:5173
```

Or build the UI once (`cd frontend && npm run build`) and open http://localhost:8000 — FastAPI serves `frontend/dist`.

## Tests

```bash
cd backend && python -m pytest -q        # ledger, parser, queries, API, persistence, customers, dates
cd frontend && npm test                  # speech hook states, voice→confirm→save flow, formatting
cd frontend && npx tsc -b && npm run build
```

Status on branch `sprint-financial-safety`. Tests, type check and build: 13 Dec 2026. Docker, API and browser-width checks: 5 Dec 2026, on the earlier `phase1-financial-accuracy` branch, not repeated since.

| Check | Result |
|---|---|
| Backend `pytest` | **781 passed** on Python 3.14 (WhatsApp is a local stand-in) |
| Frontend `vitest` | **104 passed** (speech is simulated) |
| `tsc -b`, `vite build` | clean |
| Docker | image built from scratch (`--no-cache --pull`), healthy, Python 3.12.16, non-root; 18/18 API checks; data survived `restart` and `down`/`up` on the named volume |
| API run against a throwaway database | 18/18 checks (health, customers, cross-script duplicate refused, Kannada number words, unknown/zero/over payments, dates, idempotent save, void); data survived a server restart |
| Browser, typed input, 375 / 390 / 768 / 1024 / 1440 px | every screen and card (confirm, customer, overpayment, date needed, date picker, unknown payer, look-alike): no horizontal overflow, no clipped text, no overlapping controls, no app console errors |
| Real microphone | **Not tested in this phase.** Use [docs/VOICE_TEST_CHECKLIST.md](docs/VOICE_TEST_CHECKLIST.md) |

## Configuration

Nothing is required. Optional variables (see `.env.example`):

| Variable | Default | Meaning |
|---|---|---|
| `BAHICHECK_PORT` | `8000` | Host port in docker compose |
| `SEED_DEMO_DATA` | `true` | Load labelled sample data the first time the database is created |
| `BAHICHECK_DB_PATH` | `/data/bahicheck.db` (Docker) / `backend/data/bahicheck.db` (local) | SQLite file |
| `WHATSAPP_…` | empty | Automatic WhatsApp reminders, see [docs/WHATSAPP_SETUP.md](docs/WHATSAPP_SETUP.md) |

Data lives in the `bahicheck-data` Docker volume and survives `docker compose down` / `up`.
`docker compose down -v` deletes it.

## Known limitations

- **Prototype: single shop, no login.** Anyone who can reach the port can read and change the ledger, and `POST /api/demo/reset` wipes it in one request. Run it on a trusted machine/network only.
- **No backups or export.** With Docker the named volume is the only copy; on the Render free plan nothing persists across restarts.
- Voice recognition quality depends on the browser's speech service; Kannada support is beta and has not been measured with real Kannada speakers. Replies are spoken in English.
- A name said in Kannada script is saved in Kannada script (ರವಿ). If "Ravi" already exists, BahiCheck matches an entry to Ravi (with a note) and refuses to add ರವಿ as a new customer unless the shopkeeper confirms a different person; it cannot tell two real people with the same name apart.
- Voice "undo" only cancels the last entry saved on the Speak screen since it was opened (leaving the screen resets it), and says so. Older entries are cancelled from History. This is deliberate: "undo" never reaches an older entry by mistake.
- One entry per sentence; "Ramesh and Suresh each took 100" is not split.
- No OCR/handwritten ledger reconciliation, SMS, scheduled or bulk reminders, or multi-device sync.
- **WhatsApp reminders:** no real message has been sent through the API yet. Meta must approve the template, and its policy restricts debt collection, so approval is not certain. Customer phone numbers are stored unencrypted in the SQLite file.

## Safe to demo / do not claim

**Safe to demo** (covered by automated tests and the browser pass above): voice or typed entry → card → confirm; clarifying questions answered by voice or typing; cancel, undo, repeated "yes" saving once; adding a customer with no money; unknown payer / owes-nothing / overpayment questions; dates with the weekday; balance questions; Kannada keywords typed or (beta) spoken; `docker compose up` with a persistent volume.

**Do not claim:** that BahiCheck has delivered a WhatsApp message through the API, or knows that a hand-sent one was sent; production readiness; security, multi-user or multi-shop support; data persistence on the hosted Render demo; measured speech accuracy (accents, noise, Kannada speech); browsers other than Chrome; that BahiCheck itself does speech recognition (the browser does; in Chrome audio goes to Google).

## Project layout

```
backend/app/        FastAPI app, parser, ledger, queries, seed data
backend/tests/      pytest suite
docs/               architecture & database guide, real-microphone checklist, demo guide
frontend/src/       React UI (views/, components/, lib/speech.ts, lib/api.ts)
frontend/src/test/  Vitest + Testing Library suite
Dockerfile          multi-stage build (Node → Python)
docker-compose.yml  one service, port 8000, persistent volume
```

## License

MIT — see `LICENSE`.

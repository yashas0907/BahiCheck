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

**https://bahicheck.onrender.com** (Render free tier). The first visit after a quiet period can take up to a minute while the service wakes up. The demo resets to the labelled sample data whenever it restarts, so entries are not kept permanently. Use Chrome and allow the microphone for voice; typing works everywhere.

## Quick start (evaluators)

```bash
git clone https://github.com/yashas0907/BahiCheck bahicheck
cd bahicheck
docker compose up
```

Open **http://localhost:8000**. No `.env`, API keys, or extra services are needed.
The first build takes a few minutes (Node + Python images); later starts are fast.
To rebuild after code changes: `docker compose up --build`.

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
| Deterministic parsing: customer, amount, udhaar / repayment / sale, cash / UPI, items, "yesterday" | Implemented + tested |
| Clarification when amount / name / type / method is unclear (never guesses) | Implemented + tested |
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
- Repayments larger than the outstanding amount are allowed but flagged (the excess becomes an advance).

### API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Health check (DB reachable) |
| GET | `/api/dashboard` | Today's totals, total outstanding, debtors, recent entries |
| GET | `/api/customers` | Customers with balances |
| GET | `/api/customers/{id}` | Customer ledger with running balance |
| GET | `/api/transactions?period=today\|yesterday\|week\|month\|all&type=` | History + period totals |
| POST | `/api/interpret` | Transcript → draft transaction **or** computed answer (never writes) |
| POST | `/api/transactions/preview` | Validate an edited draft, show balance change (never writes) |
| POST | `/api/transactions` | Save a confirmed entry (idempotent on `client_request_id`) |
| POST | `/api/transactions/{id}/void` | Cancel via audited reversal |
| POST | `/api/demo/reset` | `{"mode":"sample"}` reload sample data · `{"mode":"empty"}` clear all |

Interactive docs: http://localhost:8000/api/docs

---

## Voice recognition — what it is and isn't

- Speech-to-text is done by the **browser's Web Speech API** (`SpeechRecognition` / `webkitSpeechRecognition`). In Chrome this sends audio to Google's speech service; BahiCheck's server only ever receives the resulting text. This is stated in the UI.
- **Languages offered:** English (India) `en-IN` (recommended — also understands common Hinglish and romanised Kannada bookkeeping words such as *udhaar, baaki, haaku, wapas, kotta, nagadu*) and Kannada `kn-IN` (**beta**: a small set of Kannada-script keywords such as ಉದ್ರಿ, ಬಾಕಿ, ಸಾಲ, ನಗದು, ರೂಪಾಯಿ and Kannada digits are parsed; this has only been tested with typed Kannada text, not with real Kannada speech).
- No accuracy claims are made for accents, noisy shops, or other languages. Replies are spoken in English.
- If recognition is unavailable, denied, or hears nothing, BahiCheck shows why and the text box works identically. Transcripts are never invented.
- Wispr Flow is **not** required by shopkeepers or evaluators.

## Transaction parsing — behaviour and limits

The parser (`backend/app/parser.py`) is rule-based and deterministic:

- **Amount:** digits (`250`, `1,500`, `1,50,000`, `₹99.50`, `1.5k`), English number words ("two hundred and fifty"), *dedh/dhai sau*, *hazaar/saavira*, Kannada/Devanagari digits. Quantities like "2 kg" or "3 packets" are ignored. **If more than one candidate amount is heard, BahiCheck asks** instead of choosing.
- **Type:** repayment words (*repaid, returned, paid back, wapas, jama, kotta…*) → repayment; udhaar words (*credit, udhaar, baaki, khata, haaku, udri…*) → udhaar; sale words → sale. A bare "Suresh paid 500 via UPI" becomes a **repayment if Suresh owes money, otherwise a sale** — and the card says which rule was applied so the shopkeeper can change it.
- **Method:** cash / UPI (GPay, PhonePe, Paytm, QR…). Asked for if missing or contradictory.
- **Customer:** matched against existing customers first (case-insensitive, handles "Ramesh's", "Ramesh ge", ರಮೇಶ್‌ಗೆ), then by sentence position ("X took…", "from X").
- **Limits:** one entry per sentence; complex sentences ("Ramesh and Suresh each took 100") are not split; homonyms of names and items can confuse it; when a known name is a prefix of a longer spoken name ("Ramesh Kumar") the known customer is proposed — the confirmation card makes this visible and editable.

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
cd backend && python -m pytest -q        # ledger, parser, queries, API, persistence
cd frontend && npm test                  # speech hook states, voice→confirm→save flow, formatting
```

## Configuration

Nothing is required. Optional variables (see `.env.example`):

| Variable | Default | Meaning |
|---|---|---|
| `BAHICHECK_PORT` | `8000` | Host port in docker compose |
| `SEED_DEMO_DATA` | `true` | Load labelled sample data the first time the database is created |
| `BAHICHECK_DB_PATH` | `/data/bahicheck.db` (Docker) / `backend/data/bahicheck.db` (local) | SQLite file |

Data lives in the `bahicheck-data` Docker volume and survives `docker compose down` / `up`.
`docker compose down -v` deletes it.

## Known limitations

- Prototype: single shop, no login. Anyone who can reach the port can read and change the ledger — run it on a trusted machine/network.
- Voice recognition quality depends on the browser's speech service; Kannada support is beta.
- No OCR/handwritten ledger reconciliation, SMS reminders, or multi-device sync yet.

## Project layout

```
backend/app/        FastAPI app, parser, ledger, queries, seed data
backend/tests/      pytest suite
frontend/src/       React UI (views/, components/, lib/speech.ts, lib/api.ts)
frontend/src/test/  Vitest + Testing Library suite
Dockerfile          multi-stage build (Node → Python)
docker-compose.yml  one service, port 8000, persistent volume
```

## License

MIT — see `LICENSE`.

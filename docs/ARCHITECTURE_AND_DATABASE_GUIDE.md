# BahiCheck — architecture and database guide

Written from the code and config on branch `phase1-financial-accuracy` (commit `1f003ca` and
later). Each section says where its facts come from. **Verified** means read in the code or config
named, or checked by running it locally. **Not verified** marks what depends on a hosting
platform's behaviour that was not tested from this repository.

---

## 1. Architecture at a glance

One process serves both the API and the built UI on one port. There is no separate frontend host.

```mermaid
flowchart TD
    subgraph Browser["Browser (Chrome recommended)"]
        MIC["Microphone"] --> WSA["Web Speech API<br/>SpeechRecognition (en-IN / kn-IN)"]
        WSA -->|transcript text| UI["React 19 + TypeScript UI<br/>views/Assistant.tsx"]
        TXT["Text box (same pipeline)"] --> UI
        UI --> CARD["ConfirmCard / CustomerCard<br/>(nothing saved until Confirm)"]
        UI --> TTS["speechSynthesis<br/>(spoken question / confirmation)"]
    end
    UI -->|"POST /api/interpret<br/>POST /api/interpret/reply"| API
    CARD -->|"POST /api/transactions/preview<br/>POST /api/transactions<br/>POST /api/customers"| API
    subgraph Server["One container / one uvicorn process (port 8000)"]
        API["FastAPI app — backend/app/main.py"]
        API --> AS["assistant.py<br/>route: entry / question / customer / command"]
        API --> CV["conversation.py<br/>answer to the open card (never writes)"]
        AS --> PA["parser.py + dates.py + translit.py<br/>deterministic rules, no LLM"]
        AS --> QU["queries.py<br/>questions → SQL"]
        CV --> PA
        API --> LE["ledger.py<br/>validation, append-only writes, balances"]
        AS --> LE
        LE --> DB[("SQLite file<br/>BAHICHECK_DB_PATH")]
        QU --> DB
        API --> ST["Static files: built UI (frontend/dist or /app/static)"]
    end
```

- In Chrome, the audio is processed by Google's speech service as part of the Web Speech API.
  BahiCheck's server only receives text.
- No paid API and no language model are called anywhere. `backend/requirements.txt` lists only
  `fastapi`, `uvicorn` and `pydantic`. Verified.

## 2. Frontend structure and routing

| Path | Role |
|---|---|
| `frontend/src/main.tsx`, `App.tsx` | Shell, side nav (desktop) and bottom nav (mobile). Bumps a `version` counter after writes so views refetch. |
| `src/lib/nav.ts` | **Hash routing**: `#/home`, `#/speak`, `#/speak/type`, `#/khata`, `#/khata/{customerId}`, `#/history`. An unknown hash falls back to `home`. No router library is used. |
| `src/views/Dashboard.tsx` | Today's totals, outstanding, debtors, recent entries; sample/empty reset buttons |
| `src/views/Assistant.tsx` | Mic / text input, the conversation state machine (`phase`), spoken prompts, undo of the last entry saved on this screen |
| `src/views/Customers.tsx` | Khata list, and one customer's ledger with a running balance |
| `src/views/Transactions.tsx` | History by period, cancel (void) an entry |
| `src/components/ConfirmCard.tsx` | Editable transaction card: preview, missing fields, chips, date row, Confirm & save |
| `src/components/CustomerCard.tsx` | "Add customer, no money recorded" card |
| `src/components/VoiceControls.tsx`, `AnswerCard.tsx`, `common.tsx` | Mic button, answers, shared bits |
| `src/lib/speech.ts` | `useSpeechRecognition`: `continuous=false`, `interimResults=true`, maps browser errors to friendly messages |
| `src/lib/voiceReplies.ts` | `speechSynthesis` wrapper for spoken replies (on/off, playback speed) |
| `src/lib/api.ts` | Typed `fetch` wrapper for every endpoint, `newRequestId()` |
| `src/lib/format.ts` | ₹ formatting, paise↔rupees, IST day keys, date labels |

In development, `vite.config.ts` proxies `/api` to `http://127.0.0.1:8000`. In production the
same origin serves both, so there is no CORS configuration, and none is needed. Verified:
`main.py` adds no CORS middleware.

## 3. Backend routes and logic

All routes are in `backend/app/main.py`. Each request opens its own SQLite connection (`get_conn`).

| Method | Path | Writes? | What it does |
|---|---|---|---|
| GET | `/api/health` | no | `SELECT 1`, then returns status, version and IST time |
| GET | `/api/dashboard` | no | Today's totals, outstanding, debtors, recent entries |
| GET | `/api/customers` | no | Customers with balances and the total outstanding |
| POST | `/api/customers` | **yes** | Adds a customer with **no** transaction. 409 `customer_exists` for the same name; 409 `similar_customer` for a same-sounding name in either script unless `confirm_different: true`. |
| GET | `/api/customers/{id}` | no | One customer's entries with a running balance |
| GET | `/api/transactions?period=&type=` | no | History and period totals (today/yesterday/week/month/all) |
| POST | `/api/interpret` | no | Transcript → transaction draft, customer card, answer, command or "not understood" |
| POST | `/api/interpret/reply` | no | Answer to the open card → `update` / `confirm` / `cancel` / `undo` / `unclear` |
| POST | `/api/transactions/preview` | no | Validates an edited draft and returns the balance before/after, warnings, likely duplicate |
| POST | `/api/transactions` | **yes** | Saves a confirmed entry, idempotent on `client_request_id`. A new same-sounding customer needs `confirm_different_customer: true`. |
| POST | `/api/transactions/{id}/void` | **yes** | Cancels an entry by appending a reversal row |
| POST | `/api/demo/reset` | **yes** | `sample`: wipes and reloads sample data. `empty`: wipes everything. **Unauthenticated** (see §15). |
| GET | `/api/docs` | no | Swagger UI |

Errors from `ledger.LedgerError` become JSON `{error, message, ...}` with the right status code.

## 4. Speech flow

1. **Listening.** The user taps the mic. `useSpeechRecognition.start(lang)` runs with `lang` set
   to `en-IN` or `kn-IN`. Chrome ends the session after a pause, and the final transcript goes to
   `Assistant`.
2. **No card open.** `POST /api/interpret` returns a draft and a question.
3. **Card open.** The answer goes to `POST /api/interpret/reply` together with a **pending**
   object (the card's fields plus the open question). The server is stateless: the browser
   carries the context.
   - `update` returns a fresh card.
   - `confirm` triggers the card's `trySave()`.
   - `cancel` discards the card.
   - `undo` voids the last entry saved on the Speak screen since it was opened (§11).
   - `unclear` keeps the card and repeats the question.
4. **Speaking back.** `speechSynthesis` speaks the question or the confirmation sentence: for
   example "Add 250 rupees to Ramesh's outstanding balance?", with "Dated Thursday 3 December."
   first for older entries. After speaking, the app listens again for the answer.
5. **Saving.** Nothing is written until `trySave()` runs after a spoken or tapped yes. A repeated
   yes re-sends the same `client_request_id`, so no second entry is written.

## 5. How languages are interpreted

Source: `parser.py`, `dates.py`, `translit.py`, `queries.py`, `conversation.py`.

- **`normalise()`.** Lower-cases the text and converts Kannada and Devanagari digits. Kannada
  loan-words (ರೂಪಾಯಿ, ಯುಪಿಐ…) become Latin through `KN_LOANWORDS`, and common Kannada words become
  romanised keys through `KN_ALIAS`.
- **Keyword sets.** Mixed English, Hinglish and romanised and script Kannada decide the type
  (credit/udhaar/baaki/saala/ಉದ್ರಿ…, repayment/wapas/kotru…, sale/bikri…), the method (cash,
  UPI/GPay/PhonePe…) and the question intents.
- **Amounts.** Digits, Indian grouping (`1,50,000`), `₹99.50`, `1.5k`, English number words,
  dedh/dhai sau, Hindi number words, Kannada number words in both scripts (including joining
  forms such as ಇನ್ನೂರ ಐವತ್ತು, 11–99 as one word such as ಇಪ್ಪತ್ತೈದು, and colloquial ಏಳ್ನೂರ). An
  unknown word containing a Kannada number part (ನೂರ, ಸಾವಿರ, ವತ್ತ) makes the amount "ask", never
  a partial read. More than one candidate amount → the app asks. Quantities ("2 kg") are ignored.
- **Names.** Matched against existing customers first.
  - **Kannada-script names** (ರಮೇಶ್) are transliterated and compared by phonetic key with Latin
    names (Ramesh).
  - **A cross-script match** is shown on the card, never applied silently.
  - **Similar Latin names** (Rmesh/Ramesh, Laxmi/Lakshmi) are *suggested*, never merged. A longer
    name containing a saved one ("Ramesh Kumar") is asked about: "Which customer — Ramesh or
    Ramesh Kumar?".
- **Dates (`dates.py`).**
  - **Understood:** today/yesterday (aaj, ninne, ನಿನ್ನೆ), day before yesterday (monne, ಮೊನ್ನೆ),
    "N days ago", weekdays in English/Hindi/Kannada (most recent past one), and calendar dates
    ("3 December", "Dec 3", "3/12").
  - **Hindi "kal":** counts as yesterday only next to a past-tense verb.
  - **Unclear → the app asks:** tomorrow, last week, two dates, a future date, more than a year
    ago, or a weekday said on that same weekday.
  - **Dates are never amounts.** Date words are blanked out before amount parsing.
- Replies are spoken in English only.

## 6. Parser output → confirmation card

`parse_transaction` returns a `ParsedDraft`:

- type, method, `amount_paise`, `customer_name`, description
- `amount_candidates`, `name_candidates`
- `missing`, notes
- `date_status` / `day`

`assistant.interpret` then applies the ledger rules below.

**A payment from a named customer is checked against their real balance (`_check_money_received`):**

| Situation | Result |
|---|---|
| Unknown name | Type cleared → "X is not in your khata yet. Was this a sale to X?" |
| Customer owes 0 | "X owes nothing right now. Was this a sale?" |
| Paid more than owed | Amount cleared, candidates `[said, owed]` → "X owes ₹B. Did X pay ₹A or ₹B?" |

**The rest of the draft:**

- A credit or repayment without a customer → `missing: ["customer"]`.
- A resolved non-today date → `draft.occurred_at`. An unclear date → `missing: ["date"]`.
- When nothing is missing, `ledger.preview()` fills `customer_id`, `is_new_customer`,
  `similar_customers`, the balance before and after, warnings and any `possible_duplicate`.
- The response has `status`: `ready` or `needs_clarification`. `ConfirmCard` disables
  **Confirm & save** while anything is missing.

## 7. Card → database transaction

`ConfirmCard.trySave()` sends `POST /api/transactions` with:

- type, method, `amount_paise`, `customer_name`, description, `occurred_at`
- `source` (voice/text), transcript
- `client_request_id`, generated once per card
- `allow_new_customer: true` only when the card showed *New customer*

`ledger.create_transaction`:

1. `normalise_input`:
   - The type/method pair must be valid.
   - The amount must be > 0 and within limits.
   - `occurred_at` must carry a timezone, be no more than 5 minutes in the future, and be no more
     than 366 days old.
2. `BEGIN IMMEDIATE`.
3. If the `client_request_id` already exists:
   - Same request → return the saved entry (`duplicate: true`, HTTP 200).
   - Different content → 409 `conflict`.
4. An unknown customer without `allow_new_customer` → 404 `customer_not_found`, and nothing is
   written. A new customer that sounds like a saved one (ರವಿ / Ravi) without
   `confirm_different_customer` → 409 `similar_customer`, and nothing is written.
5. Otherwise create the customer if needed, insert the transaction and `COMMIT`.

`POST /api/customers` → `ledger.create_customer`: one `customers` row and **no transaction row**.

## 8. Database schema (`backend/app/db.py`)

```
meta(key TEXT PK, value TEXT)                -- 'initialised' marker for first-run seeding
customers(id PK, name, name_key UNIQUE, is_sample, created_at)
transactions(
  id PK, customer_id → customers, type ∈ {credit, repayment, sale},
  method ∈ {credit, cash, upi}, amount_paise INTEGER > 0, description,
  source ∈ {voice, text, manual, sample}, transcript,
  occurred_at INTEGER (epoch s, UTC), created_at INTEGER,
  client_request_id UNIQUE, reverses_id UNIQUE → transactions, void_reason, is_sample,
  CHECK credit⇔method credit; repayment/sale⇔cash|upi; CHECK sale OR customer_id NOT NULL)
INDEX ix_txn_occurred(occurred_at), ix_txn_customer(customer_id)
VIEW active_transactions = rows that are not a reversal and have not been reversed
```

**Connection settings:**

- `PRAGMA foreign_keys=ON`, `journal_mode=WAL`, `synchronous=FULL`.
- Writes go through `write_tx` (`BEGIN IMMEDIATE` … `COMMIT`/`ROLLBACK`).
- The schema uses `CREATE … IF NOT EXISTS` only. **There is no migration system.** The date
  feature needed no schema change because `occurred_at` already existed.

`name_key` is the case-folded display name. Two different scripts ("Ravi" and "ರವಿ") give
different keys, so the database UNIQUE constraint does **not** stop that pair. The ledger does:
`ledger.likely_same_customers` compares phonetic keys (`translit.phonetic_key`) across scripts and
spellings, and `create_customer` / `create_transaction` refuse a same-sounding new customer with
409 `similar_customer` unless the request carries `confirm_different` /
`confirm_different_customer`. The cards set that flag only when their warning was on screen.

## 9. Exact database path and configuration

`db.db_path()` returns `BAHICHECK_DB_PATH` if set, else `DEFAULT_DB_PATH`.

| How it runs | Path | Source |
|---|---|---|
| Local `uvicorn` without the variable | `backend/data/bahicheck.db` (from `Path(__file__).parent.parent / "data"`) | `db.py` |
| Docker image | `/data/bahicheck.db` | `Dockerfile` `ENV BAHICHECK_DB_PATH=/data/bahicheck.db` |
| Tests | a per-test temp file | `backend/tests/conftest.py` sets `BAHICHECK_DB_PATH` via `monkeypatch` |

The parent folder is created on connect. WAL mode also creates `-wal` and `-shm` files next to
the database file.

## 10. Balance calculation

`ledger.balance_of` computes:

```sql
SUM(CASE type WHEN 'credit' THEN amount_paise WHEN 'repayment' THEN -amount_paise ELSE 0 END)
FROM active_transactions WHERE customer_id = ?
```

- Sales never change a balance.
- Cancelled entries and their reversal rows are excluded by the view.
- A negative balance is an **advance**. It can only happen when the shopkeeper explicitly chose
  the larger amount or chose Repayment for a customer who owes nothing.
- All money is integer paise. Text → paise uses `Decimal` (`money.py`).

## 11. Cancellation and undo

- **Cancel on the card.** Nothing was written, so nothing is undone.
- **Void (History, or "undo").** `void_transaction` appends a row with `reverses_id` pointing
  to the original, plus a `void_reason`. The original row is never updated or deleted.
  - A reversal cannot itself be reversed.
  - A second void → 409 `already_voided`.
- **Voice "undo".** Applies only to the last entry saved on the Speak screen since it was
  opened (`lastSavedRef`; the screen remounts when you navigate away). If a customer was added
  after that entry, undo does not reach back past it. With nothing to undo it says: "Undo only
  cancels the last entry saved on this screen, and there is none. To cancel an older entry, open
  History." This scope is deliberate: undo never reverses an older entry by mistake. Voice undo
  takes effect at once (no "are you sure"); a wrong undo is visible in History and the entry
  can be said again.
- **Demo reset is the only path that deletes rows** (`seed.clear_all`).

## 12. Docker persistence and volumes

From `Dockerfile` and `docker-compose.yml`:

- The image declares `VOLUME ["/data"]` and runs as the non-root user `bahi` (uid 10001), which
  owns `/data`.
- Compose mounts the **named volume** `bahicheck-data:/data` and sets
  `restart: unless-stopped`.
- **Data survives** `docker compose down` / `up`, container restarts and `--build` rebuilds,
  because the volume is kept.
- `docker compose down -v` deletes the volume, and with it the ledger.
- `SEED_DEMO_DATA` defaults to `true`. Sample data is loaded only on the **first** start of an
  empty database: the `meta.initialised` marker stops it from reseeding later.
- A healthcheck calls `/api/health` every 15 s.

## 13. Render persistence after restart or redeploy

From `render.yaml`:

- One Docker web service, `plan: free`, `region: singapore`, `autoDeploy: true`,
  `SEED_DEMO_DATA=true`.
- **No `disk:` block is declared.**

What follows:

- The database is written to `/data/bahicheck.db` on the container's own filesystem. The
  Dockerfile's `VOLUME` does not give persistent storage on Render.
- Render free web services have no persistent disk and sleep when idle. The `render.yaml`
  comment and the README say so.
- So after any restart, wake-up or redeploy, the database starts empty and is reseeded with
  sample data. **Every entry recorded on the hosted demo is lost.**

| | |
|---|---|
| **Verified** | The config has no disk; the code reseeds an empty database. |
| **Not verified here** | Render's runtime behaviour itself. This repository holds no Render credentials and nothing was deployed or tested on Render in this phase. |
| **Not verified here** | Whether the live URL runs this branch. It does not: nothing on this branch has been pushed. |

For real persistence on Render, a paid instance with a persistent disk mounted at `/data` (or an
external database) would be needed. That is not configured.

## 14. Is Vercel used?

**No.**

- `git grep -i vercel` finds nothing in the repository: no `vercel.json` and no Vercel
  references.
- The frontend is built inside the Docker image and served by FastAPI.
- The README's live demo is a Render URL.

## 15. Security limitations (verified from the code)

- **No authentication or authorisation.** Every endpoint is open to anyone who can reach the
  port. On a public URL, anyone can read every customer's balance and add or void entries.
- **`POST /api/demo/reset` wipes the whole ledger** with no confirmation server-side. On a
  public deployment that is a one-request data-loss risk.
- **Single tenant.** One shop, one database. There is no user or shop column and no isolation.
- **No rate limiting, no CSRF tokens.** Same-origin JSON only, and there is no CORS middleware.
- **No backups** and no export. On Docker, the volume is the only copy.
- **Transcripts are stored as plain text** in `transactions.transcript`.
- **Speech data.** In Chrome, Web Speech API audio goes to Google's service; this is not under
  BahiCheck's control.
- **What is in place:**
  - parameterised SQL everywhere
  - input validation (name length and characters, amount limits, date bounds)
  - CHECK constraints
  - a non-root container user
  - a path-traversal guard on static files

This is a **prototype for a trusted machine or network**, not a production system.

## 16. Environment variables and startup commands

| Variable | Default | Used in |
|---|---|---|
| `BAHICHECK_DB_PATH` | `backend/data/bahicheck.db` locally; `/data/bahicheck.db` in Docker | `db.py` |
| `BAHICHECK_STATIC_DIR` | `frontend/dist` locally; `/app/static` in Docker | `main.py` |
| `SEED_DEMO_DATA` | `true` | `main.py` `bootstrap` (first start only) |
| `PORT` | `8000` | Docker `CMD` (Render supplies its own) |
| `BAHICHECK_PORT` | `8000` | Host port in `docker-compose.yml` |

No secrets or API keys exist or are needed. `.env.example` contains only the defaults above.

**Commands:**

```bash
docker compose up --build                                   # one container on :8000
```

Local, Windows PowerShell (macOS/Linux: `python3 -m venv .venv` and `source .venv/bin/activate`):

```powershell
cd backend; py -3.12 -m venv .venv; .venv\Scripts\Activate.ps1; pip install -r requirements-dev.txt
uvicorn app.main:app --port 8000          # API, plus frontend/dist if it has been built
cd ..\frontend; npm install; npm run dev  # :5173, proxies /api to :8000
```

The Docker image uses Python 3.12 (`python:3.12-slim`) and Node 24 for the build. Local
development in this phase used Python 3.14 (`backend/.venv`); set `PYTHONUTF8=1` on Windows so
Kannada text prints correctly in test output.

## 17. Testing strategy

- **Backend (pytest).** Each test gets a fresh temporary SQLite file via `BAHICHECK_DB_PATH`.
  - Ledger invariants
  - Parser and phrase sweeps (English/Hinglish/Kannada script)
  - Queries
  - The conversation reply engine
  - The customer lifecycle (`test_customer_lifecycle.py`)
  - Dates (`test_dates.py`)
  - Cross-script customers (`test_cross_script_customers.py`)
  - Language parity: the same entry in every language gives the same money (`test_language_parity.py`)
  - Financial integrity checked against the SQLite rows (`test_financial_integrity.py`)
  - API and idempotency
  - Persistence across reconnects
- **Frontend (Vitest + Testing Library, jsdom).** Speech recognition and synthesis are
  **simulated** (`src/test/fakeRecognition.ts`), and `fetch` is mocked.
  - The voice → card → spoken yes → save flow
  - Cancel and undo
  - Repeated yes
  - Clarification answers
  - The customer card
  - The date row and date chips
  - The speech-hook states
- **Not covered by automated tests:**
  - real microphones and real speech-recognition accuracy
  - accents and noise
  - Kannada speech
  - browsers other than Chrome
  - Render hosting

  `docs/VOICE_TEST_CHECKLIST.md` is the manual microphone checklist.

Current counts and the QA results for this phase are in the README *Tests* section.

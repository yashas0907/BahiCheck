# BahiCheck — final demo readiness

Hackathon MVP for the Scaler × Wispr Flow finale. **Not a production system** (see §6–7).
Branch `phase1-financial-accuracy`. Everything below was checked on 5 Dec 2026 unless it says
"not verified".

## 1. Exact startup

**Option A — Docker (recommended for the demo laptop).** From the project folder:

```powershell
docker compose up --build
```

Open **http://localhost:8000** in **Google Chrome** and allow the microphone.

- `--build` matters. Without it, Compose reuses any older `bahicheck:latest` image. This laptop
  has one from 30 Nov that predates the customer, date and Kannada fixes.
- Data lives in the Docker volume `bahicheck_bahicheck-data` and survives restarts and
  `down` / `up`. **Never run `docker compose down -v`**: it deletes the ledger.
- If Docker Desktop shows "unexpected error … engine.sock / dockerInference … cannot be accessed
  by the system", a stale socket file is left from an unclean shutdown:
  1. Quit Docker Desktop.
  2. Rename the folder named in the error (for example
     `%LOCALAPPDATA%\docker-secrets-engine` or `%LOCALAPPDATA%\Docker\run`) to `…stale`.
  3. Start Docker Desktop again.

  **Do not** use "Reset to factory defaults": it deletes every image and volume.

**Option B — no Docker.** Two PowerShell windows, from the project folder:

```powershell
cd frontend; npm install; npm run build; cd ..
```

```powershell
backend\.venv\Scripts\python -m uvicorn app.main:app --app-dir backend --port 8000
```

Option B uses `backend\data\bahicheck.db` unless `BAHICHECK_DB_PATH` is set. First-time setup
of `backend\.venv` is in the README.

## 2. Verified demo environment

| Item | Verified |
|---|---|
| Docker image | Built from scratch (`--no-cache --pull`) with Docker Desktop 29.5.2. Runs Python 3.12.16 as the non-root user `bahi`. |
| Container checks | Healthcheck passes. UI and assets are served. 18/18 API checks pass. |
| Docker persistence | Data survived a container restart and a `down` / `up` on the named volume. Sample data was not reloaded. |
| Backend tests | 552 passed, on Python 3.14 (local) and 3.12 (the Docker version) |
| Frontend tests | 59 passed. `tsc` and `vite build` are clean. |
| Browser (Chrome engine, typed input) | Every screen and card checked at 375, 390, 768, 1024 and 1440 px: no horizontal overflow, no clipped text, no overlapping controls, no app console errors |
| Real microphone | **Not verified in this phase.** Run `docs/VOICE_TEST_CHECKLIST.md` (sections E and F are new) on the demo laptop. |

## 3. Sample data and reset

The first start loads clearly labelled **Sample** data:

| Customer | Owes |
|---|---|
| Ramesh | ₹550 |
| Suresh | ₹250 |
| Lakshmi | ₹700 |
| Anil | ₹150 |

Sample entries are dated relative to "now", so today's totals depend on the time of day.

**Right before the demo:** Dashboard → **Reload sample data**. It replaces *everything* with the
sample set, so the numbers below match. **Start with an empty khata** wipes everything.

Both buttons call `POST /api/demo/reset`, which anyone who can reach the app can use (§7).

## 4. Demo sequence (about 2½ minutes)

Each step can be spoken or typed. The expected lines were checked against a fresh sample
database.

| # | Say (or type) | Expected | Then |
|---|---|---|---|
| 1 | "Ramesh took 250 rupees worth of groceries on credit" | Card: Udhaar ₹250 · Ramesh · balance ₹550 → ₹800. Spoken: "Add 250 rupees to Ramesh's outstanding balance?" | "yes" → "Ramesh now owes ₹800" |
| 2 | "Suresh paid 500 rupees by UPI" | **Not saved.** "Suresh owes ₹250. Did Suresh pay ₹500 or ₹250?" plus one advance note | "250" → card ₹250, balance → ₹0 → "yes" |
| 3 | "Lakshmi took 100 rupees on credit yesterday" | Date row: *Yesterday · Fri, 4 Dec*, with the note "Dated yesterday (Fri 4 Dec), as you said." | "cancel": nothing saved |
| 4 | "Ramesh took 100 on credit last week" | *Date needed*; Confirm disabled; "Which day was this?" | "cancel" |
| 5 | "Add a new customer named Ravi" | Customer card: "Add Ravi as a new customer? No money will be recorded." | "yes" → Ravi in Khata with ₹0 and 0 entries |
| 6 | "Kiran paid 300 by UPI" | **Not saved.** "Kiran is not in your khata yet. Was this a sale to Kiran?" | "cancel" |
| 7 | "ರಮೇಶ್ಗೆ ಇನ್ನೂರ ಐವತ್ತು ರೂಪಾಯಿ ಉದ್ರಿ" (or "Ramesh ge 250 rupayi udri haaku") | Card ₹250 udhaar for **Ramesh** ("matched it to your customer Ramesh") | "cancel" |
| 8 | "How much does Ramesh owe me?" | "Ramesh owes you ₹800." | — |
| 9 | "Who still owes me money?" | "3 customers owe you ₹1,650 in total: Ramesh ₹800, Lakshmi ₹700, Anil ₹150." | — |
| 10 | History → cancel step 1's entry | A reversal is added; the original stays, marked *Cancelled*; Ramesh is back to ₹550 | — |

## 5. Verified and safe to show

- **Saving:** nothing is saved before a yes, a tap or a typed "yes". A repeated "yes" saves once.
- **Clarifying questions:** by voice or typing, for amount, customer, type, cash/UPI and date.
  The card keeps its context while it asks.
- **Payments:** checked against the real balance. An unknown payer, a customer who owes nothing,
  or more than is owed → BahiCheck asks.
- **Customers:** can be added with no money. Never duplicated, even across scripts (ರವಿ / Ravi
  needs an explicit "different person").
- **Dates:** today, yesterday, day before, "3 days ago", weekdays and "3 December", shown with
  the weekday. Unclear dates are asked about, never dated today.
- **Languages:** English, Hinglish, romanised Kannada, Kannada script and mixed sentences give
  the same result. This includes Kannada number words (ಇನ್ನೂರ ಐವತ್ತು, ಇಪ್ಪತ್ತೈದು,
  ಎರಡೂವರೆ ಸಾವಿರ).
- **Cancelling:** cancel, voice undo of the last entry saved on the Speak screen, and cancel
  from History (an audited reversal).
- **Questions** answered from the saved data: balance, who owes, UPI today, credit today.
- **Deployment:** one-command Docker start, no API keys, integer-paise ledger, the test suites.

## 6. Known limitations

- **One shop, no login.** Anyone who can reach the URL can read, add, cancel and **wipe** the
  ledger (`POST /api/demo/reset`). Demo only on `localhost` or a trusted network.
- **No backups, export or rate limiting.** Transcripts are stored as plain text.
- **The hosted Render demo** (free plan, no disk) loses all data on every restart or wake-up,
  and it does **not** run this branch: nothing has been pushed or deployed.
- **Speech:** Chrome's Web Speech API sends audio to Google. Accuracy for accents, noise and
  Kannada speech has not been measured. Replies are spoken in English.
- **Voice undo** reaches only the last entry saved on the Speak screen since it was opened.
  Older entries are cancelled from History.
- **Names:** a name said in Kannada script is saved in Kannada script. Two real people with the
  same-sounding name can only be told apart by the shopkeeper confirming "different person".
- **One entry per sentence.** "Ramesh and Suresh each took 100" is not split.

## 7. Claims to avoid

Do **not** claim any of these:

- production-ready, secure, multi-user or multi-shop
- data persistence on the hosted demo
- measured speech accuracy, or "works with any accent or noise"
- tested on browsers other than Chrome
- that BahiCheck does its own speech recognition (the browser does)
- that the microphone was tested in this phase (it was not; only the earlier phases were)
- AI or LLM understanding: the parser is deterministic rules, which is a strength worth saying

## 8. If microphone recognition fails

1. **Check what Chrome heard.** The words appear under *You said*. If they're wrong, say the
   sentence again, slower, with the amount as digits ("two fifty" → "two hundred and fifty").
2. **"Microphone access is blocked":** Chrome padlock → Microphone → Allow, then reload. Plain
   `http://` over a LAN IP blocks the mic; use `http://localhost`.
3. **Kannada recognition struggles:** switch the language to **English (India)**. It still
   understands romanised Kannada ("Ramesh ge 250 rupayi udri haaku").
4. **Nothing heard:** the card stays open. Tap the mic again, or just type.
5. **Still failing:** switch to the typed path below. Every step works identically.

## 9. Backup: typed-input demo

Open **http://localhost:8000/#/speak/type**, or tap **Type** in the bottom bar. The text box
uses the same pipeline as voice: the same cards, the same questions, the same saves.

1. Type each sentence from §4 and press Enter.
2. Answer the card by typing "yes", "250", "cancel" or "UPI", or tap the chips (₹500 / ₹250,
   Today / Yesterday, Cash / UPI) and **Confirm & save**.
3. Spoken replies still play if *Replies on* is set, so the audience hears the confirmation.

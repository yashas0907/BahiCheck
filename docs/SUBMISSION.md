# BahiCheck — demo & evaluation guide

Scaler × Wispr Flow — *India Runs on Voice*, Round 2 (Build).
Theme: livelihoods & small business · Karnataka.

## Run it

```bash
git clone -b sprint-financial-safety https://github.com/yashas0907/BahiCheck bahicheck
cd bahicheck
docker compose up --build
```

Open **http://localhost:8000** in Google Chrome and allow microphone access.
No `.env` file, API keys or paid services are needed. If the microphone is unavailable,
every step below also works by typing the same sentence into the text box on the **Speak** screen.

Before a demo, click **Reload sample data** on the dashboard so the numbers below match.
(This replaces everything stored in the app with the labelled sample set.)

## Core story (about 1 minute)

| Step | Say or do | Expected result (with fresh sample data) |
|---|---|---|
| 1 | Tap the mic: **"Ramesh took 250 rupees worth of groceries on credit."** | Transcript shown; confirmation card: Ramesh · Udhaar / Credit · ₹250 · Not yet paid · balance ₹550 → ₹800 |
| 2 | **Confirm & save** | "Saved. ₹250 udhaar added for Ramesh. Ramesh now owes ₹800." |
| 3 | **"Ramesh paid 100 rupees in cash."** | Card: "Record ₹100 cash repayment from Ramesh?" (with a note explaining it was treated as a repayment because Ramesh owes money) |
| 4 | **Confirm & save** | "Ramesh now owes ₹700." |
| 5 | **"How much does Ramesh owe me?"** | "Ramesh owes you ₹700." — computed from saved entries |

## Full 3-minute walkthrough

| Time | Show |
|---|---|
| 0:00–0:20 | The problem: udhaar lives in notebooks and memory. Dashboard: total outstanding, today's sales, cash vs UPI. Point out the *Sample* badges. |
| 0:20–1:00 | Core story steps 1–2 above. |
| 1:00–1:20 | **"Ramesh ge 250 rupees udhaar haaku"** — romanised Kannada/Hinglish bookkeeping words. Tap **Cancel**: nothing is saved. |
| 1:20–1:45 | **"Suresh paid 500 rupees by UPI"** — Suresh owes only ₹250, so BahiCheck asks *"Did Suresh pay ₹500 or ₹250?"* instead of saving. Say **"250"**, then **"yes"**. |
| 1:45–2:15 | **"Who still owes me money?"** and **"How much did I receive through UPI today?"** — answers from saved data, read aloud. |
| 2:15–2:40 | Khata → a customer's ledger with running balance. History → cancel an entry: a reversal is added and the original stays visible. |
| 2:40–3:00 | One-command Docker start, no API keys, integer-paise ledger, automated tests. |

## Verification status

| Area | How it was verified |
|---|---|
| Backend (ledger, parser, queries, API, persistence, customers, dates, WhatsApp reminders) | 781 automated tests (`cd backend && python -m pytest -q`), passing on Python 3.14 on 13 Dec. Last run on Python 3.12: 5 Dec, on an earlier version |
| Frontend (speech states, voice → confirm → save, spoken checks, customer card, dates, reminders, landing page, formatting) | 104 automated tests (`cd frontend && npm test`) using simulated speech recognition and synthesis |
| Real microphone input | Earlier phases: manually tested by the developer. The customer and date features have **not** yet been tried with a real microphone; see `docs/VOICE_TEST_CHECKLIST.md` sections E and F |
| Docker | Not repeated for the 13 Dec version. 5 Dec, earlier version: image built from scratch from the repository (`--no-cache --pull`, not from a fresh clone), started with `docker compose up`, healthy on Python 3.12; data persisted across a container restart and `down`/`up` |
| Kannada (`kn-IN`) recognition | **Beta** — Kannada keywords are covered by text-based tests only; recognition quality with real Kannada speakers has not been measured |
| Browsers other than Chrome | Not tested |

## External dependencies and risks

- **Speech recognition** is provided by the browser's Web Speech API. In Chrome, audio is processed by Google's speech service; BahiCheck's server only receives the resulting text. Availability and terms are outside the project's control. Where the API is missing, the app says so and the text box works the same way.
- **Speech output** uses the browser's speech synthesis; available voices vary by device.
- **No paid AI APIs or language models.** Transaction understanding is a deterministic, rule-based parser. Running cost is a small container and a SQLite file.
- **No authentication.** This is a single-shop prototype; run it on a trusted machine or network. Anyone who can reach it can also wipe it with the reset button/endpoint.

## Known limitations

- One entry per sentence; sentences such as "Ramesh and Suresh each took 100" are not split.
- An entry said with an unclear date ("last week") waits for the day; it is never quietly dated today.
- The hosted Render demo does not keep data across restarts.
- A spoken longer name ("Ramesh Kumar") when "Ramesh" is saved is asked about ("Which customer — Ramesh or Ramesh Kumar?"), never assumed.
- Replies are spoken in English.

# Real-microphone test checklist (voice conversation, customers, dates)

Automated tests use a simulated microphone. Only this checklist, done by a person in Chrome
with a real microphone, can show that voice conversation actually works. Takes about 20 minutes.

## Setup (separate test database, your normal data is not touched)

Run from the project folder on the `phase1-financial-accuracy` branch, in PowerShell:

```powershell
cd frontend; npm run build; cd ..
```

```powershell
$env:BAHICHECK_DB_PATH = "$env:TEMP\bahicheck-mictest.db"; backend\.venv\Scripts\python -m uvicorn app.main:app --app-dir backend --port 8000
```

1. Open **http://localhost:8000/#/speak** in **Google Chrome**. Allow the microphone. (If the Docker version of BahiCheck is already using port 8000, use `--port 8001` and open :8001.)
2. Volume up, **Replies on**, speed **1.25×**. A quiet room first; repeat a few lines with background noise later.
3. The test database starts with the sample data (Ramesh owes ₹550, Suresh ₹250).

For every line, write down **what Chrome showed under “You said”**. That is the most useful
result: it tells us which words (especially Kannada ones) Chrome actually produces.

## A. Follow-up answers (English (India) selected)

| # | Tap mic, say | Then, without tapping, say | Expected | Chrome heard | Pass? |
|---|---|---|---|---|---|
| 1 | "Suresh paid 200 rupees" | "UPI" | Asks cash or UPI, then listens by itself. After "UPI": *Heard “UPI” → paid by UPI*, asks "Record ₹200 UPI repayment from Suresh?" Nothing saved yet. | | |
| 2 | (continue) | "yes" | Saved once. "Suresh now owes ₹50." | | |
| 3 | "Ramesh took groceries on credit" | "three hundred" | Asks the amount; then "Add ₹300 to Ramesh's outstanding balance?" | | |
| 4 | (continue) | "cancel" | "Cancelled. Nothing was saved." Card disappears. | | |
| 5 | "Ramesh Kumar took 100 rupees on credit" | "Ramesh" | Asks which customer; then the card shows Ramesh, ₹100. Say "no" to cancel. | | |
| 6 | "Suresh paid 100 rupees" | "banana" | "Sorry, I didn't understand that answer…" The card stays and the mic does **not** reopen by itself. Tap mic, say "cash" → card updates. Then say "cancel". | | |
| 7 | "Suresh paid 100 rupees" | stay silent | After a few seconds: "I didn't hear anything…". The card stays. Tap Cancel. | | |
| 8 | "Suresh paid 100 rupees" | "Ramesh took 900 rupees on credit" | "That sounds like a different entry…" No new card, nothing saved. Say "cancel". | | |

## B. Confirm, repeat and undo

| # | Say | Expected | Chrome heard | Pass? |
|---|---|---|---|---|
| 9 | "Ramesh took 50 rupees on credit", then "haan" | Saved once | | |
| 10 | Tap mic, "yes" | "That entry is already saved." Nothing new in History | | |
| 11 | Tap mic, "undo last entry" | "Entry cancelled". History shows the entry marked cancelled | | |
| 12 | Tap mic, "undo" again | "Undo only cancels the last entry saved on this screen, and there is none…" | | |
| 13 | "Ramesh took 50 rupees on credit", tap **Confirm & save** while BahiCheck is listening, then say "yes" | Exactly one entry saved | | |

## C. Kannada words (try with English (India), then with ಕನ್ನಡ Kannada (beta) selected)

| # | First sentence | Answer | Expected | Chrome heard (English) | Chrome heard (Kannada) |
|---|---|---|---|---|---|
| 14 | "Ramesh ge 500 rupayi credit haaku" | "haudu" | Saved ₹500 udhaar for Ramesh | | |
| 15 | "Ramesh 200 rupayi kottiddane" | "nagadu" | Asks cash or UPI; then cash repayment ₹200 | | |
| 16 | (continue) | "beda" | Cancelled, nothing saved | | |
| 17 | "Ramesh eshtu baaki idane" | — | Ramesh's balance is spoken | | |

With **ಕನ್ನಡ Kannada (beta)** selected, Chrome writes words in Kannada script. Retest these:

| # | First sentence | Answer | Expected | Chrome heard | Pass? |
|---|---|---|---|---|---|
| 14a | "Rameshanige 500 rupayi haaku" | "haudu" | Card: ₹500 udhaar for **Ramesh** (with a "matched it to your customer Ramesh" note), not a new customer. Saved once. | | |
| 14b | "Suresh 300 rupayi" | "udhaar" | Asks udhaar / repayment / sale; after "udhaar": *Heard “ಉದಾರ್” → udhaar*, card ₹300 udhaar. Say "beda". | | |
| 14c | "Suresh 100 rupayi kotru" | "phone pe" | Asks cash or UPI; then UPI repayment ₹100. Say "cancel". | | |
| 14d | "ottu baaki eshtu" | — | Total outstanding is spoken (not "customer not found") | | |

If Chrome writes a Kannada word differently (for example "how do" instead of "haudu"),
note it: we can add that spelling, but only for spellings you actually saw.

## D. Failures

| # | Do | Expected | Pass? |
|---|---|---|---|
| 18 | Chrome padlock → Microphone → Block, reload | Clear "Microphone access is blocked" message; typing still works, including answers ("UPI", "yes") | |
| 19 | Turn Replies **off**, repeat test 1 | The mic still reopens for the answer, straight away | |
| 20 | Tap the mic while BahiCheck is still speaking | Speech stops and the mic listens; no double listening | |

## E. Customers (English (India), then repeat 21 and 23 with ಕನ್ನಡ Kannada (beta))

Use a name that is not in your test khata yet. If Chrome spells it differently, note how.

| # | Say | Then say | Expected | Chrome heard | Pass? |
|---|---|---|---|---|---|
| 21 | "Add a new customer named Mohan" | "yes" | Card: *New customer · No money recorded*, asks "Add Mohan as a new customer? No money will be recorded." After "yes": Mohan in Khata with ₹0 and 0 entries; no entry in History | | |
| 22 | "Add a new customer named Mohan" again | — | "Mohan is already in your khata, so I didn't add it again." Still one Mohan | | |
| 23 | "ಹೊಸ ಗ್ರಾಹಕ ಗೋಪಾಲ್ ಸೇರಿಸಿ" (hosa grahaka Gopal serisi) | "beda" | Customer card for ಗೋಪಾಲ್ (the name stays in Kannada script); after "beda": cancelled, nothing added | | |
| 24 | "Add 500 rupees udhaar for Kiran" (Kiran not in khata) | "yes" | Spoken: "Add new customer Kiran and record 500 rupees udhaar?" After "yes": exactly one Kiran, one ₹500 entry | | |
| 25 | "Prakash paid 300 by UPI" (Prakash not in khata) | "cancel" | "Prakash is not in your khata yet. Was this a sale to Prakash?" No repayment, no balance invented | | |
| 26 | "Mohan paid 100 cash" (Mohan owes ₹0) | "cancel" | "Mohan owes nothing right now. Was this a sale?" | | |
| 27 | "Suresh paid 1000 by UPI" (more than Suresh owes) | the smaller amount, e.g. "250" | "Suresh owes ₹X. Did Suresh pay ₹1,000 or ₹X?" After the answer: card for ₹X, balance → ₹0. Say "cancel" | | |

## F. Dates

| # | Say | Then say | Expected | Chrome heard | Pass? |
|---|---|---|---|---|---|
| 28 | "Ramesh took 100 rupees on credit yesterday" | "cancel" | Card date row: *Yesterday · (weekday, date)*; spoken "Dated yesterday. Add 100 rupees…" | | |
| 29 | "Ramesh took 100 rupees on credit on 2 December" | "cancel" | Date row shows Wed, 2 Dec (or the right weekday); amount stays ₹100, not ₹2 | | |
| 30 | "Ramesh took 100 rupees on credit last week" | "monday" | Asks "Which day was this?"; Confirm is disabled. After "monday": date row shows the most recent Monday. Say "cancel" | | |
| 31 | "Ramesh ninne 100 rupayi udhaar tagondru" | "cancel" | Dated yesterday | | |
| 32 | "Ramesh took 100 on credit tomorrow" | "cancel" | Asks which day; never saved as today | | |

When done, stop the server with Ctrl + C. Delete `%TEMP%\bahicheck-mictest.db` if you like.

# BahiCheck — submission notes (internal, for Yashas)

## 3-minute demo script (record in Chrome at http://localhost:8000, mic allowed)

| Time | Show |
|---|---|
| 0:00–0:20 | Problem: kirana udhaar lives in notebooks and memory. Open dashboard: ₹ outstanding, today's sales, cash vs UPI. Point out the *Sample* badges. |
| 0:20–0:55 | Tap the mic. Say **"Ramesh took 250 rupees worth of groceries on credit."** Live transcript → confirmation card (Customer, Udhaar, ₹250, Not yet paid, balance ₹550 → ₹800). Tap **Confirm & save** → "Ramesh now owes ₹800" is spoken. |
| 0:55–1:20 | Say **"Ramesh ge 250 rupees udhaar haaku"** to show Kannada/Hinglish words. Cancel it (nothing saved). |
| 1:20–1:45 | Say **"Suresh paid 500 rupees"** → BahiCheck asks *cash or UPI?* and warns it exceeds what Suresh owes. Tap UPI → confirm. |
| 1:45–2:15 | Ask **"Who still owes me money?"**, **"How much did I receive through UPI today?"** — answers from saved data, spoken aloud. |
| 2:15–2:40 | Khata → Ramesh's ledger with running balance. History → cancel an entry: reversal appears, original kept (audit trail). |
| 2:40–3:00 | `docker compose up`, no API keys, integer-paise ledger, 120 automated tests. Roadmap. |

Tip: before recording, click **Reload sample data** on the dashboard so numbers match the script.

## Pitch deck outline (≤10 MB PDF) — fill numbers only from sources you can cite

1. **Problem** — udhaar tracked in notebooks/memory; time cost; disputes; missed repayments.
2. **Solution** — speak → confirm → saved; ask questions by voice; screenshots of the confirmation card.
3. **Target users & market** — independent kirana stores / small retailers, Karnataka first. *Use a cited estimate for the number of kirana stores in India (various industry reports give ~1.2–1.3 crore; verify and cite the source you use).* Do not present unverified numbers as fact.
4. **How it works** — architecture diagram from README; deterministic parser; append-only ledger; integer paise.
5. **External dependencies & risks**
   - Browser Web Speech API (Chrome/Edge). Free to the user, but in Chrome audio goes to Google's speech service; availability/terms outside our control; not available in Firefox / most iOS browsers → text fallback.
   - Kannada recognition quality untested with real speakers (beta).
   - No paid AI APIs, no LLM; runtime cost ≈ hosting a small container + SQLite.
   - Speech synthesis voices vary by device.
6. **Trust & safety** — nothing saved without confirmation, asks instead of guessing, audited reversals, no audio stored.
7. **Go-to-market** — pilot with 10–20 shops in one Bengaluru/Karnataka neighbourhood; onboarding via distributors / FMCG field reps; free core khata, paid add-ons (WhatsApp/SMS repayment reminders, multi-device sync, OCR of old notebook pages).
8. **Roadmap** — offline/on-device ASR, more Indian languages after testing with native speakers, reminders, notebook OCR reconciliation, multi-user shops.
9. **Team & ask.**

## Before you submit

- [ ] Record mic test yourself in Chrome (voice was **not** tested with a real microphone by Claude — the built-in browser had mic blocked).
- [ ] Try 3–4 Kannada phrases with `kn-IN`; adjust claims in README/deck to what you observe.
- [ ] Create the public GitHub repo and push (`git remote add origin …; git push -u origin main`).
- [ ] Fresh-clone test: `git clone … && cd … && docker compose up` → http://localhost:8000.
- [ ] Upload video (≤3 min, public/unlisted) and deck PDF; submit the form once.

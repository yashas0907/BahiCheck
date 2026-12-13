import { useEffect, useImperativeHandle, useRef, useState, type FormEvent, type Ref } from "react";
import { AlertTriangle, Check, CheckCheck, Clock3, ExternalLink, Info, Loader2, MessageCircle, RotateCcw, Send, X } from "lucide-react";
import { api, ApiError, newRequestId, type Reminder, type ReminderCardData, type ReminderResult } from "../lib/api";
import { formatINR } from "../lib/format";
import type { ConfirmHandle } from "./ConfirmCard";

export const UNKNOWN_SEND = "I couldn't confirm whether this reminder went out. Try again to check: it can't be sent twice.";

/** What is known about a reminder, and nothing more. "Submitted" is not "sent", and "sent" is not "delivered". */
export const REMINDER_STATE: Record<Reminder["state"], string> = {
  manual: "Prepared for you to send",
  pending: "Not known",
  submitted: "Given to WhatsApp",
  sent: "Sent by WhatsApp",
  delivered: "Delivered",
  read: "Read",
  failed: "Not delivered",
};

const DETAIL: Record<Reminder["state"], string> = {
  manual: "Press Send in WhatsApp yourself. BahiCheck can't see whether you sent it.",
  pending: "WhatsApp hasn't confirmed this reminder.",
  submitted: "WhatsApp accepted the request. It is not delivered yet.",
  sent: "It left WhatsApp. It is not confirmed as delivered yet.",
  delivered: "It reached the customer's phone.",
  read: "The customer opened it.",
  failed: "WhatsApp did not deliver this reminder.",
};

export const reminderSentence = (r: Reminder) =>
  r.state === "manual"
    ? `The reminder for ${r.customer_name} is ready. Tap Open WhatsApp, then press Send there.`
    : r.error ?? `Reminder for ${r.customer_name}: ${DETAIL[r.state]}`;

interface Props {
  result: ReminderResult;
  /** The card changed: a number was saved, or the balance moved while it was open. */
  onUpdate: (r: ReminderCardData) => void;
  onSent: (r: Reminder, link: string | null) => void;
  onCancel: () => void;
  onProblem?: (text: string, ask: boolean) => void;
  onAnswer?: (text: string) => void;
  handleRef?: Ref<ConfirmHandle>;
}

/** Shows the recipient and the exact message. Nothing leaves until the shopkeeper says or taps yes. */
export default function ReminderCard({ result, onUpdate, onSent, onCancel, onProblem, onAnswer, handleRef }: Props) {
  const [phone, setPhone] = useState(result.phone ?? "");
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [unknown, setUnknown] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const busyRef = useRef(false);
  const unknownRef = useRef(false);
  const requestId = useRef(newRequestId()); // one card, one reminder: every retry reuses it
  const { customer, status } = result;
  const manual = result.channel === "manual";

  async function saveContact(e: FormEvent) {
    e.preventDefault();
    if (!customer || busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setError(null);
    try {
      onUpdate(await api.saveContact(customer.id, phone, consent));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save the number.");
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  async function send() {
    if (status !== "ready" || !customer || busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setError(null);
    try {
      const r = await api.sendReminder({
        customer_id: customer.id,
        channel: result.channel!,
        phone: result.phone!,
        message: result.message!,
        expected_balance_paise: result.balance_paise!,
        client_request_id: requestId.current,
        confirm_repeat: !!result.recent, // only when this card said so
      });
      onSent(r.reminder, r.link);
    } catch (err) {
      busyRef.current = false;
      setBusy(false);
      const refused = err instanceof ApiError && err.status >= 400 && err.status < 500;
      if (refused && ["reminder_changed", "no_consent", "recently_reminded"].includes(err.code)) {
        try {
          const fresh = await api.reminderCard(customer.id);
          onUpdate(fresh);
          onProblem?.(`${err.message} ${fresh.kind === "reminder" ? fresh.question : fresh.text}`, fresh.kind === "reminder" && fresh.status === "ready");
          return;
        } catch {
          /* the refusal below still says that nothing was sent */
        }
      }
      unknownRef.current = !refused;
      setUnknown(!refused);
      const text = refused ? err.message : UNKNOWN_SEND;
      setError(text);
      onProblem?.(text, false);
    }
  }

  useImperativeHandle(handleRef, () => ({
    pending: () => ({
      kind: "reminder",
      type: null,
      method: null,
      amount_paise: null,
      customer_name: customer?.name ?? null,
      description: null,
      occurred_at: null,
      missing: status === "needs_customer" ? ["customer"] : [],
      name_candidates: result.name_candidates,
      amount_candidates: [],
      question: result.question,
      transcript: result.transcript,
    }),
    trySave: () => {
      if (busyRef.current) return "busy";
      if (status !== "ready") return "incomplete";
      void send();
      return "started";
    },
    question: () => result.question,
    state: () => (busyRef.current ? "saving" : unknownRef.current ? "unknown" : "open"),
  }));

  return (
    <section className="card confirm confirm-open" aria-labelledby="reminder-title">
      <div className="confirm-body">
        <h2 id="reminder-title" className="sr-only">
          WhatsApp reminder
        </h2>
        <div className="confirm-summary">
          <div className="confirm-tags">
            <span className="badge badge-repayment badge-lg">WhatsApp reminder</span>
            <span className="confirm-status">Not sent</span>
          </div>
          {customer && (
            <>
              <div className="confirm-amount num">{formatINR(result.balance_paise!)}</div>
              <div className="confirm-who">
                <span className="confirm-who-label">To</span>
                <b>{customer.name}</b>
                {result.phone && <span className="num reminder-phone">{result.phone}</span>}
              </div>
            </>
          )}
        </div>

        {result.message && (
          <figure className="reminder-message">
            <figcaption>{customer!.name} will get</figcaption>
            <blockquote>{result.message}</blockquote>
          </figure>
        )}
        {result.name_candidates.length > 0 && (
          <div className="chips">
            {result.name_candidates.map((n) => (
              <button key={n} className="chip" onClick={() => onAnswer?.(n)}>
                {n}
              </button>
            ))}
          </div>
        )}
        {result.notes.map((n) => (
          <div className="alert alert-warn" key={n}>
            <AlertTriangle size={17} /> <span>{n}</span>
          </div>
        ))}
        {manual && status === "ready" && (
          <div className="alert alert-muted">
            <Info size={17} /> <span>Automatic sending isn't set up. BahiCheck opens WhatsApp with this message, and you press Send there.</span>
          </div>
        )}

        <p className="ask" aria-live="polite">
          {result.question}
        </p>
        {error && (
          <div className="alert alert-error" role="alert">
            <AlertTriangle size={17} /> <span>{error}</span>
          </div>
        )}

        {status === "needs_contact" && customer && (
          <form className="reminder-form" onSubmit={saveContact}>
            <label htmlFor="wa-phone">{customer.name}'s mobile number</label>
            <input id="wa-phone" className="input num" type="tel" inputMode="tel" autoComplete="off" maxLength={20} placeholder="98765 43210" value={phone} onChange={(e) => setPhone(e.target.value)} disabled={busy} />
            <label className="reminder-consent">
              <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} disabled={busy} />
              <span>{customer.name} agreed to get balance reminders on WhatsApp at this number.</span>
            </label>
            <button className="btn btn-primary btn-block" type="submit" disabled={busy || !phone.trim() || !consent}>
              {busy ? <Loader2 size={18} className="spin" /> : <Check size={18} />} Save number
            </button>
          </form>
        )}

        <div className="actions">
          {status === "ready" && (
            <button className="btn btn-primary btn-block" onClick={send} disabled={busy}>
              {busy ? <Loader2 size={18} className="spin" /> : <Send size={18} />}
              {busy ? (manual ? "Preparing…" : "Sending…") : unknown ? "Check again" : manual ? "Yes, prepare it" : "Yes, send it"}
            </button>
          )}
          <div className="actions-row actions-quiet">
            <button className="btn btn-quiet" onClick={onCancel} disabled={busy}>
              <X size={16} /> Cancel
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}

const FINAL = ["manual", "read", "failed"];

/** After the yes: what WhatsApp has confirmed so far. Follows delivery updates for two minutes. */
export function ReminderOutcome({ reminder, link, onDone, onRetry }: { reminder: Reminder; link: string | null; onDone: () => void; onRetry: () => void }) {
  const [r, setR] = useState(reminder);

  useEffect(() => {
    setR(reminder);
    if (FINAL.includes(reminder.state)) return;
    let tries = 0;
    const timer = setInterval(() => {
      if (++tries > 40) return clearInterval(timer);
      api.reminder(reminder.id).then(
        (next) => {
          setR(next);
          if (FINAL.includes(next.state)) clearInterval(timer);
        },
        () => {}, // keep showing the last thing we know
      );
    }, 3000);
    return () => clearInterval(timer);
  }, [reminder]);

  const arrived = r.state === "delivered" || r.state === "read";
  const Icon = arrived ? CheckCheck : r.state === "failed" || r.state === "pending" ? AlertTriangle : r.state === "manual" ? MessageCircle : Clock3;
  return (
    <section className={`card success ${arrived ? "" : "is-undone"}`} aria-live="polite" data-testid="reminder-outcome">
      <div className="success-icon">
        <Icon size={30} />
      </div>
      <h2 className="success-title">{r.state === "manual" ? "Ready to send" : REMINDER_STATE[r.state]}</h2>
      <p className="success-sub">{r.error ?? DETAIL[r.state]}</p>
      <p className="success-meta num">
        {r.customer_name} · {r.phone} · {formatINR(r.balance_paise)}. The khata balance has not changed.
      </p>
      <div className="actions-row" style={{ maxWidth: 420, margin: "0 auto" }}>
        {link ? (
          <a className="btn btn-primary" href={link} target="_blank" rel="noopener noreferrer">
            <ExternalLink size={17} /> Open WhatsApp
          </a>
        ) : r.state === "failed" ? (
          <button className="btn btn-primary" onClick={onRetry}>
            <RotateCcw size={17} /> Try again
          </button>
        ) : null}
        <button className="btn btn-ghost" onClick={onDone}>
          Done
        </button>
      </div>
    </section>
  );
}

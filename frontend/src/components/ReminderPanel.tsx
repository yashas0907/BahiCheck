import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Info, MessageCircle, Trash2 } from "lucide-react";
import { api, ApiError, type Contact, type CustomerSummary, type Reminder, type ReminderCardData } from "../lib/api";
import { formatINR, formatWhen } from "../lib/format";
import ContactNumber from "./ContactNumber";
import ReminderCard, { REMINDER_STATE, ReminderOutcome } from "./ReminderCard";

/** Reminders for one customer, on their khata page. Separate from the ledger entries above it. */
export default function ReminderPanel({ customer }: { customer: CustomerSummary }) {
  const [card, setCard] = useState<ReminderCardData | null>(null);
  const [turn, setTurn] = useState(0);
  const [done, setDone] = useState<{ reminder: Reminder; link: string | null } | null>(null);
  const [rows, setRows] = useState<Reminder[]>([]);
  const [contact, setContact] = useState<Contact | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api.reminders(customer.id).then(
      (r) => setRows(r.reminders),
      (e: ApiError) => setError(e.message),
    );
    api.contact(customer.id).then(setContact, (e: ApiError) => setError(e.message));
  }, [customer.id]);
  useEffect(load, [load]);

  const show = (c: ReminderCardData) => (setCard(c), setTurn((t) => t + 1));

  async function open() {
    setDone(null);
    setError(null);
    try {
      show(await api.reminderCard(customer.id));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not open the reminder.");
    }
  }

  async function forget() {
    setError(null);
    try {
      await api.removeContact(customer.id);
      load();
      await open();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not remove the number.");
    }
  }

  return (
    <section className="reminder-panel" aria-label="WhatsApp reminders">
      {error && (
        <div className="alert alert-error" role="alert">
          <AlertTriangle size={18} /> <span>{error}</span>
        </div>
      )}
      {contact && <ContactNumber customer={customer} contact={contact} onSaved={setContact} onEdit={() => (setCard(null), setDone(null))} />}
      {done ? (
        <ReminderOutcome reminder={done.reminder} link={done.link} onDone={() => (setDone(null), load())} onRetry={open} />
      ) : card?.kind === "reminder" ? (
        <>
          <ReminderCard key={turn} result={card} onUpdate={(c) => (show(c), load())} onCancel={() => setCard(null)} onSent={(reminder, link) => (setCard(null), setDone({ reminder, link }), load())} />
          {card.phone && (
            <button className="btn btn-quiet btn-sm" onClick={forget}>
              <Trash2 size={15} /> Remove this number and {customer.name}'s agreement
            </button>
          )}
        </>
      ) : card ? (
        <div className="alert alert-muted" role="status">
          <Info size={17} /> <span>{card.text}</span>
        </div>
      ) : (
        customer.balance_paise > 0 && (
          <button className="btn btn-ghost btn-block" onClick={open}>
            <MessageCircle size={18} /> Remind {customer.name} on WhatsApp
          </button>
        )
      )}
      {rows.length > 0 && (
        <div className="card">
          <div className="day-head">WhatsApp reminders · not part of the ledger</div>
          <ul className="list">
            {rows.map((r) => (
              <li key={r.id} className="row">
                <div className="row-main">
                  <div className="row-title">{REMINDER_STATE[r.state]}</div>
                  <div className="row-sub">
                    {formatWhen(r.created_at)} · {r.phone}
                  </div>
                </div>
                <div className="row-amt num">
                  {formatINR(r.balance_paise)}
                  <small>owed then</small>
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

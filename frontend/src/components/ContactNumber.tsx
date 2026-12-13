import { useState, type FormEvent } from "react";
import { AlertTriangle, Check, Loader2, Pencil, Plus } from "lucide-react";
import { api, ApiError, type Contact } from "../lib/api";

const digits = (s: string | null) => (s ?? "").replace(/\D/g, "").slice(-10);

interface Props {
  customer: { id: number; name: string };
  contact: Contact;
  onSaved: (c: Contact) => void;
  /** Opening the form closes any reminder card that still shows the old number. */
  onEdit: () => void;
}

/** The registered WhatsApp number, and the form to add or change it. Agreement belongs to one number. */
export default function ContactNumber({ customer, contact, onSaved, onEdit }: Props) {
  const [editing, setEditing] = useState(false);
  const [phone, setPhone] = useState("");
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  function edit() {
    setPhone(contact.phone ?? "");
    setConsent(contact.consent);
    setError(null);
    setSaved(false);
    setEditing(true);
    onEdit();
  }

  /** A yes for the old number never carries over, and a tick never covers digits typed after it. */
  function type(value: string) {
    setError(null);
    setPhone(value);
    if (digits(value) !== digits(phone)) setConsent(contact.consent && digits(value) === digits(contact.phone));
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await api.saveContact(customer.id, phone, consent);
      onSaved(await api.contact(customer.id)); // show what the server holds, not what was typed
      setEditing(false);
      setSaved(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save the number.");
    } finally {
      setBusy(false);
    }
  }

  if (!editing)
    return (
      <div className="card contact-row">
        <div className="row-main">
          <div className="contact-label">WhatsApp number</div>
          <div className="contact-phone num">{contact.phone ?? "None saved"}</div>
          <div className="row-sub" role="status">
            {saved && "Saved. "}
            {!contact.phone ? `Add one to send ${customer.name} reminders.` : contact.consent ? `${customer.name} agreed to reminders on this number.` : `Reminders are off until ${customer.name} agrees.`}
          </div>
        </div>
        <button className="btn btn-ghost btn-sm" onClick={edit}>
          {contact.phone ? <Pencil size={15} /> : <Plus size={16} />} {contact.phone ? "Change number" : "Add number"}
        </button>
      </div>
    );

  const unchanged = digits(phone) === digits(contact.phone) && consent === contact.consent;
  return (
    <form className="card reminder-form contact-form" onSubmit={save} aria-label={`${customer.name}'s WhatsApp number`}>
      <label htmlFor="contact-phone">{contact.phone ? `New WhatsApp number for ${customer.name}` : `${customer.name}'s WhatsApp number`}</label>
      <input id="contact-phone" className="input num" type="tel" inputMode="tel" autoComplete="off" autoFocus maxLength={20} placeholder="+91 98765 43210" value={phone} onChange={(e) => type(e.target.value)} disabled={busy} aria-invalid={!!error} aria-describedby="contact-hint" />
      <span id="contact-hint" className="row-sub">Indian mobile number, with or without +91.</span>
      <label className="reminder-consent">
        <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} disabled={busy} />
        <span>{customer.name} agreed to get balance reminders on WhatsApp at this number.</span>
      </label>
      {!consent && <span className="row-sub">You can save without this, but reminders stay off until {customer.name} agrees.</span>}
      {error && (
        <div className="alert alert-error" role="alert">
          <AlertTriangle size={17} /> <span>{error}</span>
        </div>
      )}
      <div className="actions-row">
        <button className="btn btn-primary" type="submit" disabled={busy || !phone.trim() || unchanged}>
          {busy ? <Loader2 size={18} className="spin" /> : <Check size={18} />} Save number
        </button>
        <button className="btn btn-ghost" type="button" onClick={() => setEditing(false)} disabled={busy}>
          Cancel
        </button>
      </div>
    </form>
  );
}

import { useImperativeHandle, useRef, useState, type Ref } from "react";
import { AlertTriangle, Check, Info, Loader2, UserPlus, X } from "lucide-react";
import { api, ApiError, type CustomerResult } from "../lib/api";
import type { ConfirmHandle } from "./ConfirmCard";

export interface AddedCustomer {
  id: number;
  name: string;
  /** false when the name was already in the khata (nothing was added) */
  created: boolean;
}

interface Props {
  result: CustomerResult;
  onAdded: (c: AddedCustomer) => void;
  onCancel: () => void;
  handleRef?: Ref<ConfirmHandle>;
}

/** Confirm adding a customer on their own. Never records money: a customer with no entries owes nothing. */
export default function CustomerCard({ result, onAdded, onCancel, handleRef }: Props) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const savingRef = useRef(false);
  const unknownRef = useRef(false); // the last try was never answered, so it may have been added
  const name = result.customer_name;

  async function add() {
    if (savingRef.current) return;
    savingRef.current = true;
    setSaving(true);
    setError(null);
    try {
      // Only when this card showed the "You already have …" warning before the yes
      const res = await api.createCustomer(name, result.similar_customers.length > 0);
      onAdded({ id: res.customer.id, name: res.customer.name, created: true });
    } catch (e) {
      // Already added (a repeated "yes", or added elsewhere): never a second customer.
      const existing = e instanceof ApiError && e.code === "customer_exists" ? (e.data.customer as { id: number; name: string } | undefined) : undefined;
      if (existing) return onAdded({ id: existing.id, name: existing.name, created: false });
      const refused = e instanceof ApiError && e.status >= 400 && e.status < 500;
      unknownRef.current = !refused;
      setError(refused ? e.message : `I couldn't confirm whether ${name} was added. Try again: the same name can't be added twice.`);
      savingRef.current = false;
      setSaving(false);
    }
  }

  useImperativeHandle(handleRef, () => ({
    pending: () => ({
      kind: "customer",
      type: null,
      method: null,
      amount_paise: null,
      customer_name: name,
      description: null,
      occurred_at: null,
      missing: [],
      name_candidates: [],
      amount_candidates: [],
      question: result.question,
      transcript: result.transcript,
    }),
    trySave: () => {
      if (savingRef.current) return "busy";
      void add();
      return "started";
    },
    question: () => result.question,
    state: () => (savingRef.current ? "saving" : unknownRef.current ? "unknown" : "open"),
  }));

  return (
    <section className="card confirm confirm-open" aria-labelledby="customer-title">
      <div className="confirm-body">
        <h2 id="customer-title" className="sr-only">
          Add a customer
        </h2>
        <div className="confirm-summary">
          <div className="confirm-tags">
            <span className="badge badge-new badge-lg">New customer</span>
            <span className="confirm-status">No money recorded</span>
          </div>
          <div className="confirm-who">
            <span className="confirm-who-label">Name</span>
            <b>{name}</b>
          </div>
        </div>
        <div className="alert alert-info">
          <UserPlus size={17} /> <span>{name} will be added to your khata with a balance of ₹0. Record udhaar or payments separately.</span>
        </div>
        {result.notes.map((n) => (
          <div className={`alert ${result.similar_customers.length ? "alert-warn" : "alert-muted"}`} key={n}>
            {result.similar_customers.length ? <AlertTriangle size={17} /> : <Info size={17} />} <span>{n}</span>
          </div>
        ))}
        <p className="ask" aria-live="polite">
          {result.question}
        </p>
        {error && (
          <div className="alert alert-error" role="alert">
            <AlertTriangle size={17} /> <span>{error}</span>
          </div>
        )}
        <div className="actions">
          <button className="btn btn-primary btn-block" onClick={add} disabled={saving}>
            {saving ? <Loader2 size={18} className="spin" /> : <Check size={18} />}
            {saving ? "Adding…" : `Add ${name}`}
          </button>
          <div className="actions-row actions-quiet">
            <button className="btn btn-quiet" onClick={onCancel} disabled={saving}>
              <X size={16} /> Cancel
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}

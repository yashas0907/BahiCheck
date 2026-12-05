import { useEffect, useImperativeHandle, useMemo, useRef, useState, type Ref } from "react";
import { AlertTriangle, CalendarDays, Check, Info, Loader2, Pencil, UserPlus, X } from "lucide-react";
import { api, ApiError, newRequestId, type Draft, type Method, type Pending, type Transaction, type TransactionResult, type TxnType } from "../lib/api";
import { dayKey, entryDateLabel, formatINR, METHOD_LABEL, occurredAtForDay, paiseToRupeeInput, rupeesToPaise, TYPE_LABEL } from "../lib/format";

interface Fields {
  type: TxnType | null;
  method: Method | null;
  amount: string;
  customer: string;
  description: string;
}

export interface SavedInfo {
  transaction: Transaction;
  balance: number | null;
  duplicate: boolean;
}

/** Lets a spoken answer act on the open card (see Assistant). */
export interface ConfirmHandle {
  /** The card as it is now, to send with a spoken or typed answer. */
  pending: () => Pending;
  /** Save through the normal path. "busy" while a save is in flight, so a repeated "yes" is ignored. */
  trySave: () => "started" | "busy" | "incomplete";
  question: () => string;
}

interface Props {
  result: TransactionResult | null; // null = manual entry
  source: "voice" | "text" | "manual";
  onSaved: (s: SavedInfo) => void;
  onCancel: () => void;
  handleRef?: Ref<ConfirmHandle>;
}

const spoken = (m: Method | null) => (m === "cash" ? " cash" : m === "upi" ? " UPI" : "");

export function confirmQuestion(f: { type: TxnType | null; method: Method | null; amount_paise: number | null; customer: string; isNew?: boolean }): string {
  const amt = f.amount_paise ? formatINR(f.amount_paise) : "this amount";
  const who = f.customer.trim();
  if (f.isNew && who) {
    // The customer is created only together with this entry, after a yes.
    if (f.type === "credit") return `Add new customer ${who} and record ${amt} udhaar?`;
    if (f.type === "repayment") return `Add new customer ${who} and record ${amt}${spoken(f.method)} paid in advance?`;
    if (f.type === "sale") return `Add new customer ${who} and record a ${amt}${spoken(f.method)} sale?`;
  }
  if (f.type === "credit") return `Add ${amt} to ${who || "this customer"}'s outstanding balance?`;
  if (f.type === "repayment") return `Record ${amt}${spoken(f.method)} repayment from ${who || "this customer"}?`;
  if (f.type === "sale") return `Record a ${amt}${spoken(f.method)} sale${who ? ` to ${who}` : ""}?`;
  return "What kind of entry is this?";
}

function initialFields(r: TransactionResult | null): Fields {
  const d = r?.draft;
  return {
    type: d?.type ?? null,
    method: d?.type === "credit" ? "credit" : (d?.method ?? null),
    amount: paiseToRupeeInput(d?.amount_paise),
    customer: d?.customer_name ?? "",
    description: d?.description ?? "",
  };
}

export default function ConfirmCard({ result, source, onSaved, onCancel, handleRef }: Props) {
  const [f, setF] = useState<Fields>(() => initialFields(result));
  const [editing, setEditing] = useState(result === null);
  const [preview, setPreview] = useState<Draft | null>(result?.status === "ready" ? result.draft : null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const requestId = useRef(newRequestId());
  const firstRun = useRef(true);
  // The entry's date: null = today. "date" missing = BahiCheck heard a day it couldn't pin down.
  const [occurredAt, setOccurredAt] = useState<string | null>(result?.draft.occurred_at ?? null);
  const [dateNeeded, setDateNeeded] = useState(!!result?.missing.includes("date"));
  const pickDate = (iso: string | null) => (setOccurredAt(iso), setDateNeeded(false));
  const todayKey = dayKey(new Date());
  const yesterdayKey = dayKey(new Date(Date.now() - 86_400_000));
  const minKey = dayKey(new Date(Date.now() - 365 * 86_400_000));

  const amountPaise = rupeesToPaise(f.amount);
  const needsCustomer = f.type === "credit" || f.type === "repayment";
  const needsMethod = f.type === "repayment" || f.type === "sale";
  const missing = useMemo(() => {
    const m: string[] = [];
    if (!f.type) m.push("type");
    if (!amountPaise) m.push("amount");
    if (needsCustomer && !f.customer.trim()) m.push("customer");
    if (needsMethod && f.method !== "cash" && f.method !== "upi") m.push("method");
    if (dateNeeded) m.push("date");
    return m;
  }, [f, amountPaise, needsCustomer, needsMethod, dateNeeded]);
  const complete = missing.length === 0;

  // Re-validate with the server whenever a complete draft changes.
  useEffect(() => {
    if (firstRun.current && preview) {
      firstRun.current = false;
      return;
    }
    firstRun.current = false;
    requestId.current = newRequestId(); // a changed entry is a different request
    setSaveError(null);
    if (!complete || !f.type || !amountPaise) {
      setPreview(null);
      return;
    }
    let live = true;
    const t = setTimeout(() => {
      api
        .preview({
          type: f.type!,
          amount_paise: amountPaise,
          method: f.type === "credit" ? "credit" : f.method,
          customer_name: f.customer.trim() || null,
          description: f.description.trim() || null,
          occurred_at: occurredAt,
        })
        .then((p) => live && (setPreview(p), setPreviewError(null)))
        .catch((e: ApiError) => live && (setPreview(null), setPreviewError(e.message)));
    }, 250);
    return () => {
      live = false;
      clearTimeout(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [f.type, f.method, amountPaise, f.customer, f.description, complete, occurredAt]);

  const set = (patch: Partial<Fields>) => setF((prev) => {
    const next = { ...prev, ...patch };
    if (patch.type === "credit") next.method = "credit";
    else if (patch.type && prev.method === "credit") next.method = null;
    return next;
  });

  async function save() {
    if (!complete || !preview || saving || !f.type || !amountPaise) return;
    setSaving(true);
    setSaveError(null);
    try {
      const res = await api.save({
        type: f.type,
        amount_paise: amountPaise,
        method: f.type === "credit" ? "credit" : f.method,
        customer_name: f.customer.trim() || null,
        description: f.description.trim() || null,
        source,
        transcript: result?.transcript ?? null,
        occurred_at: occurredAt,
        client_request_id: requestId.current,
        allow_new_customer: preview.is_new_customer,
        // Only when the "Did you mean …?" warning was on the card the shopkeeper confirmed
        confirm_different_customer: preview.is_new_customer && preview.similar_customers.length > 0,
      });
      onSaved({ transaction: res.transaction, balance: res.customer_balance_paise, duplicate: res.duplicate });
    } catch (e) {
      setSaveError(e instanceof ApiError ? e.message : "Could not save. Nothing was recorded — please try again.");
      setSaving(false);
    }
  }

  const status = f.type === "credit" ? "Not yet paid" : f.type ? `Paid · ${f.method && f.method !== "credit" ? METHOD_LABEL[f.method] : "?"}` : "—";
  const repeat = complete && preview?.possible_duplicate ? preview.possible_duplicate : null;
  const question = repeat
    ? "This looks like a repeat. Save it again as a separate entry?"
    : complete
    ? confirmQuestion({ type: f.type, method: f.method, amount_paise: amountPaise, customer: f.customer, isNew: !!preview?.is_new_customer })
    : result?.question && result.status === "needs_clarification" && missing.length
      ? result.question
      : missing.includes("type")
        ? "Is this udhaar (credit), a repayment, or a sale?"
        : missing.includes("amount")
          ? "How many rupees?"
          : missing.includes("customer")
            ? "Which customer is this for?"
            : missing.includes("method")
              ? "Was it paid by cash or UPI?"
              : "Which day was this? Say today, yesterday, or a date like 3 December.";

  const savingRef = useRef(false);
  savingRef.current = saving;
  useImperativeHandle(handleRef, () => ({
    pending: () => ({
      type: f.type,
      method: f.type === "credit" ? "credit" : f.method,
      amount_paise: amountPaise,
      customer_name: f.customer.trim() || null,
      description: f.description.trim() || null,
      occurred_at: occurredAt,
      missing,
      name_candidates: result?.name_candidates ?? [],
      amount_candidates: result?.amount_candidates ?? [],
      question,
      transcript: result?.transcript ?? null,
    }),
    trySave: () => {
      if (savingRef.current) return "busy";
      if (!complete || !preview || !f.type || !amountPaise) return "incomplete";
      savingRef.current = true;
      void save();
      return "started";
    },
    question: () => question,
  }));

  return (
    <section className={`card confirm confirm-${f.type ?? "open"}`} aria-labelledby="confirm-title">
      <div className="confirm-body">
        <h2 id="confirm-title" className={result ? "sr-only" : "confirm-title"}>
          {result ? "Confirm this entry" : "New entry"}
        </h2>
        {!editing && (
          <div className="confirm-summary">
            <div className="confirm-tags">
              {f.type ? (
                <span className={`badge badge-${f.type} badge-lg`}>{f.type === "credit" ? "Udhaar \u00b7 credit" : TYPE_LABEL[f.type]}</span>
              ) : (
                <span className="badge badge-need">Type needed</span>
              )}
              <span className={`confirm-status ${needsMethod && missing.includes("method") ? "missing" : ""}`}>
                {needsMethod && missing.includes("method") ? "Cash or UPI?" : status}
              </span>
            </div>
            <div className="confirm-amount num" aria-label="Amount">
              {amountPaise ? formatINR(amountPaise) : <span className="missing">Amount needed</span>}
            </div>
            <div className="confirm-who">
              <span className="confirm-who-label">{f.type === "repayment" ? "From" : f.type === "sale" ? "Customer" : "For"}</span>
              {f.customer ? (
                <b>{f.customer}</b>
              ) : needsCustomer ? (
                <span className="missing">Customer needed</span>
              ) : (
                <span className="confirm-walkin">Walk-in customer</span>
              )}
              {preview?.is_new_customer && <span className="badge badge-new">New customer</span>}
            </div>
            {f.description && <div className="confirm-items">Items: {f.description}</div>}
            <div className="confirm-items" data-testid="entry-date">
              <CalendarDays size={14} style={{ verticalAlign: "-2px" }} /> {dateNeeded ? <span className="missing">Date needed</span> : entryDateLabel(occurredAt)}
            </div>
          </div>
        )}

        {editing && (
          <div className="edit-grid">
            <div className="field">
              <span className="label" id="type-label">Entry type</span>
              <div className="seg" role="group" aria-labelledby="type-label">
                {(["credit", "repayment", "sale"] as TxnType[]).map((t) => (
                  <button key={t} type="button" aria-pressed={f.type === t} onClick={() => set({ type: t })}>
                    {t === "credit" ? "Udhaar" : TYPE_LABEL[t]}
                  </button>
                ))}
              </div>
            </div>
            <div className="field">
              <label htmlFor="amt">Amount</label>
              <div className="input-money">
                <span>₹</span>
                <input id="amt" className="input" inputMode="decimal" autoComplete="off" value={f.amount} onChange={(e) => set({ amount: e.target.value })} placeholder="0" aria-invalid={!!f.amount && !amountPaise} />
              </div>
              {!!f.amount && !amountPaise && <small style={{ color: "var(--danger)" }}>Enter a positive amount up to ₹10,00,000 (max 2 decimals).</small>}
            </div>
            <div className="field">
              <label htmlFor="cust">Customer {needsCustomer ? "" : "(optional)"}</label>
              <input id="cust" className="input" autoComplete="off" value={f.customer} onChange={(e) => set({ customer: e.target.value })} placeholder="e.g. Ramesh" maxLength={40} />
            </div>
            {needsMethod && (
              <div className="field">
                <span className="label" id="method-label">Paid by</span>
                <div className="seg" role="group" aria-labelledby="method-label">
                  {(["cash", "upi"] as Method[]).map((m) => (
                    <button key={m} type="button" aria-pressed={f.method === m} onClick={() => set({ method: m })}>
                      {METHOD_LABEL[m]}
                    </button>
                  ))}
                </div>
              </div>
            )}
            <div className="field">
              <label htmlFor="when">Date</label>
              <input
                id="when"
                className="input"
                type="date"
                value={dateNeeded ? "" : occurredAt ? dayKey(new Date(occurredAt)) : todayKey}
                min={minKey}
                max={todayKey}
                onChange={(e) => e.target.value && e.target.value <= todayKey && e.target.value >= minKey && pickDate(occurredAtForDay(e.target.value))}
              />
            </div>
            <div className="field">
              <label htmlFor="desc">Items / note (optional)</label>
              <input id="desc" className="input" value={f.description} onChange={(e) => set({ description: e.target.value })} placeholder="e.g. rice, oil" maxLength={120} />
            </div>
          </div>
        )}

        {!editing && preview && f.customer && f.type !== "sale" && preview.current_balance_paise !== null && (
          <div className="balance-shift num" aria-label={`${f.customer}'s balance changes from ${formatINR(preview.current_balance_paise)} to ${formatINR(preview.new_balance_paise)}`}>
            <span className="bs-label">{f.customer}'s balance</span>
            <span className="bs-values">
              <span className="bs-from">{formatINR(preview.current_balance_paise)}</span>
              <span className="bs-arrow" aria-hidden="true">→</span>
              <b className={(preview.new_balance_paise ?? 0) > (preview.current_balance_paise ?? 0) ? "bs-up" : "bs-down"}>{formatINR(preview.new_balance_paise)}</b>
            </span>
          </div>
        )}

        {/* Quick answers for anything still missing */}
        {!editing && missing.length > 0 && (
          <div className="chips" role="group" aria-label="Quick answers">
            {missing.includes("amount") &&
              result?.amount_candidates.map((a) => (
                <button key={a} className="chip num" onClick={() => set({ amount: paiseToRupeeInput(a) })}>
                  {formatINR(a)}
                </button>
              ))}
            {missing.includes("customer") &&
              result?.name_candidates.map((n) => (
                <button key={n} className="chip" onClick={() => set({ customer: n })}>
                  {n}
                </button>
              ))}
            {missing.includes("type") &&
              (["credit", "repayment", "sale"] as TxnType[]).map((t) => (
                <button key={t} className="chip" onClick={() => set({ type: t })}>
                  {t === "credit" ? "Udhaar" : TYPE_LABEL[t]}
                </button>
              ))}
            {missing.includes("date") && (
              <>
                <button className="chip" onClick={() => pickDate(null)}>
                  Today
                </button>
                <button className="chip" onClick={() => pickDate(occurredAtForDay(yesterdayKey))}>
                  Yesterday
                </button>
                <button className="chip" onClick={() => setEditing(true)}>
                  <CalendarDays size={14} /> Pick a date
                </button>
              </>
            )}
            {!missing.includes("type") && missing.includes("method") &&
              (["cash", "upi"] as Method[]).map((m) => (
                <button key={m} className="chip" onClick={() => set({ method: m })}>
                  {METHOD_LABEL[m]}
                </button>
              ))}
            {(missing.includes("amount") || missing.includes("customer")) && (
              <button className="chip" onClick={() => setEditing(true)}>
                <Pencil size={14} /> Type it in
              </button>
            )}
          </div>
        )}

        {result?.notes.map((n) => (
          <div className="alert alert-muted" key={n}>
            <Info size={17} /> <span>{n}</span>
          </div>
        ))}
        {preview?.similar_customers.length ? (
          <div className="alert alert-warn">
            <AlertTriangle size={17} />
            <span>
              Did you mean{" "}
              {preview.similar_customers.map((c, i) => (
                <span key={c.id}>
                  {i > 0 && " or "}
                  <button className="linkbtn" style={{ padding: 0 }} onClick={() => set({ customer: c.name })}>
                    {c.name}
                  </button>
                </span>
              ))}
              ?
            </span>
          </div>
        ) : null}
        {preview?.warnings.map((w) => (
          <div className={`alert ${w.includes("new customer") ? "alert-info" : "alert-warn"}`} key={w}>
            {w.includes("new customer") ? <UserPlus size={17} /> : <AlertTriangle size={17} />} <span>{w}</span>
          </div>
        ))}
        {previewError && (
          <div className="alert alert-error" role="alert">
            <AlertTriangle size={17} /> <span>{previewError}</span>
          </div>
        )}

        <p className="ask" aria-live="polite">
          {question}
        </p>

        {saveError && (
          <div className="alert alert-error" role="alert">
            <AlertTriangle size={17} /> <span>{saveError}</span>
          </div>
        )}

        <div className="actions">
          <button className="btn btn-primary btn-block" onClick={save} disabled={!complete || !preview || saving}>
            {saving ? <Loader2 size={18} className="spin" /> : <Check size={18} />}
            {saving ? "Saving…" : repeat ? "Save again as new entry" : "Confirm & save"}
          </button>
          <div className="actions-row actions-quiet">
            {editing ? (
              <button className="btn btn-quiet" onClick={() => setEditing(false)} disabled={saving}>
                <Check size={16} /> Done editing
              </button>
            ) : (
              <button className="btn btn-quiet" onClick={() => setEditing(true)} disabled={saving}>
                <Pencil size={16} /> Edit
              </button>
            )}
            <button className="btn btn-quiet" onClick={onCancel} disabled={saving}>
              <X size={16} /> Cancel
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}

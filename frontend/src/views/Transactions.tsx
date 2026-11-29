import { Fragment, useEffect, useState } from "react";
import { AlertTriangle, History } from "lucide-react";
import { api, ApiError, type Period, type Totals, type Transaction, type TxnType } from "../lib/api";
import { dayKey, formatDayHeading, formatINR } from "../lib/format";
import { Empty, Modal, SkeletonRows, TxnRow, txnTitle } from "../components/common";

const PERIODS: { id: Period; label: string }[] = [
  { id: "today", label: "Today" },
  { id: "yesterday", label: "Yesterday" },
  { id: "week", label: "7 days" },
  { id: "month", label: "This month" },
  { id: "all", label: "All" },
];
const TYPES: { id: TxnType | undefined; label: string }[] = [
  { id: undefined, label: "All types" },
  { id: "credit", label: "Udhaar" },
  { id: "repayment", label: "Repayments" },
  { id: "sale", label: "Sales" },
];

export default function Transactions({ version, onChanged, notify }: { version: number; onChanged: () => void; notify: (m: string) => void }) {
  const [period, setPeriod] = useState<Period>("all");
  const [type, setType] = useState<TxnType | undefined>(undefined);
  const [rows, setRows] = useState<Transaction[] | null>(null);
  const [totals, setTotals] = useState<Totals | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [voiding, setVoiding] = useState<Transaction | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    setRows(null);
    setError(null);
    api
      .transactions(period, type)
      .then((r) => live && (setRows(r.transactions), setTotals(r.totals)))
      .catch((e: ApiError) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [period, type, version]);

  async function confirmVoid() {
    if (!voiding) return;
    setBusy(true);
    try {
      await api.void(voiding.id, reason.trim() || "Cancelled by shopkeeper");
      notify("Entry cancelled. A reversal was recorded for the audit trail.");
      onChanged();
      setVoiding(null);
      setReason("");
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Could not cancel the entry.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <h1 className="page-title">Transactions</h1>
      <p className="page-sub">Every entry, including cancelled ones. Entries are never edited or deleted — cancelling adds a reversal.</p>

      <div className="toolbar chips" role="group" aria-label="Period">
        {PERIODS.map((p) => (
          <button key={p.id} className="chip" aria-pressed={period === p.id} onClick={() => setPeriod(p.id)}>
            {p.label}
          </button>
        ))}
      </div>
      <div className="toolbar">
        <label htmlFor="type-filter" className="sr-only">
          Entry type
        </label>
        <select id="type-filter" className="select" value={type ?? ""} onChange={(e) => setType((e.target.value || undefined) as TxnType | undefined)}>
          {TYPES.map((t) => (
            <option key={t.label} value={t.id ?? ""}>
              {t.label}
            </option>
          ))}
        </select>
      </div>

      {totals && (
        <div className="totals-strip num">
          <div className="card">
            <small>Udhaar given</small>
            <b className="amt-credit">{formatINR(totals.credit_given_paise)}</b>
          </div>
          <div className="card">
            <small>Cash in</small>
            <b>{formatINR(totals.cash_received_paise)}</b>
          </div>
          <div className="card">
            <small>UPI in</small>
            <b>{formatINR(totals.upi_received_paise)}</b>
          </div>
        </div>
      )}

      {error && (
        <div className="alert alert-error" role="alert">
          <AlertTriangle size={18} /> {error}
        </div>
      )}
      <div className="card" style={{ overflow: "hidden" }}>
        {!rows ? (
          <SkeletonRows n={5} />
        ) : rows.length === 0 ? (
          <Empty icon={<History size={22} />} title="No entries for this period">
            Entries you confirm by voice or text will appear here.
          </Empty>
        ) : (
          rows.map((t, i) => {
            const showHead = i === 0 || dayKey(new Date(rows[i - 1].occurred_at)) !== dayKey(new Date(t.occurred_at));
            return (
              <Fragment key={t.id}>
                {showHead && <div className="day-head" style={i === 0 ? { borderTop: 0 } : undefined}>{formatDayHeading(t.occurred_at)}</div>}
                <TxnRow t={t} onVoid={setVoiding} />
              </Fragment>
            );
          })
        )}
      </div>

      <Modal open={voiding !== null} onClose={() => setVoiding(null)} label="Cancel entry">
        {voiding && (
          <>
            <h3>Cancel this entry?</h3>
            <p className="num">
              {txnTitle(voiding)} · {formatINR(voiding.amount_paise)}. A reversal entry will be recorded and balances updated. The original stays visible in history.
            </p>
            <div className="field">
              <label htmlFor="void-reason">Reason (optional)</label>
              <input id="void-reason" className="input" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Wrong amount" maxLength={120} />
            </div>
            <div className="actions-row">
              <button className="btn btn-ghost" onClick={() => setVoiding(null)} disabled={busy}>
                Keep entry
              </button>
              <button className="btn btn-danger" onClick={confirmVoid} disabled={busy}>
                {busy ? "Cancelling…" : "Cancel entry"}
              </button>
            </div>
          </>
        )}
      </Modal>
    </div>
  );
}

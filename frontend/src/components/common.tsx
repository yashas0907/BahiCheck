import { useEffect, useRef, type ReactNode } from "react";
import { ArrowDownLeft, ArrowUpRight, ShoppingBag, Undo2 } from "lucide-react";
import type { Transaction } from "../lib/api";
import { LANDING } from "../lib/nav";
import { formatINR, formatWhen, METHOD_LABEL, TYPE_LABEL } from "../lib/format";

export function Logo({ size = 36 }: { size?: number }) {
  return (
    <svg className="brand-mark" width={size} height={size} viewBox="0 0 64 64" aria-hidden="true">
      <rect width="64" height="64" rx="16" fill="#0f3d2e" />
      <path d="M17 15h23a7 7 0 0 1 7 7v27H24a7 7 0 0 1-7-7z" fill="#fbf7ef" />
      <path d="M17 42a7 7 0 0 0 7 7" fill="none" stroke="#d8ccb3" strokeWidth="2" />
      <path d="M25 32.5l5 5 10-11" fill="none" stroke="#e0801f" strokeWidth="4.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function Brand() {
  return (
    <a className="brand" href={LANDING} aria-label="BahiCheck welcome page" title="Go to the welcome page">
      <Logo />
      <div>
        <div className="brand-name">
          Bahi<em>Check</em>
        </div>
        <div className="brand-tag">Your shop's khata. Just speak.</div>
      </div>
    </a>
  );
}

export function TypeBadge({ type }: { type: string }) {
  return <span className={`badge badge-${type}`}>{TYPE_LABEL[type] ?? type}</span>;
}

export function SampleBadge() {
  return (
    <span className="badge badge-sample" title="Seeded sample data, not a real entry">
      Sample
    </span>
  );
}

export function Empty({ icon, title, children }: { icon: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <div className="empty-icon">{icon}</div>
      <h3>{title}</h3>
      {children && <p>{children}</p>}
    </div>
  );
}

export function SkeletonRows({ n = 3 }: { n?: number }) {
  return (
    <div aria-busy="true" aria-label="Loading">
      {Array.from({ length: n }).map((_, i) => (
        <div className="row" key={i}>
          <div className="skeleton" style={{ width: 40, height: 40 }} />
          <div style={{ flex: 1 }}>
            <div className="skeleton" style={{ width: "50%", height: 14, marginBottom: 6 }} />
            <div className="skeleton" style={{ width: "30%", height: 12 }} />
          </div>
        </div>
      ))}
    </div>
  );
}

const TXN_ICON = { credit: ArrowUpRight, repayment: ArrowDownLeft, sale: ShoppingBag };

export function txnTitle(t: Transaction): string {
  if (t.is_reversal) return `Cancelled: ${TYPE_LABEL[t.type]}${t.customer_name ? ` · ${t.customer_name}` : ""}`;
  if (t.type === "sale") return t.customer_name ? `Sale · ${t.customer_name}` : "Sale";
  return t.customer_name ?? "—";
}

export function TxnRow({ t, onVoid, showBalance }: { t: Transaction; onVoid?: (t: Transaction) => void; showBalance?: boolean }) {
  const Icon = t.is_reversal ? Undo2 : TXN_ICON[t.type];
  const sub = [
    t.is_reversal ? t.void_reason : t.type === "credit" ? "Udhaar" : `${TYPE_LABEL[t.type]} · ${METHOD_LABEL[t.method]}`,
    t.description && !t.is_reversal ? t.description : null,
    formatWhen(t.occurred_at),
  ]
    .filter(Boolean)
    .join(" · ");
  const sign = t.is_reversal ? "" : t.type === "credit" ? "+" : t.type === "repayment" ? "−" : "";
  const title = showBalance && !t.is_reversal
    ? t.type === "credit" ? "Udhaar given" : t.type === "repayment" ? `Repaid · ${METHOD_LABEL[t.method]}` : `Sale · ${METHOD_LABEL[t.method]}`
    : txnTitle(t);
  const ledgerSub = [t.is_reversal ? t.void_reason : t.description, formatWhen(t.occurred_at)].filter(Boolean).join(" · ");
  return (
    <div className={`row ${t.voided ? "is-voided" : ""}`}>
      <div className={`avatar avatar-${t.is_reversal ? "sale" : t.type}`} aria-hidden="true">
        <Icon size={18} />
      </div>
      <div className="row-main">
        <div className="row-title">
          {title}
          {t.voided && <span className="badge badge-void">Cancelled</span>}
          {t.is_sample && <SampleBadge />}
        </div>
        <div className="row-sub">{showBalance ? ledgerSub : sub}</div>
      </div>
      <div className="row-amt num">
        <span className={`amt-${t.type}`}>
          {sign}
          {formatINR(t.amount_paise)}
        </span>
        {showBalance && t.running_balance_paise !== undefined && <small>Bal {formatINR(t.running_balance_paise)}</small>}
      </div>
      {onVoid && !t.voided && !t.is_reversal && (
        <button className="row-action" onClick={() => onVoid(t)} title="Cancel this entry" aria-label={`Cancel entry ${txnTitle(t)} ${formatINR(t.amount_paise)}`}>
          <Undo2 size={16} />
        </button>
      )}
    </div>
  );
}

export function Modal({ open, onClose, children, label }: { open: boolean; onClose: () => void; children: ReactNode; label: string }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal?.();
    if (!open && d.open) d.close?.();
  }, [open]);
  return (
    <dialog ref={ref} className="modal" onClose={onClose} onCancel={onClose} aria-label={label}>
      {open && <div className="modal-body">{children}</div>}
    </dialog>
  );
}

export function Toast({ message, onDone }: { message: string | null; onDone: () => void }) {
  useEffect(() => {
    if (!message) return;
    const t = setTimeout(onDone, 3200);
    return () => clearTimeout(t);
  }, [message, onDone]);
  if (!message) return null;
  return (
    <div className="toast" role="status" aria-live="polite">
      {message}
    </div>
  );
}

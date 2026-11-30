import { useEffect, useState, type ReactNode } from "react";
import { AlertTriangle, Banknote, BookOpen, Database, Mic, ShoppingBag, Smartphone, Users } from "lucide-react";
import { api, ApiError, type Dashboard as DashboardData } from "../lib/api";
import { formatINR, initials, formatWhen } from "../lib/format";
import { navigate } from "../lib/nav";
import { Empty, Modal, SampleBadge, SkeletonRows, TxnRow } from "../components/common";

export default function Dashboard({ version, onChanged, notify }: { version: number; onChanged: () => void; notify: (m: string) => void }) {
  const [data, setData] = useState<DashboardData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmMode, setConfirmMode] = useState<"sample" | "empty" | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    setError(null);
    api
      .dashboard()
      .then((d) => live && setData(d))
      .catch((e: ApiError) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [version]);

  async function doReset() {
    if (!confirmMode) return;
    setBusy(true);
    try {
      await api.reset(confirmMode);
      notify(confirmMode === "empty" ? "Khata cleared. Start recording your own entries." : "Sample data reloaded.");
      onChanged();
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Reset failed");
    } finally {
      setBusy(false);
      setConfirmMode(null);
    }
  }

  if (error) {
    return (
      <div className="alert alert-error" role="alert" style={{ marginTop: 12 }}>
        <AlertTriangle size={18} /> <span>{error}</span>
      </div>
    );
  }

  const t = data?.today;
  return (
    <div>
      {data?.has_sample_data && (
        <div className="sample-banner">
          <span>
            <Database size={15} style={{ verticalAlign: "-2px" }} /> Showing <b>sample data</b> (marked <SampleBadge />) so you can explore. Your own entries are never marked sample.
          </span>
          <button className="linkbtn" onClick={() => setConfirmMode("empty")}>
            Start with an empty khata
          </button>
        </div>
      )}

      <section className="hero" aria-label="Total outstanding udhaar">
        <div className="hero-label">Total udhaar outstanding</div>
        <div className="hero-amount num" data-testid="total-outstanding">
          {data ? formatINR(data.total_outstanding_paise) : "…"}
        </div>
        <div className="hero-sub">
          {data
            ? data.debtor_count
              ? `Owed by ${data.debtor_count} customer${data.debtor_count === 1 ? "" : "s"}`
              : "Nobody owes you money right now"
            : "Loading…"}
        </div>
        <div className="hero-actions">
          <button className="btn btn-speak" onClick={() => navigate("speak")}>
            <Mic size={20} /> Speak an entry
          </button>
          <button className="btn btn-ondark" onClick={() => navigate("khata")}>
            <BookOpen size={18} /> Khata
          </button>
        </div>
      </section>

      <div className="stats">
        <Stat
          wide
          label="Today's sales"
          icon={<ShoppingBag size={15} />}
          tone="slate"
          value={t ? formatINR(t.total_sales_paise) : null}
          foot={t ? `${formatINR(t.sales_paid_paise)} paid · ${formatINR(t.credit_given_paise)} on udhaar` : ""}
        />
        <Stat label="Cash received" icon={<Banknote size={15} />} tone="green" value={t ? formatINR(t.cash_received_paise) : null} foot="Sales + repayments" />
        <Stat label="UPI received" icon={<Smartphone size={15} />} tone="green" value={t ? formatINR(t.upi_received_paise) : null} foot="Sales + repayments" />
      </div>

      <div className="grid-2">
        <section className="section">
          <div className="section-head">
            <h2 className="section-title">Recent entries</h2>
            <button className="linkbtn" onClick={() => navigate("history")}>
              See all
            </button>
          </div>
          <div className="card list">
            {!data ? (
              <SkeletonRows n={4} />
            ) : data.recent.length === 0 ? (
              <Empty icon={<Mic size={22} />} title="No entries yet">
                Tap “Speak an entry” and say something like “Ramesh took 250 rupees on credit”.
              </Empty>
            ) : (
              data.recent.map((x) => <TxnRow key={x.id} t={x} />)
            )}
          </div>
        </section>

        <section className="section section-owes">
          <div className="section-head">
            <h2 className="section-title">Who owes you</h2>
            <button className="linkbtn" onClick={() => navigate("khata")}>
              All customers
            </button>
          </div>
          <div className="card">
            {!data ? (
              <SkeletonRows n={3} />
            ) : data.debtors.length === 0 ? (
              <Empty icon={<Users size={22} />} title="All clear">
                No customer has outstanding udhaar.
              </Empty>
            ) : (
              <ul className="list">
                {data.debtors.map((c) => (
                  <li key={c.id}>
                    <button className="row row-btn" onClick={() => navigate("khata", c.id)}>
                      <div className="avatar avatar-cust">{initials(c.name)}</div>
                      <div className="row-main">
                        <div className="row-title">
                          {c.name} {c.is_sample && <SampleBadge />}
                        </div>
                        <div className="row-sub">{c.last_activity ? `Last entry ${formatWhen(c.last_activity)}` : ""}</div>
                      </div>
                      <div className="row-amt num amt-credit">{formatINR(c.balance_paise)}</div>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div style={{ marginTop: 12, display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button className="btn btn-quiet btn-sm" onClick={() => setConfirmMode("sample")}>
              <Database size={15} /> Reload sample data
            </button>
            {!data?.has_sample_data && (data?.customer_count ?? 0) > 0 && (
              <button className="btn btn-quiet btn-sm" onClick={() => setConfirmMode("empty")}>
                Clear all data
              </button>
            )}
          </div>
        </section>
      </div>

      <Modal open={confirmMode !== null} onClose={() => setConfirmMode(null)} label="Confirm reset">
        <h3>{confirmMode === "empty" ? "Start with an empty khata?" : "Reload sample data?"}</h3>
        <p>
          {confirmMode === "empty"
            ? "This permanently deletes every customer and entry on this BahiCheck server, including any you recorded."
            : "This permanently deletes every customer and entry on this server, including any you recorded, and loads the labelled sample data again."}{" "}
          This can't be undone.
        </p>
        <div className="actions-row">
          <button className="btn btn-ghost" onClick={() => setConfirmMode(null)} disabled={busy}>
            Keep my data
          </button>
          <button className="btn btn-danger" onClick={doReset} disabled={busy}>
            {busy ? "Working…" : confirmMode === "empty" ? "Delete all" : "Delete & reload"}
          </button>
        </div>
      </Modal>
    </div>
  );
}

function Stat({ label, icon, value, foot, tone, wide }: { label: string; icon: ReactNode; value: string | null; foot: string; tone: "green" | "slate"; wide?: boolean }) {
  const bg = tone === "green" ? "var(--green-100)" : "var(--slate-100)";
  const fg = tone === "green" ? "var(--green-700)" : "var(--slate)";
  return (
    <div className={`card stat ${wide ? "stat-wide" : ""}`}>
      <div className="stat-label">
        <span className="stat-icon" style={{ background: bg, color: fg }}>
          {icon}
        </span>
        {label}
      </div>
      <div className="stat-value num">{value ?? <span className="skeleton" style={{ display: "inline-block", width: 90, height: 24 }} />}</div>
      <div className="stat-foot num">{foot}</div>
    </div>
  );
}

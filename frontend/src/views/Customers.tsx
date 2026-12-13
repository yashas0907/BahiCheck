import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, ArrowLeft, Mic, Search, Users } from "lucide-react";
import { api, ApiError, type CustomerSummary, type Transaction } from "../lib/api";
import { formatINR, formatWhen, initials } from "../lib/format";
import { navigate } from "../lib/nav";
import ReminderPanel from "../components/ReminderPanel";
import { Empty, SampleBadge, SkeletonRows, TxnRow } from "../components/common";

export default function Customers({ version, customerId }: { version: number; customerId: number | null }) {
  return customerId ? <Ledger id={customerId} version={version} /> : <CustomerList version={version} />;
}

function CustomerList({ version }: { version: number }) {
  const [rows, setRows] = useState<CustomerSummary[] | null>(null);
  const [total, setTotal] = useState(0);
  const [q, setQ] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .customers()
      .then((r) => (setRows(r.customers), setTotal(r.total_outstanding_paise)))
      .catch((e: ApiError) => setError(e.message));
  }, [version]);

  const filtered = useMemo(() => (rows ?? []).filter((c) => c.name.toLowerCase().includes(q.trim().toLowerCase())), [rows, q]);

  return (
    <div>
      <h1 className="page-title">Khata</h1>
      <p className="page-sub num">
        {rows ? `${rows.length} customer${rows.length === 1 ? "" : "s"} · ${formatINR(total)} outstanding` : "Loading customers…"}
      </p>
      {error && (
        <div className="alert alert-error" role="alert">
          <AlertTriangle size={18} /> {error}
        </div>
      )}
      {rows && rows.length > 0 && (
        <div className="search">
          <Search size={18} />
          <label htmlFor="cust-search" className="sr-only">
            Search customers
          </label>
          <input id="cust-search" className="input" placeholder="Search customers" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
      )}
      <div className="card">
        {!rows ? (
          <SkeletonRows n={4} />
        ) : rows.length === 0 ? (
          <Empty icon={<Users size={22} />} title="No customers yet">
            Customers are added automatically when you confirm their first udhaar or repayment.
          </Empty>
        ) : filtered.length === 0 ? (
          <Empty icon={<Search size={22} />} title="No match">
            No customer named “{q}”.
          </Empty>
        ) : (
          <ul className="list">
            {filtered.map((c) => (
              <li key={c.id}>
                <button className="row row-btn" onClick={() => navigate("khata", c.id)}>
                  <div className="avatar avatar-cust">{initials(c.name)}</div>
                  <div className="row-main">
                    <div className="row-title">
                      {c.name} {c.is_sample && <SampleBadge />}
                    </div>
                    <div className="row-sub">
                      {c.entries} entr{c.entries === 1 ? "y" : "ies"}
                      {c.last_activity ? ` · last ${formatWhen(c.last_activity)}` : ""}
                    </div>
                  </div>
                  <div className={`row-amt num ${c.balance_paise > 0 ? "amt-credit" : "amt-repayment"}`}>
                    {c.balance_paise > 0 ? formatINR(c.balance_paise) : c.balance_paise < 0 ? `${formatINR(-c.balance_paise)} adv.` : "Clear"}
                    <small>{c.balance_paise > 0 ? "owes you" : c.balance_paise < 0 ? "advance" : "no dues"}</small>
                  </div>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function Ledger({ id, version }: { id: number; version: number }) {
  const [data, setData] = useState<{ customer: CustomerSummary; entries: Transaction[] } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setData(null);
    api
      .customer(id)
      .then(setData)
      .catch((e: ApiError) => setError(e.status === 404 ? "This customer doesn't exist." : e.message));
  }, [id, version]);

  const c = data?.customer;
  return (
    <div>
      <button className="btn btn-quiet btn-sm" onClick={() => navigate("khata")} style={{ marginLeft: -8 }}>
        <ArrowLeft size={16} /> All customers
      </button>
      {error && (
        <div className="alert alert-error" role="alert" style={{ marginTop: 10 }}>
          <AlertTriangle size={18} /> {error}
        </div>
      )}
      {!error && (
        <div className="card" style={{ marginTop: 8 }}>
          <div className="ledger-head">
            <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
              <div className="avatar avatar-cust" style={{ width: 52, height: 52, fontSize: 18 }}>
                {c ? initials(c.name) : ""}
              </div>
              <div style={{ flex: 1 }}>
                <h1 className="page-title" style={{ margin: 0 }}>
                  {c?.name ?? "…"} {c?.is_sample && <SampleBadge />}
                </h1>
                <div className="num" style={{ color: c && c.balance_paise > 0 ? "var(--saffron-700)" : "var(--green-700)", fontWeight: 700, fontSize: 18 }}>
                  {c ? (c.balance_paise > 0 ? `Owes ${formatINR(c.balance_paise)}` : c.balance_paise < 0 ? `${formatINR(-c.balance_paise)} advance` : "No dues") : ""}
                </div>
              </div>
            </div>
            {c && (
              <div className="ledger-figs num">
                <div>
                  <small>Udhaar given</small>
                  <b>{formatINR(c.credit_total_paise)}</b>
                </div>
                <div>
                  <small>Repaid</small>
                  <b>{formatINR(c.repaid_total_paise)}</b>
                </div>
                <div>
                  <small>Balance</small>
                  <b>{formatINR(c.balance_paise)}</b>
                </div>
              </div>
            )}
            <button className="btn btn-speak" onClick={() => navigate("speak")}>
              <Mic size={18} /> Speak an entry
            </button>
          </div>
          <div className="day-head">Ledger · newest first · running balance</div>
          {!data ? (
            <SkeletonRows n={3} />
          ) : data.entries.length === 0 ? (
            <Empty icon={<Users size={22} />} title="No entries yet" />
          ) : (
            <div className="list">
              {data.entries.map((t) => (
                <TxnRow key={t.id} t={t} showBalance />
              ))}
            </div>
          )}
        </div>
      )}
      {c && <ReminderPanel key={c.id} customer={c} />}
    </div>
  );
}

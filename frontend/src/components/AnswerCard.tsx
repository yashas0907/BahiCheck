import { HelpCircle, MessageSquareText } from "lucide-react";
import type { AnswerResult, NotUnderstood } from "../lib/api";
import { formatINR, initials } from "../lib/format";
import { navigate } from "../lib/nav";
import { TxnRow } from "./common";

export default function AnswerCard({ result, onAsk }: { result: AnswerResult | NotUnderstood; onAsk: (q: string) => void }) {
  if (result.kind === "not_understood") {
    return (
      <section className="card card-pad" aria-live="polite">
        <div className="alert alert-warn">
          <HelpCircle size={18} /> <span>{result.text}</span>
        </div>
        {result.suggestions && (
          <div className="chips" style={{ marginTop: 12 }}>
            {result.suggestions.map((s) => (
              <button key={s} className="chip" onClick={() => onAsk(s)}>
                {s}
              </button>
            ))}
          </div>
        )}
      </section>
    );
  }
  const rows = result.transactions ?? [];
  const people = result.intent === "debtors" || result.intent === "total_outstanding" ? (result.customers ?? []) : [];
  return (
    <section className="card" aria-live="polite" aria-labelledby="answer-text">
      <div className="card-pad" style={{ display: "grid", gap: 8 }}>
        <div className="transcript-label">
          <span>
            <MessageSquareText size={13} style={{ verticalAlign: "-2px" }} /> Answer from your khata
          </span>
        </div>
        <p className="answer-text" id="answer-text">
          {result.text}
        </p>
        {result.customer && (
          <button className="btn btn-ghost btn-sm" style={{ justifySelf: "start" }} onClick={() => navigate("khata", result.customer!.id)}>
            Open {result.customer.name}'s khata
          </button>
        )}
        {result.intent === "unknown_customer" && result.similar?.length ? (
          <div className="chips">
            {result.similar.map((c) => (
              <button key={c.id} className="chip" onClick={() => onAsk(`How much does ${c.name} owe me?`)}>
                Did you mean {c.name}?
              </button>
            ))}
          </div>
        ) : null}
      </div>
      {people.length > 0 && (
        <ul className="list" style={{ borderTop: "1px solid var(--line)" }}>
          {people.map((c) => (
            <li key={c.id}>
              <button className="row row-btn" onClick={() => navigate("khata", c.id)}>
                <div className="avatar avatar-cust">{initials(c.name)}</div>
                <div className="row-main">
                  <div className="row-title">{c.name}</div>
                </div>
                <div className="row-amt num amt-credit">{formatINR(c.balance_paise)}</div>
              </button>
            </li>
          ))}
        </ul>
      )}
      {rows.length > 0 && (
        <div className="list" style={{ borderTop: "1px solid var(--line)" }}>
          {rows.slice(0, 12).map((t) => (
            <TxnRow key={t.id} t={t} />
          ))}
        </div>
      )}
    </section>
  );
}

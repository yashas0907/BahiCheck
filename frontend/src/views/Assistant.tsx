import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { AlertTriangle, CheckCircle2, Keyboard, Loader2, Mic, MicOff, PenLine, RotateCcw, Send, Square, Undo2 } from "lucide-react";
import { api, ApiError, type InterpretResult, type TransactionResult } from "../lib/api";
import { formatINR, TYPE_LABEL } from "../lib/format";
import { LANGUAGES, micPermissionState, SPEECH_ERROR_MESSAGES, useSpeechRecognition } from "../lib/speech";
import { useVoiceReplies } from "../lib/voiceReplies";
import VoiceControls from "../components/VoiceControls";
import ConfirmCard, { confirmQuestion, type SavedInfo } from "../components/ConfirmCard";
import AnswerCard from "../components/AnswerCard";
import { navigate } from "../lib/nav";

const EXAMPLES = [
  "Ramesh took 250 rupees worth of groceries on credit",
  "Ramesh ge 250 rupees udhaar haaku",
  "Suresh paid 500 rupees through UPI",
  "Add 100 rupees cash repayment from Ramesh",
  "How much does Ramesh owe me?",
  "Who still owes me money?",
];

type Phase =
  | { kind: "idle" }
  | { kind: "processing"; text: string }
  | { kind: "result"; result: InterpretResult; source: "voice" | "text" }
  | { kind: "manual" }
  | { kind: "saved"; saved: SavedInfo; undone?: boolean }
  | { kind: "failed"; message: string; text: string; source: "voice" | "text" };

const LS_LANG = "bahicheck.lang";

function balanceLine(s: SavedInfo): string | null {
  const t = s.transaction;
  if (!t.customer_name || s.balance === null) return null;
  return s.balance > 0 ? `${t.customer_name} now owes ${formatINR(s.balance)}` : s.balance < 0 ? `${t.customer_name} has ${formatINR(-s.balance)} in advance` : `${t.customer_name}'s khata is clear`;
}

function actionLine(s: SavedInfo): string {
  const t = s.transaction;
  const amt = formatINR(t.amount_paise);
  return t.type === "credit" ? `${amt} udhaar added for ${t.customer_name}` : t.type === "repayment" ? `${amt} ${t.method === "upi" ? "UPI" : "cash"} repayment from ${t.customer_name}` : `${amt} ${t.method === "upi" ? "UPI" : "cash"} sale recorded`;
}

function savedSentence(s: SavedInfo): string {
  const t = s.transaction;
  const amt = formatINR(t.amount_paise);
  let line =
    t.type === "credit"
      ? `Saved. ${amt} udhaar added for ${t.customer_name}.`
      : t.type === "repayment"
        ? `Saved. ${amt} ${t.method === "upi" ? "UPI" : "cash"} repayment from ${t.customer_name}.`
        : `Saved. ${amt} ${t.method === "upi" ? "UPI" : "cash"} sale recorded.`;
  if (t.customer_name && s.balance !== null) {
    line += s.balance > 0 ? ` ${t.customer_name} now owes ${formatINR(s.balance)}.` : s.balance < 0 ? ` ${t.customer_name} has ${formatINR(-s.balance)} in advance.` : ` ${t.customer_name}'s khata is clear.`;
  }
  return line;
}

export default function Assistant({ onSaved, notify, startTyping = false }: { onSaved: () => void; notify: (m: string) => void; startTyping?: boolean }) {
  const [lang, setLang] = useState(() => localStorage.getItem(LS_LANG) ?? "en-IN");
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const [transcript, setTranscript] = useState("");
  const [typed, setTyped] = useState("");
  const [permDenied, setPermDenied] = useState(false);
  const [undoing, setUndoing] = useState(false);
  const [transcriptSource, setTranscriptSource] = useState<"voice" | "text">("voice");
  const inputRef = useRef<HTMLInputElement>(null);
  const resultRef = useRef<HTMLDivElement>(null);
  const language = LANGUAGES.find((l) => l.code === lang) ?? LANGUAGES[0];

  const voice = useVoiceReplies("en-IN");
  const say = voice.say;
  const stopSpeaking = voice.stop;

  const process = useCallback(
    async (text: string, source: "voice" | "text") => {
      const clean = text.trim();
      if (!clean) return;
      setTranscript(clean);
      setTranscriptSource(source);
      setPhase({ kind: "processing", text: clean });
      try {
        const result = await api.interpret(clean, lang);
        setPhase({ kind: "result", result, source });
        if (result.kind === "answer" || result.kind === "not_understood") say(result.text);
        else if (result.status === "ready") {
          const d = result.draft;
          if (d.possible_duplicate) say("This looks like a repeat of an entry saved a moment ago. Save it again only if it is a separate entry.");
          else say(confirmQuestion({ type: d.type, method: d.method, amount_paise: d.amount_paise, customer: d.customer_name ?? "" }));
        } else say(result.question);
      } catch (e) {
        setPhase({ kind: "failed", message: e instanceof ApiError ? e.message : "Something went wrong.", text: clean, source });
      }
    },
    [lang, say],
  );

  const speech = useSpeechRecognition((text) => process(text, "voice"));

  useEffect(() => {
    micPermissionState().then((s) => setPermDenied(s === "denied"));
  }, []);
  useEffect(() => {
    if (startTyping) inputRef.current?.focus();
  }, [startTyping]);
  useEffect(() => {
    if (phase.kind === "result" || phase.kind === "saved" || phase.kind === "manual") {
      const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
      resultRef.current?.scrollIntoView?.({ behavior: reduce ? "auto" : "smooth", block: "start" });
      resultRef.current?.focus({ preventScroll: true });
    }
  }, [phase.kind]);
  useEffect(() => {
    if (speech.error === "permission-denied") setPermDenied(true);
  }, [speech.error]);

  const listening = speech.status === "listening";
  const processing = phase.kind === "processing";

  function toggleMic() {
    if (listening) {
      speech.stop();
      return;
    }
    stopSpeaking();
    setTranscript("");
    setPhase({ kind: "idle" });
    speech.start(lang);
  }

  function submitTyped(e: FormEvent) {
    e.preventDefault();
    if (!typed.trim() || processing) return;
    speech.cancel();
    process(typed, "text");
    setTyped("");
  }

  function reset() {
    stopSpeaking();
    speech.cancel();
    setTranscript("");
    setPhase({ kind: "idle" });
  }

  function handleSaved(saved: SavedInfo) {
    setPhase({ kind: "saved", saved });
    onSaved();
    say(saved.duplicate ? "This entry was already saved." : savedSentence(saved));
  }

  async function undo(saved: SavedInfo) {
    setUndoing(true);
    try {
      await api.void(saved.transaction.id, "Undone right after saving");
      setPhase({ kind: "saved", saved, undone: true });
      onSaved();
      notify("Entry cancelled. The original stays in history, marked as cancelled.");
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Could not undo.");
    } finally {
      setUndoing(false);
    }
  }

  const micLabel = !speech.supported
    ? "Voice input unavailable"
    : listening
      ? "Listening… tap to stop"
      : processing
        ? "Understanding…"
        : "Tap and speak";

  return (
    <div className="voice">
      <div>
        <h1 className="page-title">Speak to your khata</h1>
        <p className="page-sub">Say an entry or ask a question. Nothing is saved until you confirm.</p>
      </div>

      <section className={`card voice-stage ${listening ? "is-listening" : ""}`} aria-label="Voice input">
        <div className="lang-row">
          <label className="lang-label" htmlFor="lang">
            Language
          </label>
          <select id="lang" className="select" value={lang} onChange={(e) => (setLang(e.target.value), localStorage.setItem(LS_LANG, e.target.value))} disabled={listening}>
            {LANGUAGES.map((l) => (
              <option key={l.code} value={l.code}>
                {l.label}
                {l.beta ? " (beta)" : ""}
              </option>
            ))}
          </select>
        </div>

        <div className={`mic-wrap ${listening ? "listening" : ""}`}>
          <span className="mic-ring" />
          <span className="mic-ring" />
          <span className="mic-ring" />
          <button
            className={`mic ${listening ? "listening" : ""} ${processing ? "processing" : ""}`}
            onClick={toggleMic}
            disabled={!speech.supported || processing}
            aria-label={listening ? "Stop listening" : "Start voice input"}
            aria-pressed={listening}
            data-testid="mic"
          >
            {processing ? <Loader2 size={46} className="spin" /> : listening ? <Square size={40} fill="currentColor" /> : speech.supported ? <Mic size={50} /> : <MicOff size={46} />}
          </button>
        </div>
        {listening && (
          <span className="live-chip" aria-hidden="true">
            <span className="live-dot" /> Listening
          </span>
        )}
        <p className="mic-state" role="status" aria-live="polite">
          {micLabel}
        </p>
        {listening ? (
          <div className="wave" aria-hidden="true">
            <span /> <span /> <span /> <span /> <span />
          </div>
        ) : (
          <p className="mic-help">{language.hint}</p>
        )}

        {!speech.supported && (
          <div className="alert alert-warn" style={{ marginTop: 14, textAlign: "left" }} role="alert">
            <AlertTriangle size={18} />
            <span>
              This browser doesn't support speech recognition. Use Chrome or Edge (desktop or Android) for voice — or type your entry below. Everything else works the same.
            </span>
          </div>
        )}
        {speech.supported && permDenied && speech.status !== "error" && (
          <div className="alert alert-warn" style={{ marginTop: 14, textAlign: "left" }}>
            <MicOff size={18} /> <span>{SPEECH_ERROR_MESSAGES["permission-denied"]}</span>
          </div>
        )}
        {speech.status === "error" && speech.error && (
          <div className="alert alert-error" style={{ marginTop: 14, textAlign: "left" }} role="alert">
            <AlertTriangle size={18} />
            <span style={{ flex: 1 }}>{SPEECH_ERROR_MESSAGES[speech.error]}</span>
            {speech.error !== "permission-denied" && (
              <button className="btn btn-ghost btn-sm" onClick={toggleMic}>
                <RotateCcw size={15} /> Retry
              </button>
            )}
          </div>
        )}

        {(listening || transcript) && (
          <div className="transcript" aria-live="polite">
            <div className="transcript-label">
              <span>{listening ? "Hearing" : transcriptSource === "text" ? "You typed" : "You said"}</span>
              <span>{language.label}</span>
            </div>
            <div className={`transcript-text ${listening ? "interim" : ""}`} data-testid="transcript">
              {listening ? speech.interim || "…" : transcript}
            </div>
          </div>
        )}
        <VoiceControls voice={voice} />
      </section>

      <form className="typebox" onSubmit={submitTyped} aria-label="Type instead">
        <label htmlFor="typed" className="sr-only">
          Type an entry or question
        </label>
        <input
          id="typed"
          ref={inputRef}
          className="input"
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          placeholder="Or type: Ramesh took 250 on credit"
          autoComplete="off"
          maxLength={500}
          disabled={processing}
        />
        <button className="btn btn-primary" type="submit" disabled={!typed.trim() || processing} aria-label="Send typed text">
          <Send size={18} />
        </button>
      </form>

      <div ref={resultRef} tabIndex={-1} className="result-region" aria-label="Result">
      {phase.kind === "processing" && (
        <div className="card card-pad" aria-busy="true" style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <Loader2 size={18} className="spin" /> Understanding “{phase.text}”…
        </div>
      )}

      {phase.kind === "failed" && (
        <div className="alert alert-error" role="alert">
          <AlertTriangle size={18} />
          <span style={{ flex: 1 }}>{phase.message}</span>
          <button className="btn btn-ghost btn-sm" onClick={() => process(phase.text, phase.source)}>
            <RotateCcw size={15} /> Retry
          </button>
        </div>
      )}

      {phase.kind === "result" && phase.result.kind === "transaction" && (
        <ConfirmCard key={phase.result.transcript} result={phase.result as TransactionResult} source={phase.source} onSaved={handleSaved} onCancel={reset} />
      )}
      {phase.kind === "result" && phase.result.kind !== "transaction" && <AnswerCard result={phase.result} onAsk={(q) => process(q, "text")} />}
      {phase.kind === "manual" && <ConfirmCard result={null} source="manual" onSaved={handleSaved} onCancel={reset} />}

      {phase.kind === "saved" && (
        <section className={`card success ${phase.undone ? "is-undone" : ""}`} aria-live="polite">
          <div className="success-icon">
            {phase.undone ? <Undo2 size={30} /> : <CheckCircle2 size={32} />}
          </div>
          <h2 className="success-title">{phase.undone ? "Entry cancelled" : phase.saved.duplicate ? "Already saved" : "Saved to khata"}</h2>
          {phase.undone ? (
            <p className="success-sub">A reversal was recorded. The original entry stays in history, marked as cancelled.</p>
          ) : phase.saved.duplicate ? (
            <p className="success-sub">This entry was already recorded earlier, so it was not added twice.</p>
          ) : (
            <>
              {balanceLine(phase.saved) && <p className="success-outcome num">{balanceLine(phase.saved)}</p>}
              <p className="success-sub">{actionLine(phase.saved)}.</p>
            </>
          )}
          {!phase.undone && (
            <p className="success-meta num">
              Entry #{phase.saved.transaction.id} · {TYPE_LABEL[phase.saved.transaction.type]} · {formatINR(phase.saved.transaction.amount_paise)}
            </p>
          )}
          <div className="actions-row" style={{ maxWidth: 420, margin: "0 auto" }}>
            <button className="btn btn-primary" onClick={reset}>
              <Mic size={17} /> Next entry
            </button>
            {phase.undone ? (
              <button className="btn btn-ghost" onClick={() => navigate("history")}>
                View history
              </button>
            ) : (
              <button className="btn btn-ghost" onClick={() => undo(phase.saved)} disabled={undoing || phase.saved.duplicate}>
                {undoing ? <Loader2 size={16} className="spin" /> : <Undo2 size={16} />} Undo
              </button>
            )}
          </div>
          {phase.saved.transaction.customer_id && !phase.undone && (
            <button className="linkbtn" style={{ marginTop: 12 }} onClick={() => navigate("khata", phase.saved.transaction.customer_id!)}>
              Open {phase.saved.transaction.customer_name}'s khata →
            </button>
          )}
        </section>
      )}

      </div>

      {phase.kind === "idle" && (
        <>
          <div>
            <div className="section-head" style={{ justifyContent: "center" }}>
              <h2 className="section-title">
                <Keyboard size={13} style={{ verticalAlign: "-2px" }} /> Try saying or typing
              </h2>
            </div>
            <div className="examples">
              {EXAMPLES.map((ex) => (
                <button key={ex} className="example" onClick={() => (setTyped(ex), inputRef.current?.focus())} title="Put this example in the text box">
                  “{ex}”
                </button>
              ))}
            </div>
          </div>
          <button className="btn btn-ghost" onClick={() => (speech.cancel(), setPhase({ kind: "manual" }))}>
            <PenLine size={17} /> Add an entry manually
          </button>
        </>
      )}

      <p className="privacy-note">
        Voice is converted to text by your browser's built-in speech service (in Chrome this uses Google's servers). BahiCheck itself only receives the text — never audio.
      </p>
    </div>
  );
}

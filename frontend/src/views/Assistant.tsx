import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { AlertTriangle, CheckCircle2, Info, Keyboard, Loader2, Mic, MicOff, PenLine, RotateCcw, Send, Square, Undo2 } from "lucide-react";
import { api, ApiError, type CustomerResult, type InterpretResult, type Reminder, type ReminderCardData, type ReminderResult, type TransactionResult } from "../lib/api";
import { formatINR, isTodayIST, spokenDate, TYPE_LABEL } from "../lib/format";
import { LANGUAGES, micPermissionState, SPEECH_ERROR_MESSAGES, useSpeechRecognition } from "../lib/speech";
import { useVoiceReplies } from "../lib/voiceReplies";
import VoiceControls from "../components/VoiceControls";
import ConfirmCard, { advanceLine, confirmQuestion, UNKNOWN_SAVE, type ConfirmHandle, type SavedInfo } from "../components/ConfirmCard";
import AnswerCard from "../components/AnswerCard";
import CustomerCard, { type AddedCustomer } from "../components/CustomerCard";
import ReminderCard, { ReminderOutcome, reminderSentence, UNKNOWN_SEND } from "../components/ReminderCard";
import { navigate } from "../lib/nav";

const EXAMPLES = [
  "Ramesh took 250 rupees worth of groceries on credit",
  "Ramesh ge 250 rupees udhaar haaku",
  "Suresh paid 500 rupees through UPI",
  "Add 100 rupees cash repayment from Ramesh",
  "How much does Ramesh owe me?",
  "Who still owes me money?",
  "Send Ramesh a WhatsApp reminder",
];

type Phase =
  | { kind: "idle" }
  | { kind: "processing"; text: string }
  | { kind: "result"; result: InterpretResult; source: "voice" | "text" | "manual" }
  | { kind: "manual" }
  | { kind: "saved"; saved: SavedInfo; undone?: boolean }
  | { kind: "customer_added"; customer: AddedCustomer }
  | { kind: "reminded"; reminder: Reminder; link: string | null }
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

const STILL_SAVING = "Already saving this entry. I'll tell you the result, and you can undo it after that.";
const UNKNOWN_CLOSED = "I couldn't confirm whether that entry was saved. Check History before entering it again.";
const STILL_SENDING = "Already working on this reminder. I'll tell you the result.";
const SEND_UNKNOWN_CLOSED = "I couldn't confirm whether that reminder went out. Check the customer's khata before sending another.";
const REPEAT_LINE = "This looks like a repeat of an entry saved a moment ago. Save it again only if it is a separate entry.";

type CardResult = TransactionResult | CustomerResult | ReminderResult;
/** A phone number is typed, so there is nothing to listen for. */
const canAnswerAloud = (r: CardResult) => !(r.kind === "reminder" && r.status === "needs_contact");

/** What BahiCheck asks about a card: the open question, or "save this?". */
function cardPrompt(r: CardResult): string {
  if (r.kind === "reminder") return `${r.notes.map((n) => `${n} `).join("")}${r.question}`;
  if (r.kind === "customer" || r.status !== "ready") return r.question;
  const d = r.draft;
  if (d.possible_duplicate) return advanceLine(d) + REPEAT_LINE;
  // Things a listener must hear before saying "yes": a look-alike name, an advance, the date.
  let before = "";
  if (d.is_new_customer && d.similar_customers.length) before += `You already have ${d.similar_customers.map((c) => c.name).join(" or ")}. `;
  before += advanceLine(d);
  if (!isTodayIST(d.occurred_at)) before += `Dated ${spokenDate(d.occurred_at!)}. `;
  return before + confirmQuestion({ type: d.type, method: d.method, amount_paise: d.amount_paise, customer: d.customer_name ?? "", isNew: d.is_new_customer });
}

export default function Assistant({ onSaved, notify, startTyping = false }: { onSaved: () => void; notify: (m: string) => void; startTyping?: boolean }) {
  const [lang, setLang] = useState(() => localStorage.getItem(LS_LANG) ?? "en-IN");
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const [transcript, setTranscript] = useState("");
  const [typed, setTyped] = useState("");
  const [permDenied, setPermDenied] = useState(false);
  const [undoing, setUndoing] = useState(false);
  const [transcriptSource, setTranscriptSource] = useState<"voice" | "text">("voice");
  // Conversation about the open card
  const [turn, setTurn] = useState(0); // a new card (or an answered one) remounts ConfirmCard
  const [heard, setHeard] = useState<{ said: string; understood: string } | null>(null);
  const [replyNote, setReplyNote] = useState<string | null>(null);
  const [replyBusy, setReplyBusy] = useState(false);
  const replyBusyRef = useRef(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const resultRef = useRef<HTMLDivElement>(null);
  const cardRef = useRef<ConfirmHandle>(null);
  const lastSavedRef = useRef<SavedInfo | null>(null); // the entry "undo" refers to (this session only)
  const lastAddedRef = useRef<string | null>(null); // a customer added after that entry (undo must not reach past it)
  const lastRemindedRef = useRef<string | null>(null); // a reminder after that entry (undo must not reach past it either)
  const reminderOpen = () => phaseRef.current.kind === "result" && phaseRef.current.result.kind === "reminder";
  const language = LANGUAGES.find((l) => l.code === lang) ?? LANGUAGES[0];

  const cardOpen = phase.kind === "manual" || (phase.kind === "result" && (phase.result.kind === "transaction" || phase.result.kind === "customer" || phase.result.kind === "reminder"));
  // Latest values for callbacks that run after a reply is spoken or a request returns
  const phaseRef = useRef(phase);
  phaseRef.current = phase;
  const cardOpenRef = useRef(cardOpen);
  cardOpenRef.current = cardOpen;
  const langRef = useRef(lang);
  langRef.current = lang;
  const permRef = useRef(permDenied);
  permRef.current = permDenied;

  const voice = useVoiceReplies("en-IN");
  const say = voice.say;
  const stopSpeaking = voice.stop;

  const inputHandler = useRef<(text: string, source: "voice" | "text") => void>(() => {});
  const speech = useSpeechRecognition((text) => inputHandler.current(text, "voice"));
  const startListening = speech.start;
  const speechSupported = speech.supported;

  /** After BahiCheck asks about the open card in a voice conversation, listen once for the answer. */
  const listenForAnswer = useCallback(() => {
    if (!speechSupported || !cardOpenRef.current || permRef.current) return;
    startListening(langRef.current);
  }, [speechSupported, startListening]);

  const sayCard = useCallback(
    (r: CardResult, prefix: string, listen: boolean) => say(prefix + cardPrompt(r), listen && canAnswerAloud(r) ? listenForAnswer : undefined),
    [say, listenForAnswer],
  );

  async function undo(saved: SavedInfo): Promise<boolean> {
    setUndoing(true);
    try {
      await api.void(saved.transaction.id, "Undone right after saving");
      if (lastSavedRef.current?.transaction.id === saved.transaction.id) lastSavedRef.current = null;
      setPhase({ kind: "saved", saved, undone: true });
      onSaved();
      notify("Entry cancelled. The original stays in history, marked as cancelled.");
      return true;
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Could not undo.");
      return false;
    } finally {
      setUndoing(false);
    }
  }

  async function undoLast(prev: Phase) {
    const s = lastSavedRef.current;
    if (lastRemindedRef.current) {
      // The last thing done was a reminder: never cancel an older money entry instead.
      setPhase(prev.kind === "processing" ? { kind: "idle" } : prev);
      const msg = `A reminder for ${lastRemindedRef.current} can't be undone, and no money changed. Undo only cancels money entries; to cancel an older one, open History.`;
      setReplyNote(msg);
      say(msg);
      return;
    }
    if (lastAddedRef.current) {
      // The last thing done was adding a customer: never cancel an older money entry instead.
      setPhase(prev.kind === "processing" ? { kind: "idle" } : prev);
      const msg = `${lastAddedRef.current} was added as a customer with no entries, so no money changed. Undo only cancels money entries; to cancel an older one, open History.`;
      setReplyNote(msg);
      say(msg);
      return;
    }
    if (!s) {
      setPhase(prev.kind === "processing" ? { kind: "idle" } : prev);
      const msg = "Undo only cancels the last entry saved on this screen, and there is none. To cancel an older entry, open History.";
      setReplyNote(msg);
      say(msg);
      return;
    }
    if (await undo(s)) say(`Undone. The ${actionLine(s)} entry was cancelled.`);
    else setPhase(prev.kind === "processing" ? { kind: "idle" } : prev);
  }

  const process = useCallback(
    async (text: string, source: "voice" | "text") => {
      const clean = text.trim();
      if (!clean) return;
      const prev = phaseRef.current;
      setTranscript(clean);
      setTranscriptSource(source);
      setHeard(null);
      setReplyNote(null);
      setPhase({ kind: "processing", text: clean });
      try {
        const result = await api.interpret(clean, lang);
        if (result.kind === "command") {
          const savedShown = prev.kind === "saved" && !prev.undone;
          if (result.command === "undo") return void undoLast(prev);
          if (prev.kind === "customer_added" && (result.command === "confirm" || result.command === "cancel")) {
            const msg = `${prev.customer.name} is already in your khata. Nothing more was added.`;
            setPhase(prev);
            setReplyNote(msg);
            say(msg);
            return;
          }
          if (savedShown && (result.command === "confirm" || result.command === "cancel")) {
            // A late or repeated "yes" never saves twice.
            const msg = result.command === "confirm" ? "That entry is already saved." : "That entry is already saved. Say “undo” to cancel it.";
            setPhase(prev);
            setReplyNote(msg);
            say(msg);
            return;
          }
          setPhase({ kind: "result", result: { kind: "not_understood", text: result.text }, source });
          say(result.text);
          return;
        }
        setPhase({ kind: "result", result, source });
        if (result.kind === "transaction" || result.kind === "customer" || result.kind === "reminder") {
          setTurn((t) => t + 1);
          sayCard(result, "", source === "voice");
        } else say(result.text);
      } catch (e) {
        setPhase({ kind: "failed", message: e instanceof ApiError ? e.message : "Something went wrong.", text: clean, source });
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [lang, say, sayCard],
  );

  /** Cancel by voice, typing or button. Says "nothing was saved" only when that is certain. */
  function cancelCard(message = cardRef.current?.state() === "unknown" ? (reminderOpen() ? SEND_UNKNOWN_CLOSED : UNKNOWN_CLOSED) : reminderOpen() ? "Cancelled. No reminder was sent." : "Cancelled. Nothing was saved.") {
    stopSpeaking();
    speech.cancel();
    setTranscript("");
    setHeard(null);
    setPhase({ kind: "idle" });
    setReplyNote(message);
    say(message);
  }

  /** A spoken or typed answer to the open card. It can only change or resolve that card. */
  async function reply(text: string, source: "voice" | "text") {
    let card = cardRef.current;
    const clean = text.trim();
    if (!card || !clean || replyBusyRef.current) return; // one answer at a time
    replyBusyRef.current = true;
    setTranscript(clean);
    setTranscriptSource(source);
    setReplyNote(null);
    setReplyBusy(true);
    const voiceTurn = source === "voice";
    try {
      const answered = card.pending();
      const r = await api.reply(clean, answered);
      card = cardRef.current; // the card as it is now: it may have been edited while we waited
      if (!cardOpenRef.current || !card) return; // closed while we waited
      const state = card.state();
      if (state === "saving" || (state === "unknown" && r.action === "update")) {
        // The entry is on its way (or may be saved): too late to cancel or change it here
        const msg = reminderOpen() ? (state === "saving" ? STILL_SENDING : UNKNOWN_SEND) : state === "saving" ? STILL_SAVING : UNKNOWN_SAVE;
        setReplyNote(msg);
        if (r.action !== "confirm") say(msg);
        return;
      }
      if (r.action === "update" && phaseRef.current.kind === "result" && phaseRef.current.result.kind === "customer") {
        return; // a customer card has nothing to update (the server never sends this)
      } else if (r.action === "update") {
        const p = phaseRef.current;
        const src = p.kind === "result" ? p.source : "manual";
        setHeard({ said: clean, understood: r.understood });
        setTurn((t) => t + 1);
        setPhase({ kind: "result", result: r.result, source: src });
        sayCard(r.result, `Got it, ${r.understood}. `, voiceTurn);
      } else if (r.action === "confirm") {
        // A yes counts only for the entry it answered, not for one edited in the meantime
        const changed = JSON.stringify(card.pending()) !== JSON.stringify(answered);
        if (changed || card.trySave() === "incomplete") {
          const q = card.question();
          setReplyNote(`${reminderOpen() ? "Not sent yet" : "Not saved yet"}. ${q}`);
          say(q, voiceTurn && !reminderOpen() ? listenForAnswer : undefined);
        }
      } else if (r.action === "cancel" || r.action === "undo") {
        cancelCard();
      } else if (r.action === "unclear") {
        setReplyNote(r.text);
        say(r.text); // no automatic listening after a misunderstanding: the shopkeeper taps the mic
      }
    } catch (e) {
      setReplyNote(`${e instanceof ApiError ? e.message : "Something went wrong."} ${reminderOpen() ? "Nothing was sent" : "Your entry is still waiting"}.`);
    } finally {
      replyBusyRef.current = false;
      setReplyBusy(false);
    }
  }

  inputHandler.current = (text, source) => {
    if (cardOpenRef.current && cardRef.current) void reply(text, source);
    else void process(text, source);
  };

  useEffect(() => {
    micPermissionState().then((s) => setPermDenied(s === "denied"));
  }, []);
  useEffect(() => {
    if (startTyping) inputRef.current?.focus();
  }, [startTyping]);
  useEffect(() => {
    if (phase.kind === "result" || phase.kind === "saved" || phase.kind === "manual" || phase.kind === "reminded") {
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
  // While listening for an answer, keep showing what was said until new words arrive.
  const hearingNow = listening && (!cardOpen || !transcript || !!speech.interim);

  function toggleMic() {
    if (listening) {
      speech.stop();
      return;
    }
    stopSpeaking();
    setReplyNote(null);
    // An open card or a just-saved entry stays on screen: what is said next answers or follows it.
    if (!cardOpen && phase.kind !== "saved") {
      setTranscript("");
      setPhase({ kind: "idle" });
    }
    speech.start(lang);
  }

  function submitTyped(e: FormEvent) {
    e.preventDefault();
    if (!typed.trim() || processing || replyBusy) return;
    speech.cancel();
    inputHandler.current(typed, "text");
    setTyped("");
  }

  function reset() {
    stopSpeaking();
    speech.cancel();
    setTranscript("");
    setHeard(null);
    setReplyNote(null);
    setPhase({ kind: "idle" });
  }

  const closeCard = () => (cardRef.current?.state() === "unknown" ? cancelCard() : reset());

  function handleProblem(text: string, ask: boolean) {
    speech.cancel();
    setReplyNote(null); // the card itself shows it
    const voiceTurn = phaseRef.current.kind === "result" && transcriptSource === "voice";
    say(text, ask && voiceTurn ? listenForAnswer : undefined);
  }

  function handleCustomerAdded(c: AddedCustomer) {
    speech.cancel();
    setHeard(null);
    setReplyNote(null);
    if (c.created) {
      lastAddedRef.current = c.name;
      lastRemindedRef.current = null;
    }
    setPhase({ kind: "customer_added", customer: c });
    onSaved();
    say(c.created ? `Added ${c.name} to your khata. No money was recorded.` : `${c.name} is already in your khata, so nothing was added.`);
  }

  function showReminderCard(r: ReminderCardData) {
    speech.cancel();
    setHeard(null);
    setReplyNote(null);
    setTurn((t) => t + 1);
    setPhase((p) => ({ kind: "result", result: r, source: p.kind === "result" ? p.source : "text" }));
  }

  /** A number was saved: the card now asks its real question. It was typed, so don't start listening. */
  function handleReminderUpdate(r: ReminderCardData) {
    showReminderCard(r);
    say(r.kind === "reminder" ? cardPrompt(r) : r.text);
  }

  function handleReminded(reminder: Reminder, link: string | null) {
    speech.cancel();
    setHeard(null);
    setReplyNote(null);
    if (reminder.state !== "failed") lastRemindedRef.current = reminder.customer_name;
    setPhase({ kind: "reminded", reminder, link });
    say(reminderSentence(reminder));
  }

  function handleSaved(saved: SavedInfo) {
    speech.cancel();
    setHeard(null);
    setReplyNote(null);
    if (!saved.duplicate) {
      lastSavedRef.current = saved;
      lastAddedRef.current = null;
      lastRemindedRef.current = null;
    }
    setPhase({ kind: "saved", saved });
    onSaved();
    say(saved.duplicate ? "This entry was already saved." : savedSentence(saved));
  }

  const micLabel = !speech.supported
    ? "Voice input unavailable"
    : listening
      ? cardOpen
        ? "Listening for your answer… tap to stop"
        : "Listening… tap to stop"
      : processing || replyBusy
        ? "Understanding…"
        : cardOpen
          ? "Tap to answer by voice"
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
            disabled={!speech.supported || processing || replyBusy}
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
              <span>{hearingNow ? (cardOpen ? "Hearing your answer" : "Hearing") : transcriptSource === "text" ? "You typed" : "You said"}</span>
              <span>{language.label}</span>
            </div>
            <div className={`transcript-text ${hearingNow ? "interim" : ""}`} data-testid="transcript">
              {hearingNow ? speech.interim || "…" : transcript}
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
          placeholder={cardOpen ? "Type your answer: yes, cancel, cash, UPI…" : "Or type: Ramesh took 250 on credit"}
          autoComplete="off"
          maxLength={500}
          disabled={processing || replyBusy}
        />
        <button className="btn btn-primary" type="submit" disabled={!typed.trim() || processing || replyBusy} aria-label="Send typed text">
          <Send size={18} />
        </button>
      </form>

      <div ref={resultRef} tabIndex={-1} className="result-region" aria-label="Result">
      {cardOpen && (
        <div className="convo" aria-live="polite" data-testid="conversation">
          {listening ? (
            <p className="convo-listening">
              <span className="convo-dot" aria-hidden="true" /> Listening for your answer…
            </p>
          ) : replyBusy ? (
            <p>
              <Loader2 size={15} className="spin" /> Understanding your answer…
            </p>
          ) : (
            <p className="convo-hint">{speech.supported ? "Answer by voice or typing" : "Type your answer"}: {reminderOpen() ? "“yes”, “cancel” or another customer's name." : "“yes”, “cancel”, “cash”, “UPI”, an amount or a name."}</p>
          )}
          {heard && (
            <p className="convo-heard">
              Heard “{heard.said}” → <b>{heard.understood}</b>
            </p>
          )}
        </div>
      )}
      {replyNote && (
        <div className="alert alert-muted" role="status">
          <Info size={17} /> <span>{replyNote}</span>
        </div>
      )}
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
        <ConfirmCard key={turn} handleRef={cardRef} result={phase.result as TransactionResult} source={phase.source} onSaved={handleSaved} onCancel={closeCard} onProblem={handleProblem} onAnswer={(t) => void reply(t, "text")} />
      )}
      {phase.kind === "result" && phase.result.kind === "customer" && (
        <CustomerCard key={turn} handleRef={cardRef} result={phase.result} onAdded={handleCustomerAdded} onCancel={closeCard} />
      )}
      {phase.kind === "result" && phase.result.kind === "reminder" && (
        <ReminderCard key={turn} handleRef={cardRef} result={phase.result} onUpdate={handleReminderUpdate} onSent={handleReminded} onCancel={() => cancelCard()} onProblem={handleProblem} onAnswer={(t) => void reply(t, "text")} />
      )}
      {phase.kind === "reminded" && (
        <ReminderOutcome reminder={phase.reminder} link={phase.link} onDone={reset} onRetry={() => void process(`Remind ${phase.reminder.customer_name}`, "text")} />
      )}
      {phase.kind === "result" && phase.result.kind !== "transaction" && phase.result.kind !== "customer" && phase.result.kind !== "reminder" && phase.result.kind !== "command" && (
        <AnswerCard result={phase.result} onAsk={(q) => process(q, "text")} />
      )}
      {phase.kind === "manual" && <ConfirmCard handleRef={cardRef} result={null} source="manual" onSaved={handleSaved} onCancel={closeCard} onProblem={handleProblem} />}

      {phase.kind === "customer_added" && (
        <section className="card success" aria-live="polite">
          <div className="success-icon">
            <CheckCircle2 size={32} />
          </div>
          <h2 className="success-title">{phase.customer.created ? "Customer added" : "Already in your khata"}</h2>
          <p className="success-sub">
            {phase.customer.created ? `${phase.customer.name} is in your khata with a balance of ₹0. No money was recorded.` : `${phase.customer.name} was already in your khata, so nothing was added.`}
          </p>
          <div className="actions-row" style={{ maxWidth: 420, margin: "0 auto" }}>
            <button className="btn btn-primary" onClick={reset}>
              <Mic size={17} /> Next entry
            </button>
            <button className="btn btn-ghost" onClick={() => navigate("khata", phase.customer.id)}>
              Open {phase.customer.name}'s khata
            </button>
          </div>
        </section>
      )}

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

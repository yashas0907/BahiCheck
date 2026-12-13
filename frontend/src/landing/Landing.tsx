import { useEffect, useState } from "react";
import { ArrowRight, Mic } from "lucide-react";
import { api } from "../lib/api";
import { Logo } from "../components/common";

/** The app itself. This page is separate and never reads or writes a khata. */
const APP = "/#/home";

const STEPS = [
  { name: "Speak", what: "Say it the way you would tell a helper.", shows: "“Suresh paid 900 by UPI”" },
  { name: "Interpret", what: "Fixed rules, not a chatbot, pick out the customer, the amount and how it was paid.", shows: "Suresh · repayment · ₹900 · UPI" },
  { name: "Validate", what: "The entry is checked against the balance already in your khata.", shows: "Owes ₹250. ₹900 is too much, so it asks." },
  { name: "Save", what: "Only after your yes, and only once. The balance is checked again as it saves.", shows: "₹250 received. Khata clear." },
];

const ABILITIES = [
  { say: "Ramesh took 250 on credit", does: "Adds udhaar to Ramesh’s khata" },
  { say: "Ramesh ge 250 rupees udhaar haaku", does: "The same, in everyday Kanglish" },
  { say: "Lakshmi cleared her full balance by UPI", does: "Uses her real balance, then asks for your yes" },
  { say: "How much does Ramesh owe me?", does: "Answers from the khata" },
  { say: "Who still owes me money?", does: "Lists every open balance" },
  { say: "Undo last entry", does: "Cancels it and keeps both in the history" },
];

const CHOICES = {
  "₹250": { asks: "Record ₹250 UPI repayment from Suresh?", result: "Khata clear", note: "The usual case: ₹900 was misheard, and the ledger stays right." },
  "₹900": { asks: "This leaves ₹650 as an advance. Record ₹900 UPI repayment from Suresh?", result: "₹650 in advance", note: "If Suresh really paid extra, the advance is named before you say yes." },
  Cancel: { asks: "Cancelled. Nothing was saved.", result: "Still owes ₹250", note: "Nothing is written unless you say yes." },
};
type Choice = keyof typeof CHOICES;

function Question() {
  const [choice, setChoice] = useState<Choice | null>(null);
  const picked = choice && CHOICES[choice];
  return (
    <div className="lp-page lp-question">
      <p className="lp-example">Try it. This is an example, so nothing is saved.</p>
      <p className="lp-heard">“Suresh paid 900 by UPI”</p>
      <p className="lp-asks">Suresh owes ₹250. Did Suresh pay ₹900 or ₹250?</p>
      <div className="lp-choices" role="group" aria-label="Answer the question">
        {(Object.keys(CHOICES) as Choice[]).map((c) => (
          <button key={c} className="chip num" aria-pressed={choice === c} onClick={() => setChoice(c)}>
            {c}
          </button>
        ))}
      </div>
      <div className="lp-outcome" aria-live="polite">
        {picked ? (
          <div key={choice} className="lp-written">
            <p>{picked.asks}</p>
            <p className="lp-result">
              <span>Suresh</span>
              <b className="num">{picked.result}</b>
            </p>
            <p className="lp-note">{picked.note}</p>
          </div>
        ) : (
          <p className="lp-note">Pick an answer to see what BahiCheck does next.</p>
        )}
      </div>
    </div>
  );
}

/** What this server can really do, asked from the server. Silent until it answers. */
function SendingStatus() {
  const [configured, setConfigured] = useState<boolean | null>(null);
  useEffect(() => {
    api.whatsappStatus().then(
      (s) => setConfigured(s.configured),
      () => {},
    );
  }, []);
  if (configured === null) return <p className="lp-status">Automatic sending works only on a shop’s server that has its own approved WhatsApp Business account. Otherwise you press Send in WhatsApp.</p>;
  return (
    <p className="lp-status">
      <b>{configured ? "On this server: WhatsApp Business is set up." : "On this server: automatic sending is not set up."}</b>{" "}
      {configured ? "BahiCheck sends the reminder after your yes, and shows delivered only when WhatsApp reports it." : "BahiCheck writes the reminder and opens WhatsApp with it. You press Send yourself, and BahiCheck doesn’t claim to know whether you did."}
    </p>
  );
}

const OpenApp = ({ label = "Open BahiCheck" }: { label?: string }) => (
  <a className="lp-cta" href={APP}>
    {label} <ArrowRight size={19} aria-hidden="true" />
  </a>
);

export default function Landing() {
  return (
    <div className="lp">
      <header className="lp-hero">
        <nav className="lp-nav" aria-label="Page">
          <a className="lp-brand" href="#top">
            <Logo size={34} /> BahiCheck
          </a>
          <div className="lp-links">
            <a href="#ask">Why it asks</a>
            <a href="#how">How it works</a>
            <a href="#reminders">Reminders</a>
          </div>
          <a className="lp-navcta" href={APP}>
            Open app
          </a>
        </nav>
        <div className="lp-hero-grid" id="top">
          <div className="lp-pitch">
            <h1>
              <span>BahiCheck</span> Your shop’s ledger, powered by your voice.
            </h1>
            <p>Say who took what and who paid. BahiCheck writes the khata for your kirana shop. When the money doesn’t add up, we ask.</p>
            <OpenApp />
          </div>
          <figure className="lp-page lp-khata">
            <figcaption>Example khata</figcaption>
            <div className="lp-said">
              <span className="lp-mic">
                <Mic size={17} aria-hidden="true" />
              </span>
              “Ramesh took 250 rupees worth of groceries on credit”
            </div>
            <table>
              <thead>
                <tr>
                  <th scope="col">Customer</th>
                  <th scope="col">Entry</th>
                  <th scope="col">Owes</th>
                </tr>
              </thead>
              <tbody className="num">
                <tr><td>Lakshmi</td><td>Udhaar</td><td>₹700</td></tr>
                <tr><td>Suresh</td><td>Udhaar</td><td>₹250</td></tr>
                <tr><td>Anil</td><td>Udhaar</td><td>₹150</td></tr>
                <tr className="lp-new"><td>Ramesh</td><td>₹550 + ₹250</td><td>₹800</td></tr>
              </tbody>
              <tfoot className="num">
                <tr><th scope="row" colSpan={2}>Total udhaar</th><td>₹1,900</td></tr>
              </tfoot>
            </table>
          </figure>
        </div>
      </header>

      <main>
        <section className="lp-section lp-ask" id="ask">
          <div>
            <h2>When the money doesn’t add up, we ask.</h2>
            <p>A busy counter, a noisy street, one wrong number. Suresh owes ₹250, and the khata says Suresh paid ₹900. Nobody notices until the argument weeks later.</p>
            <p>BahiCheck knows what Suresh owes. So it stops before saving and asks you which amount is right.</p>
          </div>
          <Question />
        </section>

        <section className="lp-section" id="how">
          <h2>One sentence, checked before it’s written</h2>
          <ol className="lp-steps">
            {STEPS.map((s) => (
              <li key={s.name}>
                <h3>{s.name}</h3>
                <p>{s.what}</p>
                <p className="lp-shows num">{s.shows}</p>
              </li>
            ))}
          </ol>
        </section>

        <section className="lp-band">
          <div className="lp-section lp-abilities">
            <div>
              <h2>Things you can say today</h2>
              <p>No microphone, or too noisy? Type the same sentences, or fill in the form.</p>
            </div>
            <dl>
              {ABILITIES.map((a) => (
                <div key={a.say}>
                  <dt>“{a.say}”</dt>
                  <dd>{a.does}</dd>
                </div>
              ))}
            </dl>
          </div>
        </section>

        <section className="lp-section lp-safety">
          <h2>Built so a mistake can’t slip in quietly</h2>
          <ul>
            <li><b>An advance is never assumed.</b> Extra money is recorded as an advance only after you confirm that exact amount.</li>
            <li><b>Old balances can’t be used.</b> If the khata changed while a card was open, it shows the new balance and asks again.</li>
            <li><b>Two taps, one entry.</b> A repeated yes or a lost connection doesn’t save the same card twice.</li>
            <li><b>Nothing is rubbed out.</b> Undo adds a cancelling entry, so the history always shows what happened.</li>
          </ul>
        </section>

        <section className="lp-section lp-remind" id="reminders">
          <div>
            <h2>A polite reminder, with the right amount</h2>
            <p>Say “Send Ramesh a WhatsApp reminder”. BahiCheck looks up the balance and the saved number, then shows you the exact message. It goes nowhere without your yes, and only to a customer you’ve recorded as agreeing.</p>
            <p>Reminders are kept apart from the ledger. Sending one never changes what anyone owes.</p>
            <SendingStatus />
          </div>
          <figure className="lp-chat">
            <figcaption>Example reminder to Ramesh</figcaption>
            <blockquote>Namaste Ramesh ji! Your pending balance at our shop is ₹550. Kindly let us know when you can make the payment. Thank you!</blockquote>
            <p className="lp-asks">Ramesh owes ₹550. Shall I send this reminder?</p>
          </figure>
        </section>

        <section className="lp-close">
          <h2>Open the khata and say something.</h2>
          <OpenApp />
        </section>
      </main>

      <footer className="lp-foot">
        <p>BahiCheck is a hackathon prototype. It has no login yet, and it records UPI payments you tell it about without checking them with a bank.</p>
        <p>Your browser’s speech service turns voice into text. BahiCheck receives only the text. Names and amounts on this page are examples.</p>
      </footer>
    </div>
  );
}

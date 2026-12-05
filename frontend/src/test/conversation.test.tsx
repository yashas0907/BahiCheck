import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import Assistant from "../views/Assistant";
import { FakeRecognition, installRecognition } from "./fakeRecognition";

// Phase 2: answering the open confirmation card by voice (and by typing).

const base = {
  type: "repayment", method: null, amount_paise: 20000, customer_name: "Suresh", description: null,
  occurred_at: null, customer_id: 3, is_new_customer: false, similar_customers: [],
  current_balance_paise: null, new_balance_paise: null, warnings: [], possible_duplicate: null,
};
const NEEDS_METHOD = {
  kind: "transaction", status: "needs_clarification", transcript: "Suresh paid 200 rupees",
  draft: base, missing: ["method"], amount_candidates: [], name_candidates: [],
  question: "Was it paid by cash or UPI?", notes: [],
};
const READY_UPI = {
  ...NEEDS_METHOD, status: "ready", missing: [], question: "",
  draft: { ...base, method: "upi", current_balance_paise: 45000, new_balance_paise: 25000 },
};
const READY_CREDIT = {
  kind: "transaction", status: "ready", transcript: "Ramesh took 250 rupees on credit",
  draft: { ...base, type: "credit", method: "credit", amount_paise: 25000, customer_name: "Ramesh", customer_id: 1, current_balance_paise: 55000, new_balance_paise: 80000 },
  missing: [], amount_candidates: [], name_candidates: [], question: "", notes: [],
};
const savedTxn = { id: 42, type: "repayment", method: "upi", amount_paise: 20000, customer_id: 3, customer_name: "Suresh", description: null, source: "voice", occurred_at: new Date().toISOString(), created_at: new Date().toISOString(), is_sample: false, is_reversal: false, reverses_id: null, void_reason: null, voided: false, voided_by: null };
const SAVE = () => ({ status: 201, json: { transaction: savedTxn, duplicate: false, customer_balance_paise: 25000 } });

/** Routes are matched by prefix in the order given: list specific paths first. */
function mockFetch(routes: Record<string, any>) {
  const calls: { url: string; body: any }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input: any, init?: any) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(init.body) : null;
    calls.push({ url, body });
    const key = Object.keys(routes).find((k) => url.startsWith(k));
    const value = key ? routes[key] : { status: 404, json: { error: "nf" } };
    const res = typeof value === "function" ? value(body) : { status: 200, json: value };
    return new Response(JSON.stringify(res.json), { status: res.status ?? 200, headers: { "Content-Type": "application/json" } });
  });
  return calls;
}
const urls = (calls: { url: string; body: any }[], u: string) => calls.filter((c) => c.url === u);

/** Speak into the CURRENT recognition session and end it, as Chrome does after a pause. */
function say(text: string) {
  act(() => FakeRecognition.last!.speak(text));
  act(() => FakeRecognition.last!.stop());
}

/** Wait for BahiCheck to start listening for an answer on its own (a new recognition session). */
async function waitForAutoListen(previous: FakeRecognition | null) {
  await waitFor(() => expect(FakeRecognition.last).not.toBe(previous));
  await waitFor(() => expect(screen.getByText("Listening for your answer…")).toBeInTheDocument());
}

async function startVoiceCard(sentence: string) {
  await userEvent.click(screen.getByTestId("mic"));
  const first = FakeRecognition.last;
  say(sentence);
  return first;
}

describe("voice conversation", () => {
  it("cash/UPI clarification answered by voice, then spoken confirmation saves once", async () => {
    installRecognition();
    const calls = mockFetch({
      "/api/interpret/reply": (b: any) => (b.text === "UPI"
        ? { json: { kind: "reply", action: "update", understood: "paid by UPI", result: READY_UPI } }
        : { json: { kind: "reply", action: "confirm" } }),
      "/api/interpret": NEEDS_METHOD,
      "/api/transactions": SAVE,
    });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    const first = await startVoiceCard("Suresh paid 200 rupees");
    expect(await screen.findByText("Was it paid by cash or UPI?")).toBeInTheDocument();

    await waitForAutoListen(first);
    const second = FakeRecognition.last;
    say("UPI");
    expect(await screen.findByText("paid by UPI")).toBeInTheDocument(); // "Heard “UPI” → paid by UPI"
    expect(screen.getByText(/Record ₹200 UPI repayment from Suresh\?/)).toBeInTheDocument();
    // the answer went to the open card, not to a new interpretation
    expect(urls(calls, "/api/interpret")).toHaveLength(1);
    const reply = urls(calls, "/api/interpret/reply")[0].body;
    expect(reply.text).toBe("UPI");
    expect(reply.pending).toMatchObject({ type: "repayment", amount_paise: 20000, customer_name: "Suresh", missing: ["method"], transcript: "Suresh paid 200 rupees" });
    expect(urls(calls, "/api/transactions")).toHaveLength(0); // nothing saved before confirmation

    await waitForAutoListen(second);
    say("haudu");
    expect(await screen.findByText("Saved to khata")).toBeInTheDocument();
    const saves = urls(calls, "/api/transactions");
    expect(saves).toHaveLength(1);
    expect(saves[0].body).toMatchObject({ type: "repayment", method: "upi", amount_paise: 20000, customer_name: "Suresh", source: "voice" });
  });

  it("spoken cancellation discards the card without saving", async () => {
    installRecognition();
    const calls = mockFetch({
      "/api/interpret/reply": { kind: "reply", action: "cancel" },
      "/api/interpret": READY_CREDIT,
    });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    const first = await startVoiceCard("Ramesh took 250 rupees on credit");
    expect(await screen.findByText("Add ₹250 to Ramesh's outstanding balance?")).toBeInTheDocument();
    await waitForAutoListen(first);
    say("beda");
    expect(await screen.findByText("Cancelled. Nothing was saved.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /confirm & save/i })).not.toBeInTheDocument();
    expect(urls(calls, "/api/transactions")).toHaveLength(0);
  });

  it("customer clarification answered by typing (typed fallback uses the same path)", async () => {
    const NEEDS_CUSTOMER = {
      ...READY_CREDIT, status: "needs_clarification", transcript: "Ramesh Kumar took 100 rupees on credit",
      draft: { ...READY_CREDIT.draft, amount_paise: 10000, customer_name: null },
      missing: ["customer"], name_candidates: ["Ramesh", "Ramesh Kumar"], question: "Which customer — Ramesh or Ramesh Kumar?",
    };
    const READY = { ...READY_CREDIT, draft: { ...READY_CREDIT.draft, amount_paise: 10000, customer_name: "Ramesh Kumar", is_new_customer: true } };
    const calls = mockFetch({
      "/api/interpret/reply": { kind: "reply", action: "update", understood: "customer Ramesh Kumar", result: READY },
      "/api/interpret": NEEDS_CUSTOMER,
    });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    const box = screen.getByLabelText(/type an entry or question/i);
    await userEvent.type(box, "Ramesh Kumar took 100 rupees on credit{enter}");
    expect(await screen.findByText("Which customer — Ramesh or Ramesh Kumar?")).toBeInTheDocument();
    expect(box).toHaveAttribute("placeholder", expect.stringMatching(/Type your answer/));
    await userEvent.type(box, "Ramesh Kumar{enter}");
    expect(await screen.findByText("Add new customer Ramesh Kumar and record ₹100 udhaar?")).toBeInTheDocument();
    expect(urls(calls, "/api/interpret")).toHaveLength(1);
    expect(urls(calls, "/api/interpret/reply")[0].body.pending.name_candidates).toEqual(["Ramesh", "Ramesh Kumar"]);
    expect(urls(calls, "/api/transactions")).toHaveLength(0);
  });

  it("amount clarification answered by voice", async () => {
    installRecognition();
    const NEEDS_AMOUNT = { ...READY_CREDIT, status: "needs_clarification", draft: { ...READY_CREDIT.draft, amount_paise: null }, missing: ["amount"], question: "I couldn't catch the amount. How many rupees?" };
    const calls = mockFetch({
      "/api/interpret/reply": { kind: "reply", action: "update", understood: "₹500", result: { ...READY_CREDIT, draft: { ...READY_CREDIT.draft, amount_paise: 50000 } } },
      "/api/interpret": NEEDS_AMOUNT,
    });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    const first = await startVoiceCard("Ramesh took groceries on credit");
    expect(await screen.findByText(/How many rupees\?/)).toBeInTheDocument();
    await waitForAutoListen(first);
    say("ainooru");
    expect(await screen.findByText("Add ₹500 to Ramesh's outstanding balance?")).toBeInTheDocument();
    expect(urls(calls, "/api/interpret/reply")[0].body.pending.missing).toEqual(["amount"]);
  });

  it("an unexpected answer keeps the card and does not start listening again on its own", async () => {
    installRecognition();
    const calls = mockFetch({
      "/api/interpret/reply": { kind: "reply", action: "unclear", text: "Sorry, I didn't understand that answer. Was it paid by cash or UPI?" },
      "/api/interpret": NEEDS_METHOD,
    });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    const first = await startVoiceCard("Suresh paid 200 rupees");
    await waitForAutoListen(first);
    say("banana");
    expect(await screen.findByText(/didn't understand that answer/)).toBeInTheDocument();
    const after = FakeRecognition.last;
    await new Promise((r) => setTimeout(r, 30));
    expect(FakeRecognition.last).toBe(after); // no automatic re-listen loop
    expect(screen.getByText("Tap to answer by voice")).toBeInTheDocument();
    expect(screen.getByText("Cash or UPI?")).toBeInTheDocument(); // the card is still there
    expect(urls(calls, "/api/transactions")).toHaveLength(0);
  });

  it("a whole new entry spoken during a follow-up is sent as an answer, never as a new transaction", async () => {
    installRecognition();
    const calls = mockFetch({
      "/api/interpret/reply": { kind: "reply", action: "unclear", text: "That sounds like a different entry. Say “cancel” first if you want to start a new one. Was it paid by cash or UPI?" },
      "/api/interpret": NEEDS_METHOD,
    });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    const first = await startVoiceCard("Suresh paid 200 rupees");
    await waitForAutoListen(first);
    say("Ramesh took 900 rupees on credit");
    expect(await screen.findByText(/sounds like a different entry/)).toBeInTheDocument();
    expect(urls(calls, "/api/interpret")).toHaveLength(1);
    expect(urls(calls, "/api/interpret/reply")).toHaveLength(1);
    expect(screen.getByTestId("transcript")).toHaveTextContent("Ramesh took 900 rupees on credit");
    expect(urls(calls, "/api/transactions")).toHaveLength(0);
  });

  it("a repeated “yes” after saving never saves twice", async () => {
    installRecognition();
    const calls = mockFetch({
      "/api/interpret/reply": { kind: "reply", action: "confirm" },
      "/api/interpret": (b: any) => ({ json: b.text === "yes" ? { kind: "command", command: "confirm", text: "There is nothing waiting to be confirmed.", transcript: "yes" } : { ...READY_UPI, transcript: b.text } }),
      "/api/transactions": SAVE,
    });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    const first = await startVoiceCard("Suresh paid 200 rupees by UPI");
    await waitForAutoListen(first);
    say("yes");
    expect(await screen.findByText("Saved to khata")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("mic"));
    say("yes");
    expect(await screen.findByText("That entry is already saved.")).toBeInTheDocument();
    expect(screen.getByText("Saved to khata")).toBeInTheDocument();
    expect(urls(calls, "/api/transactions")).toHaveLength(1);
  });

  it("cancel button while BahiCheck is listening for an answer stops listening and saves nothing", async () => {
    installRecognition();
    const calls = mockFetch({ "/api/interpret": NEEDS_METHOD });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    const first = await startVoiceCard("Suresh paid 200 rupees");
    await waitForAutoListen(first);
    await userEvent.click(screen.getByRole("button", { name: /^cancel$/i }));
    expect(screen.queryByText("Listening for your answer…")).not.toBeInTheDocument();
    expect(screen.getByText("Tap and speak")).toBeInTheDocument();
    expect(urls(calls, "/api/transactions")).toHaveLength(0);
  });

  it("speech-recognition failure during a follow-up keeps the pending card", async () => {
    installRecognition();
    const calls = mockFetch({ "/api/interpret": NEEDS_METHOD });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    const first = await startVoiceCard("Suresh paid 200 rupees");
    await waitForAutoListen(first);
    act(() => FakeRecognition.last!.fail("no-speech"));
    expect(await screen.findByText(/didn't hear anything/i)).toBeInTheDocument();
    expect(screen.getByText("Cash or UPI?")).toBeInTheDocument();
    expect(screen.getByTestId("transcript")).toHaveTextContent("Suresh paid 200 rupees");
    expect(urls(calls, "/api/interpret/reply")).toHaveLength(0);
    expect(urls(calls, "/api/transactions")).toHaveLength(0);
  });

  it("“undo last entry” by voice cancels the entry saved in this session", async () => {
    installRecognition();
    const calls = mockFetch({
      "/api/interpret/reply": { kind: "reply", action: "confirm" },
      "/api/interpret": (b: any) => ({ json: b.text === "undo last entry" ? { kind: "command", command: "undo", text: "Undo the last entry.", transcript: b.text } : READY_UPI }),
      "/api/transactions/42/void": { transaction: { ...savedTxn, voided: true }, customer_balance_paise: 45000 },
      "/api/transactions": SAVE,
    });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    const first = await startVoiceCard("Suresh paid 200 rupees by UPI");
    await waitForAutoListen(first);
    say("yes");
    expect(await screen.findByText("Saved to khata")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("mic"));
    say("undo last entry");
    expect(await screen.findByText("Entry cancelled")).toBeInTheDocument();
    expect(urls(calls, "/api/transactions/42/void")).toHaveLength(1);
  });

  it("“undo” with nothing saved in this session changes nothing", async () => {
    const calls = mockFetch({ "/api/interpret": { kind: "command", command: "undo", text: "Undo the last entry.", transcript: "undo" } });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.type(screen.getByLabelText(/type an entry or question/i), "undo{enter}");
    expect(await screen.findByText(/Undo only cancels the last entry saved on this screen, and there is none/)).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("/void"))).toBe(false);
  });

  it("“yes” with no card waiting saves nothing", async () => {
    const calls = mockFetch({ "/api/interpret": { kind: "command", command: "confirm", text: "There is nothing waiting to be confirmed. Say an entry, like “Ramesh took 250 rupees on credit”.", transcript: "yes" } });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.type(screen.getByLabelText(/type an entry or question/i), "yes{enter}");
    expect(await screen.findByText(/nothing waiting to be confirmed/)).toBeInTheDocument();
    expect(urls(calls, "/api/transactions")).toHaveLength(0);
  });

  it("a typed entry does not open the microphone by itself", async () => {
    installRecognition();
    mockFetch({ "/api/interpret": NEEDS_METHOD });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.type(screen.getByLabelText(/type an entry or question/i), "Suresh paid 200 rupees{enter}");
    expect(await screen.findByText("Was it paid by cash or UPI?")).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 30));
    expect(FakeRecognition.last).toBeNull();
  });
});

describe("what BahiCheck says before asking to save", () => {
  function installSpeech() {
    const spoken: string[] = [];
    (window as any).SpeechSynthesisUtterance = class {
      text: string; lang = ""; rate = 1; voice = null;
      onstart: any = null; onend: any = null; onerror: any = null;
      constructor(t: string) { this.text = t; }
    };
    (window as any).speechSynthesis = { speak: (u: any) => spoken.push(u.text), cancel: () => {}, getVoices: () => [] };
    return spoken;
  }
  const cleanup = () => { delete (window as any).speechSynthesis; delete (window as any).SpeechSynthesisUtterance; };

  it("names a new customer, so a misheard name is caught by ear", async () => {
    const spoken = installSpeech();
    installRecognition();
    const NEW = { ...READY_CREDIT, draft: { ...READY_CREDIT.draft, customer_name: "Rmesh", customer_id: null, is_new_customer: true, amount_paise: 30000 } };
    mockFetch({ "/api/interpret": NEW });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await startVoiceCard("Rmesh took 300 on credit");
    await waitFor(() => expect(spoken.at(-1)).toBe("Add new customer Rmesh and record 300 rupees udhaar?"));
    cleanup();
  });

  it("says an older date with its weekday, and never claims a date for today's entry", async () => {
    const spoken = installSpeech();
    installRecognition();
    const old = new Date(Date.now() - 3 * 86_400_000);
    const day = new Intl.DateTimeFormat("en-IN", { weekday: "long", day: "numeric", month: "long", timeZone: "Asia/Kolkata" }).format(old);
    mockFetch({ "/api/interpret": { ...READY_CREDIT, draft: { ...READY_CREDIT.draft, occurred_at: old.toISOString() } } });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await startVoiceCard("Ramesh took 250 on credit three days ago");
    await waitFor(() => expect(spoken.at(-1)).toBe(`Dated ${day}. Add 250 rupees to Ramesh's outstanding balance?`));
    cleanup();
  });

  it("an unclear date is asked about, not dated today", async () => {
    const spoken = installSpeech();
    installRecognition();
    const NEEDS_DATE = { ...READY_CREDIT, status: "needs_clarification", missing: ["date"],
      question: "Which day was this? Say today, yesterday, or a date like 3 December." };
    const calls = mockFetch({ "/api/interpret": NEEDS_DATE });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await startVoiceCard("Ramesh took 250 on credit last week");
    await waitFor(() => expect(spoken.at(-1)).toContain("Which day was this?"));
    expect(screen.getByTestId("entry-date")).toHaveTextContent("Date needed");
    expect(screen.getByRole("button", { name: /confirm & save/i })).toBeDisabled();
    expect(urls(calls, "/api/transactions")).toHaveLength(0);
    cleanup();
  });

  it("says 'Dated yesterday' only for an entry dated yesterday", async () => {
    const spoken = installSpeech();
    installRecognition();
    const y = new Date(Date.now() - 86_400_000).toISOString();
    mockFetch({ "/api/interpret": { ...READY_CREDIT, draft: { ...READY_CREDIT.draft, occurred_at: y } } });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await startVoiceCard("Ramesh took 250 on credit yesterday");
    await waitFor(() => expect(spoken.at(-1)).toBe("Dated yesterday. Add 250 rupees to Ramesh's outstanding balance?"));
    cleanup();
  });
});

describe("adding a customer by voice", () => {
  const CUSTOMER = {
    kind: "customer", status: "ready", customer_name: "Ravi", similar_customers: [], notes: [],
    question: "Add Ravi as a new customer? No money will be recorded.", transcript: "Add a new customer named Ravi",
  };
  const CREATED = () => ({ status: 201, json: { customer: { id: 9, name: "Ravi", is_sample: false } } });

  it("asks first, adds exactly one customer on a spoken yes, and records no money", async () => {
    installRecognition();
    const calls = mockFetch({
      "/api/interpret/reply": { kind: "reply", action: "confirm" },
      "/api/interpret": CUSTOMER,
      "/api/customers": CREATED,
    });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    const first = await startVoiceCard("Add a new customer named Ravi");
    expect(await screen.findByText("Add Ravi as a new customer? No money will be recorded.")).toBeInTheDocument();
    expect(urls(calls, "/api/customers")).toHaveLength(0); // nothing before the yes
    await waitForAutoListen(first);
    say("yes");
    expect(await screen.findByText("Customer added")).toBeInTheDocument();
    expect(urls(calls, "/api/customers")).toHaveLength(1);
    expect(urls(calls, "/api/customers")[0].body).toEqual({ name: "Ravi", confirm_different: false });
    expect(urls(calls, "/api/interpret/reply")[0].body.pending).toMatchObject({ kind: "customer", customer_name: "Ravi" });
    expect(calls.some((c) => c.url.startsWith("/api/transactions"))).toBe(false);
  });

  it("a repeated yes or an undo afterwards changes nothing", async () => {
    installRecognition();
    const calls = mockFetch({
      "/api/interpret": (b: any) => ({ json: b.text === "Add a new customer named Ravi" ? CUSTOMER : { kind: "command", command: b.text === "yes" ? "confirm" : "undo", text: "", transcript: b.text } }),
      "/api/customers": CREATED,
    });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    const box = screen.getByRole("textbox", { name: /type an entry/i });
    await userEvent.type(box, "Add a new customer named Ravi{enter}");
    await userEvent.click(await screen.findByRole("button", { name: "Add Ravi" }));
    expect(await screen.findByText("Customer added")).toBeInTheDocument();
    await userEvent.type(box, "yes{enter}");
    expect(await screen.findByText("Ravi is already in your khata. Nothing more was added.")).toBeInTheDocument();
    await userEvent.type(box, "undo{enter}");
    expect(await screen.findByText(/Ravi was added as a customer with no entries, so no money changed/)).toBeInTheDocument();
    expect(urls(calls, "/api/customers")).toHaveLength(1);
    expect(calls.some((c) => c.url.includes("/void"))).toBe(false); // never cancels an older entry instead
  });

  it("cancel adds nothing", async () => {
    installRecognition();
    const calls = mockFetch({ "/api/interpret/reply": { kind: "reply", action: "cancel" }, "/api/interpret": CUSTOMER });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    const box = screen.getByRole("textbox", { name: /type an entry/i });
    await userEvent.type(box, "Add a new customer named Ravi{enter}");
    await screen.findByRole("button", { name: "Add Ravi" });
    await userEvent.type(box, "beda{enter}");
    expect(await screen.findByText("Cancelled. Nothing was saved.")).toBeInTheDocument();
    expect(urls(calls, "/api/customers")).toHaveLength(0);
  });

  it("an already-existing name is reported, not duplicated", async () => {
    installRecognition();
    mockFetch({
      "/api/interpret": CUSTOMER,
      "/api/customers": () => ({ status: 409, json: { error: "customer_exists", message: "Ravi is already in your khata.", customer: { id: 4, name: "Ravi", is_sample: false } } }),
    });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.type(screen.getByRole("textbox", { name: /type an entry/i }), "Add a new customer named Ravi{enter}");
    await userEvent.click(await screen.findByRole("button", { name: "Add Ravi" }));
    expect(await screen.findByText("Already in your khata")).toBeInTheDocument();
  });
});

describe("the same person in another script", () => {
  it("adding ರವಿ when Ravi exists: the card warns, and only that confirmed card says 'different person'", async () => {
    installRecognition();
    const SIMILAR = {
      kind: "customer", status: "ready", customer_name: "ರವಿ", similar_customers: [{ id: 4, name: "Ravi", is_sample: false }],
      notes: ["You already have Ravi. Add ರವಿ only if this is a different person."],
      question: "You already have Ravi. Add ರವಿ as a different customer?", transcript: "add new customer ರವಿ",
    };
    const calls = mockFetch({ "/api/interpret": SIMILAR, "/api/customers": () => ({ status: 201, json: { customer: { id: 9, name: "ರವಿ", is_sample: false } } }) });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.type(screen.getByRole("textbox", { name: /type an entry/i }), "add new customer ರವಿ{enter}");
    expect(await screen.findByText("You already have Ravi. Add ರವಿ as a different customer?")).toBeInTheDocument();
    expect(urls(calls, "/api/customers")).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Add ರವಿ" }));
    await screen.findByText("Customer added");
    expect(urls(calls, "/api/customers")[0].body).toEqual({ name: "ರವಿ", confirm_different: true });
  });

  it("a new look-alike customer in an entry is saved only with the warning shown", async () => {
    installRecognition();
    const draft = { ...READY_CREDIT.draft, customer_name: "Laxmi", customer_id: null, is_new_customer: true,
      similar_customers: [{ id: 2, name: "Lakshmi", is_sample: false }], current_balance_paise: 0, new_balance_paise: 25000 };
    const calls = mockFetch({ "/api/interpret": { ...READY_CREDIT, draft }, "/api/transactions/preview": draft, "/api/transactions": SAVE });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.type(screen.getByRole("textbox", { name: /type an entry/i }), "Laxmi took 250 on credit{enter}");
    expect(await screen.findByText(/Did you mean/)).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: /confirm & save/i }));
    await waitFor(() => expect(urls(calls, "/api/transactions")).toHaveLength(1));
    expect(urls(calls, "/api/transactions")[0].body).toMatchObject({ allow_new_customer: true, confirm_different_customer: true });
  });

  it("an ordinary entry never sends the 'different person' flag", async () => {
    installRecognition();
    const calls = mockFetch({ "/api/interpret": READY_CREDIT, "/api/transactions/preview": READY_CREDIT.draft, "/api/transactions": SAVE });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.type(screen.getByRole("textbox", { name: /type an entry/i }), "Ramesh took 250 on credit{enter}");
    await userEvent.click(await screen.findByRole("button", { name: /confirm & save/i }));
    await waitFor(() => expect(urls(calls, "/api/transactions")).toHaveLength(1));
    expect(urls(calls, "/api/transactions")[0].body).toMatchObject({ allow_new_customer: false, confirm_different_customer: false });
  });
});

describe("spoken checks before a payment is saved", () => {
  it("says when a repayment leaves an advance, and names a look-alike customer", async () => {
    const spoken: string[] = [];
    (window as any).SpeechSynthesisUtterance = class { text: string; lang = ""; rate = 1; voice = null; onstart: any = null; onend: any = null; onerror: any = null; constructor(t: string) { this.text = t; } };
    (window as any).speechSynthesis = { speak: (u: any) => spoken.push(u.text), cancel: () => {}, getVoices: () => [] };
    installRecognition();
    const ADV = { ...READY_UPI, draft: { ...READY_UPI.draft, amount_paise: 50000, current_balance_paise: 25000, new_balance_paise: -25000 } };
    const LOOK = { ...READY_CREDIT, draft: { ...READY_CREDIT.draft, customer_name: "Laxmi", is_new_customer: true, similar_customers: [{ id: 2, name: "Lakshmi" }], amount_paise: 10000 } };
    mockFetch({ "/api/interpret": (b: any) => ({ json: b.text.startsWith("Suresh") ? ADV : LOOK }) });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await startVoiceCard("Suresh paid 500 by UPI");
    await waitFor(() => expect(spoken.at(-1)).toBe("This leaves 250 rupees as an advance. Record 500 rupees UPI repayment from Suresh?"));
    await userEvent.click(screen.getByRole("button", { name: /cancel/i }));
    await startVoiceCard("Laxmi took 100 on credit");
    await waitFor(() => expect(spoken.at(-1)).toBe("You already have Lakshmi. Add new customer Laxmi and record 100 rupees udhaar?"));
    delete (window as any).speechSynthesis;
    delete (window as any).SpeechSynthesisUtterance;
  });
});

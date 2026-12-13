import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import Assistant from "../views/Assistant";

// The card never confirms something that was not on it, and never claims more than it knows.

const draft = {
  type: "repayment", method: "upi", amount_paise: 20000, customer_name: "Suresh", description: null,
  occurred_at: null, customer_id: 3, is_new_customer: false, similar_customers: [],
  current_balance_paise: 25000, new_balance_paise: 5000, warnings: [], possible_duplicate: null,
};
const READY = {
  kind: "transaction", status: "ready", transcript: "Suresh paid 200 by UPI", draft,
  missing: [], amount_candidates: [], name_candidates: [], question: "", notes: [],
};
const ADVANCE = { ...READY, draft: { ...draft, amount_paise: 90000, new_balance_paise: -65000 } };
const txn = { id: 42, type: "repayment", method: "upi", amount_paise: 20000, customer_id: 3, customer_name: "Suresh", description: null, source: "text", occurred_at: new Date().toISOString(), created_at: new Date().toISOString(), is_sample: false, is_reversal: false, reverses_id: null, void_reason: null, voided: false, voided_by: null };
const SAVED = { status: 201, json: { transaction: txn, duplicate: false, customer_balance_paise: 5000 } };
const changedTo = (balance: number) => ({ status: 409, json: { error: "balance_changed", message: "changed", customer_name: "Suresh", balance_paise: balance } });

type Reply = { status?: number; json: any };
/** A route is a value, or a function that may throw (no connection) or return a promise (slow). */
function mockFetch(routes: Record<string, any>) {
  const calls: { url: string; body: any }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input: any, init?: any) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(init.body) : null;
    calls.push({ url, body });
    const key = Object.keys(routes).find((k) => url.startsWith(k));
    const value = key ? routes[key] : { status: 404, json: { error: "nf" } };
    const res: Reply = typeof value === "function" ? await value(body) : value.json ? value : { json: value };
    return new Response(JSON.stringify(res.json), { status: res.status ?? 200, headers: { "Content-Type": "application/json" } });
  });
  return { calls, saves: () => calls.filter((c) => c.url === "/api/transactions").map((c) => c.body) };
}
/** The server's preview for Suresh, who owes ₹250 unless told otherwise. */
const preview = (balance = 25000) => (b: any) => ({ json: { ...draft, ...b, current_balance_paise: balance, new_balance_paise: balance - b.amount_paise } });

const box = () => screen.getByLabelText(/type an entry or question/i);
async function open(text = "Suresh paid 200 by UPI") {
  render(<Assistant onSaved={() => {}} notify={() => {}} />);
  await userEvent.type(box(), `${text}{enter}`);
  await screen.findByRole("button", { name: /^edit$/i });
}
const saveButton = () => screen.getByRole("button", { name: /save$/i });

describe("advance confirmation", () => {
  it("names the advance, and confirms exactly that customer, amount and request", async () => {
    const { saves } = mockFetch({ "/api/interpret": ADVANCE, "/api/transactions": SAVED });
    await open("Suresh paid 900 by UPI");
    expect(screen.getByText("This leaves ₹650 as an advance. Record ₹900 UPI repayment from Suresh?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Confirm ₹650 advance & save" }));
    await screen.findByText("Saved to khata");
    const [b] = saves();
    expect(b.expected_balance_paise).toBe(25000);
    expect(b.advance_confirmation).toEqual({ customer_name: "Suresh", amount_paise: 90000, advance_paise: 65000, client_request_id: b.client_request_id });
  });

  it("an ordinary repayment sends the balance it showed and no advance", async () => {
    const { saves } = mockFetch({ "/api/interpret": READY, "/api/transactions": SAVED });
    await open();
    await userEvent.click(saveButton());
    await screen.findByText("Saved to khata");
    expect(saves()[0]).toMatchObject({ expected_balance_paise: 25000 });
    expect(saves()[0]).not.toHaveProperty("advance_confirmation");
  });

  it.each([["Amount", "950"], [/^Customer/, "Anil"]])("editing the %s drops the confirmation at once: nothing can be saved until it is checked again", async (field, value) => {
    const { saves } = mockFetch({ "/api/interpret": ADVANCE, "/api/transactions/preview": () => new Promise(() => {}), "/api/transactions": SAVED });
    await open("Suresh paid 900 by UPI");
    await userEvent.click(screen.getByRole("button", { name: /^edit$/i }));
    await userEvent.clear(screen.getByLabelText(field));
    await userEvent.type(screen.getByLabelText(field), value);
    expect(saveButton()).toBeDisabled();
    await userEvent.click(saveButton());
    expect(saves()).toHaveLength(0);
  });

  it("manual entry follows the same rule", async () => {
    const { saves } = mockFetch({ "/api/transactions/preview": preview(), "/api/transactions": SAVED });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: /manual|form/i }));
    await userEvent.click(screen.getByRole("button", { name: "Repayment" }));
    await userEvent.type(screen.getByLabelText("Amount"), "900");
    await userEvent.type(screen.getByLabelText(/^Customer/), "Suresh");
    await userEvent.click(screen.getByRole("button", { name: "Cash" }));
    expect(await screen.findByText(/This leaves ₹650 as an advance\./)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Confirm ₹650 advance & save" }));
    await screen.findByText("Saved to khata");
    expect(saves()[0]).toMatchObject({ source: "manual", amount_paise: 90000, expected_balance_paise: 25000, advance_confirmation: { advance_paise: 65000 } });
  });

  it("a possible repeat does not hide the advance", async () => {
    mockFetch({ "/api/interpret": { ...ADVANCE, draft: { ...ADVANCE.draft, possible_duplicate: { id: 4, minutes_ago: 1 } } } });
    await open("Suresh paid 900 by UPI");
    expect(screen.getByText(/This leaves ₹650 as an advance\. This looks like a repeat/)).toBeInTheDocument();
  });
});

describe("the balance changed while the card was open", () => {
  it("drops the old amount, asks again with the real balance, then saves the new entry", async () => {
    let n = 0;
    const { saves } = mockFetch({ "/api/interpret": READY, "/api/transactions/preview": preview(10000), "/api/transactions": () => (n++ ? SAVED : changedTo(10000)) });
    await open();
    await userEvent.click(saveButton());
    expect(await screen.findByText("Suresh's balance has changed: Suresh now owes ₹100. Nothing was saved. How much did Suresh pay?")).toBeInTheDocument();
    expect(screen.getByText("Amount needed")).toBeInTheDocument();
    expect(saveButton()).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "₹100" }));
    await waitFor(() => expect(saveButton()).toBeEnabled());
    await userEvent.click(saveButton());
    await screen.findByText("Saved to khata");
    expect(saves()[1]).toMatchObject({ amount_paise: 10000, expected_balance_paise: 10000 });
    expect(saves()[1].client_request_id).not.toBe(saves()[0].client_request_id);
  });

  it("offers no amount when nothing is owed any more", async () => {
    mockFetch({ "/api/interpret": READY, "/api/transactions": changedTo(0) });
    await open();
    await userEvent.click(saveButton());
    expect(await screen.findByText(/Suresh now owes nothing\. Nothing was saved\./)).toBeInTheDocument();
    expect(screen.queryByText("Saved to khata")).not.toBeInTheDocument();
  });
});

describe("cancelling and lost replies", () => {
  it("cancel during a save waits for the real result instead of claiming nothing was saved", async () => {
    let finish!: (r: Reply) => void;
    const { saves } = mockFetch({
      "/api/interpret/reply": { kind: "reply", action: "cancel" }, "/api/interpret": READY,
      "/api/transactions": () => new Promise<Reply>((r) => (finish = r)),
    });
    await open();
    await userEvent.click(saveButton());
    expect(screen.getByRole("button", { name: /cancel/i })).toBeDisabled();
    await userEvent.type(box(), "cancel{enter}");
    expect(await screen.findByText(/Already saving this entry/)).toBeInTheDocument();
    expect(screen.queryByText(/Nothing was saved/)).not.toBeInTheDocument();
    await act(async () => finish(SAVED));
    expect(await screen.findByText("Saved to khata")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /undo/i })).toBeEnabled();
    expect(saves()).toHaveLength(1);
  });

  it("no answer to a save: says so, locks the entry, and retries the same request", async () => {
    let n = 0;
    const { saves } = mockFetch({
      "/api/interpret": READY,
      "/api/transactions": () => { if (!n++) throw new TypeError("network"); return { status: 200, json: { ...SAVED.json, duplicate: true } }; },
    });
    await open();
    await userEvent.click(saveButton());
    expect(await screen.findByText(/couldn't confirm whether this was saved/)).toBeInTheDocument();
    expect(screen.queryByText(/nothing was (saved|recorded)/i)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^edit$/i })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Check & save" }));
    expect(await screen.findByText("Saved to khata")).toBeInTheDocument(); // it was this entry all along
    expect(saves()[1].client_request_id).toBe(saves()[0].client_request_id);
  });

  it("cancelling after a lost reply does not claim that nothing was saved", async () => {
    mockFetch({ "/api/interpret": READY, "/api/transactions": () => { throw new TypeError("network"); } });
    await open();
    await userEvent.click(saveButton());
    await screen.findByText(/couldn't confirm whether this was saved/);
    await userEvent.click(screen.getByRole("button", { name: /cancel/i }));
    expect(screen.getByText(/Check History before entering it again/)).toBeInTheDocument();
    expect(screen.queryByText(/Nothing was saved/)).not.toBeInTheDocument();
  });

  it("a yes does not save an entry that was edited while the yes was being understood", async () => {
    let answer!: (r: Reply) => void;
    const { saves } = mockFetch({
      "/api/interpret/reply": () => new Promise<Reply>((r) => (answer = r)), "/api/interpret": READY,
      "/api/transactions/preview": preview(), "/api/transactions": SAVED,
    });
    await open();
    await userEvent.type(box(), "yes{enter}");
    await userEvent.click(screen.getByRole("button", { name: /^edit$/i }));
    await userEvent.clear(screen.getByLabelText("Amount"));
    await userEvent.type(screen.getByLabelText("Amount"), "240");
    await waitFor(() => expect(saveButton()).toBeEnabled()); // checked again, so only the stale yes is in question
    await act(async () => answer({ json: { kind: "reply", action: "confirm" } }));
    expect(await screen.findByText(/Not saved yet\. Record ₹240/)).toBeInTheDocument();
    expect(saves()).toHaveLength(0);
  });
});

describe("full settlement", () => {
  it("asks about the balance in the khata, and a tapped name goes to the server for its own balance", async () => {
    const WHICH = {
      ...READY, status: "needs_clarification", transcript: "She cleared her debt", missing: ["amount", "customer", "method"], name_candidates: ["Suresh"],
      draft: { ...draft, customer_name: null, amount_paise: null, method: null, current_balance_paise: null, new_balance_paise: null },
      question: "Which customer cleared the full balance? Please say one name.",
    };
    const FOUND = { ...WHICH, missing: ["method"], draft: { ...WHICH.draft, customer_name: "Suresh", amount_paise: 25000 }, question: "Suresh owes ₹250. Did Suresh repay the full ₹250, by cash or UPI?" };
    const { calls, saves } = mockFetch({
      "/api/interpret/reply": { kind: "reply", action: "update", understood: "customer Suresh", result: FOUND }, "/api/interpret": WHICH,
      "/api/transactions/preview": preview(), "/api/transactions": SAVED,
    });
    await open("She cleared her debt");
    await userEvent.click(screen.getByRole("button", { name: "Suresh" }));
    expect(await screen.findByText(FOUND.question)).toBeInTheDocument();
    expect(calls.find((c) => c.url === "/api/interpret/reply")!.body.text).toBe("Suresh");
    expect(saves()).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Cash" }));
    await waitFor(() => expect(saveButton()).toBeEnabled());
    await userEvent.click(saveButton());
    await screen.findByText("Saved to khata");
    expect(saves()[0]).toMatchObject({ type: "repayment", method: "cash", amount_paise: 25000, expected_balance_paise: 25000 });
  });
});

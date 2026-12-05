import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import Assistant from "../views/Assistant";
import { FakeRecognition, installRecognition } from "./fakeRecognition";

const READY = {
  kind: "transaction",
  status: "ready",
  transcript: "Ramesh took 250 rupees on credit",
  draft: {
    type: "credit", method: "credit", amount_paise: 25000, customer_name: "Ramesh", description: null,
    occurred_at: null, customer_id: 1, is_new_customer: false, similar_customers: [],
    current_balance_paise: 55000, new_balance_paise: 80000, warnings: [],
  },
  missing: [], amount_candidates: [], name_candidates: [], question: "", notes: [],
};

const UNCLEAR = {
  ...READY,
  status: "needs_clarification",
  transcript: "Ramesh took groceries on credit",
  draft: { ...READY.draft, amount_paise: null, current_balance_paise: null, new_balance_paise: null },
  missing: ["amount"],
  question: "I couldn't catch the amount. How many rupees?",
};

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

const savedTxn = { id: 42, type: "credit", method: "credit", amount_paise: 25000, customer_id: 1, customer_name: "Ramesh", description: null, source: "voice", occurred_at: new Date().toISOString(), created_at: new Date().toISOString(), is_sample: false, is_reversal: false, reverses_id: null, void_reason: null, voided: false, voided_by: null };

describe("Assistant", () => {
  it("shows an honest unsupported message and keeps the text fallback usable", async () => {
    const calls = mockFetch({ "/api/interpret": READY });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    expect(screen.getByText(/doesn't support speech recognition/i)).toBeInTheDocument();
    expect(screen.getByTestId("mic")).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/type an entry or question/i), "Ramesh took 250 rupees on credit{enter}");
    expect(await screen.findByText("Add ₹250 to Ramesh's outstanding balance?")).toBeInTheDocument();
    expect(calls[0].body.text).toBe("Ramesh took 250 rupees on credit");
    expect(screen.getByText("You typed")).toBeInTheDocument();
  });

  it("voice transcript → confirmation → save (only after confirm)", async () => {
    installRecognition();
    const onSaved = vi.fn();
    const calls = mockFetch({
      "/api/interpret": READY,
      "/api/transactions": () => ({ status: 201, json: { transaction: savedTxn, duplicate: false, customer_balance_paise: 80000 } }),
    });
    render(<Assistant onSaved={onSaved} notify={() => {}} />);
    await userEvent.click(screen.getByTestId("mic"));
    expect(screen.getByText("Listening… tap to stop")).toBeInTheDocument();
    act(() => FakeRecognition.last!.speak("Ramesh took 250 rupees on credit"));
    act(() => FakeRecognition.last!.stop());
    expect(await screen.findByText("Add ₹250 to Ramesh's outstanding balance?")).toBeInTheDocument();
    expect(screen.getByTestId("transcript")).toHaveTextContent("Ramesh took 250 rupees on credit");
    expect(calls.some((c) => c.url === "/api/transactions")).toBe(false); // nothing saved yet

    await userEvent.click(screen.getByRole("button", { name: /confirm & save/i }));
    expect(await screen.findByText("Saved to khata")).toBeInTheDocument();
    const save = calls.filter((c) => c.url === "/api/transactions");
    expect(save).toHaveLength(1);
    expect(save[0].body).toMatchObject({ type: "credit", amount_paise: 25000, customer_name: "Ramesh", source: "voice", allow_new_customer: false });
    expect(save[0].body.client_request_id).toBeTruthy();
    expect(onSaved).toHaveBeenCalled();
    expect(screen.getByText(/Ramesh now owes ₹800/)).toBeInTheDocument();
  });

  it("unclear amount: asks, blocks saving until the shopkeeper supplies it", async () => {
    const calls = mockFetch({ "/api/interpret": UNCLEAR, "/api/transactions/preview": READY.draft });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.type(screen.getByLabelText(/type an entry or question/i), "Ramesh took groceries on credit{enter}");
    expect(await screen.findByText(/couldn't catch the amount/i)).toBeInTheDocument();
    const confirm = screen.getByRole("button", { name: /confirm & save/i });
    expect(confirm).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: /type it in/i }));
    await userEvent.type(screen.getByLabelText("Amount"), "250");
    await waitFor(() => expect(screen.getByRole("button", { name: /confirm & save/i })).toBeEnabled());
    expect(calls.some((c) => c.url === "/api/transactions")).toBe(false);
  });

  it("shows the entry date with its weekday, and a needed date blocks saving until picked", async () => {
    const NEEDS_DATE = { ...READY, status: "needs_clarification", missing: ["date"],
      question: "Which day was this? Say today, yesterday, or a date like 3 December." };
    const calls = mockFetch({ "/api/interpret": NEEDS_DATE, "/api/transactions/preview": READY.draft, "/api/transactions": () => ({ status: 201, json: { transaction: savedTxn, duplicate: false, customer_balance_paise: 80000 } }) });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.type(screen.getByLabelText(/type an entry or question/i), "Ramesh took 250 on credit last week{enter}");
    expect(await screen.findByText("Date needed")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /confirm & save/i })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Yesterday" }));
    expect(screen.getByTestId("entry-date")).toHaveTextContent(/Yesterday · /);
    await waitFor(() => expect(screen.getByRole("button", { name: /confirm & save/i })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: /confirm & save/i }));
    const save = await waitFor(() => { const c = calls.find((x) => x.url === "/api/transactions"); expect(c).toBeTruthy(); return c!; });
    const y = new Date(Date.now() - 86_400_000).toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
    expect(save.body.occurred_at).toBe(`${y}T12:00:00+05:30`);
  });

  it("shows the server error and does not claim success when saving fails", async () => {
    mockFetch({
      "/api/interpret": READY,
      "/api/transactions": () => ({ status: 500, json: { error: "db", message: "Database is locked" } }),
    });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.type(screen.getByLabelText(/type an entry or question/i), "Ramesh took 250 rupees on credit{enter}");
    await userEvent.click(await screen.findByRole("button", { name: /confirm & save/i }));
    expect(await screen.findByText("Database is locked")).toBeInTheDocument();
    expect(screen.queryByText("Saved to khata")).not.toBeInTheDocument();
  });

  it("cancel discards the draft without saving", async () => {
    const calls = mockFetch({ "/api/interpret": READY });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.type(screen.getByLabelText(/type an entry or question/i), "Ramesh took 250 rupees on credit{enter}");
    await userEvent.click(await screen.findByRole("button", { name: /^cancel$/i }));
    expect(screen.queryByText(/outstanding balance\?/)).not.toBeInTheDocument();
    expect(calls.some((c) => c.url === "/api/transactions")).toBe(false);
  });

  it("permission denied shows guidance", async () => {
    installRecognition();
    mockFetch({});
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.click(screen.getByTestId("mic"));
    act(() => FakeRecognition.last!.fail("not-allowed"));
    expect(await screen.findByText(/Microphone access is blocked/)).toBeInTheDocument();
  });

  it("warns about a likely repeat but still lets the shopkeeper save it deliberately", async () => {
    const warning = "This looks like a repeat: the same ₹250 udhaar for Ramesh was saved 2 minutes ago (entry #41). Save it again only if it is a separate entry.";
    const REPEAT = { ...READY, draft: { ...READY.draft, warnings: [warning], possible_duplicate: { id: 41, minutes_ago: 2 } } };
    const calls = mockFetch({
      "/api/interpret": REPEAT,
      "/api/transactions": () => ({ status: 201, json: { transaction: savedTxn, duplicate: false, customer_balance_paise: 105000 } }),
    });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.type(screen.getByLabelText(/type an entry or question/i), "Ramesh took 250 rupees on credit{enter}");
    expect(await screen.findByText(warning)).toBeInTheDocument();
    expect(screen.getByText("This looks like a repeat. Save it again as a separate entry?")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /confirm & save/i })).not.toBeInTheDocument();
    expect(calls.some((c) => c.url === "/api/transactions")).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: /save again as new entry/i }));
    expect(await screen.findByText("Saved to khata")).toBeInTheDocument();
    expect(calls.filter((c) => c.url === "/api/transactions")).toHaveLength(1);
  });

  it("money given by the shop: asks for the entry type and cannot be saved until chosen", async () => {
    const note = "It sounded like you gave money to the customer. That is not a repayment. If it was a loan, choose Udhaar.";
    const GAVE = {
      ...READY,
      status: "needs_clarification",
      transcript: "I gave Ramesh 200 rupees",
      draft: { ...READY.draft, type: null, method: null, amount_paise: 20000, current_balance_paise: null, new_balance_paise: null },
      missing: ["type"],
      notes: [note],
      question: "Is this udhaar (credit), a repayment, or a cash/UPI sale?",
    };
    const calls = mockFetch({
      "/api/interpret": GAVE,
      "/api/transactions/preview": { ...READY.draft, amount_paise: 20000, current_balance_paise: 55000, new_balance_paise: 75000 },
    });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.type(screen.getByLabelText(/type an entry or question/i), "I gave Ramesh 200 rupees{enter}");
    expect(await screen.findByText(note)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /confirm & save/i })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Udhaar" }));
    await waitFor(() => expect(screen.getByRole("button", { name: /confirm & save/i })).toBeEnabled());
    expect(calls.find((c) => c.url === "/api/transactions/preview")?.body).toMatchObject({ type: "credit", amount_paise: 20000, customer_name: "Ramesh" });
    expect(calls.some((c) => c.url === "/api/transactions")).toBe(false);
  });

  it("answers questions with the server's computed answer", async () => {
    mockFetch({ "/api/interpret": { kind: "answer", intent: "customer_balance", text: "Ramesh owes you ₹550.", customer: { id: 1, name: "Ramesh", balance_paise: 55000 } } });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.type(screen.getByLabelText(/type an entry or question/i), "How much does Ramesh owe me?{enter}");
    expect(await screen.findByText("Ramesh owes you ₹550.")).toBeInTheDocument();
  });
});

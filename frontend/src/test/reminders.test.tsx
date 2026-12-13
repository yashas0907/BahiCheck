import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import Assistant from "../views/Assistant";
import { FakeRecognition, installRecognition } from "./fakeRecognition";
import { ReminderOutcome } from "../components/ReminderCard";
import ReminderPanel from "../components/ReminderPanel";

// A reminder is sent only after a yes to the exact card, once, and the screen never claims more than it knows.

const MESSAGE = "Namaste Ramesh ji! Your pending balance at our shop is ₹550. Thank you!";
const CARD = {
  kind: "reminder", status: "ready", customer: { id: 1, name: "Ramesh" }, balance_paise: 55000, message: MESSAGE,
  phone: "+91 98450 12345", channel: "api", recent: null, question: "Ramesh owes ₹550. Shall I send this reminder?",
  notes: [], name_candidates: [], transcript: "Remind Ramesh",
};
const MANUAL = { ...CARD, channel: "manual", question: "Ramesh owes ₹550. Shall I prepare this reminder for you to send on WhatsApp yourself?" };
const NO_NUMBER = { ...MANUAL, status: "needs_contact", phone: null, question: "Ramesh owes ₹550. What is Ramesh's WhatsApp number?" };
const reminder = (state: string, error: string | null = null): any => ({
  id: 7, customer_id: 1, customer_name: "Ramesh", phone: "+91 98450 12345", balance_paise: 55000, message: MESSAGE,
  channel: state === "manual" ? "manual" : "api", state, error, created_at: new Date().toISOString(), updated_at: new Date().toISOString(),
});
const LINK = "https://wa.me/919845012345?text=Namaste";
const sent = (state: string, error: string | null = null) => ({ status: 201, json: { reminder: reminder(state, error), duplicate: false, link: state === "manual" ? LINK : null } });

/** A route is {json, status}, or a function that returns one or throws (no connection). Longest prefix wins. */
function mockFetch(routes: Record<string, any>) {
  const calls: { url: string; method: string; body: any }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input: any, init?: any) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(init.body) : null;
    calls.push({ url, method: init?.method ?? "GET", body });
    const key = Object.keys(routes).sort((a, b) => b.length - a.length).find((k) => url.startsWith(k));
    const value = key ? routes[key] : { status: 404, json: { error: "nf", message: "Not found" } };
    const res = typeof value === "function" ? await value(body) : value;
    return new Response(JSON.stringify(res.json), { status: res.status ?? 200, headers: { "Content-Type": "application/json" } });
  });
  return { calls, sends: () => calls.filter((c) => c.url === "/api/reminders").map((c) => c.body) };
}

const box = () => screen.getByLabelText(/type (an entry or question|your answer)/i);
async function open(text = "Remind Ramesh") {
  render(<Assistant onSaved={() => {}} notify={() => {}} />);
  await userEvent.type(box(), `${text}{enter}`);
  await screen.findByText("Not sent");
}

describe("the reminder card", () => {
  it("shows the recipient and exact message, and sends nothing until the yes", async () => {
    const { sends } = mockFetch({ "/api/interpret": { json: CARD }, "/api/reminders": sent("submitted") });
    await open();
    expect(screen.getByText(MESSAGE)).toBeInTheDocument();
    expect(screen.getByText("+91 98450 12345")).toBeInTheDocument();
    expect(sends()).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Yes, send it" }));
    await screen.findByText("Given to WhatsApp");
    expect(sends()).toHaveLength(1);
    expect(sends()[0]).toMatchObject({ customer_id: 1, channel: "api", phone: "+91 98450 12345", message: MESSAGE, expected_balance_paise: 55000, confirm_repeat: false });
  });

  it("“submitted” is never shown as delivered", async () => {
    mockFetch({ "/api/interpret": { json: CARD }, "/api/reminders": sent("submitted") });
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Yes, send it" }));
    expect(await screen.findByText(/It is not delivered yet/)).toBeInTheDocument();
    expect(screen.queryByText("Delivered")).not.toBeInTheDocument();
  });

  it("a typed yes sends it once", async () => {
    const { sends } = mockFetch({ "/api/interpret": { json: CARD }, "/api/interpret/reply": { json: { kind: "reply", action: "confirm" } }, "/api/reminders": sent("submitted") });
    await open();
    await userEvent.type(box(), "yes{enter}");
    await screen.findByText("Given to WhatsApp");
    expect(sends()).toHaveLength(1);
  });

  it("cancel closes the card and says nothing was sent", async () => {
    const { sends } = mockFetch({ "/api/interpret": { json: CARD } });
    await open();
    await userEvent.click(screen.getByRole("button", { name: /cancel/i }));
    expect(screen.queryByText(MESSAGE)).not.toBeInTheDocument();
    expect(sends()).toHaveLength(0);
  });

  it("a lost connection is “not known”, and checking again reuses the same request", async () => {
    let n = 0;
    const { sends } = mockFetch({
      "/api/interpret": { json: CARD },
      "/api/reminders": () => {
        if (n++ === 0) throw new TypeError("Failed to fetch");
        return sent("submitted");
      },
    });
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Yes, send it" }));
    await userEvent.click(await screen.findByRole("button", { name: "Check again" }));
    await screen.findByText("Given to WhatsApp");
    expect(sends()).toHaveLength(2);
    expect(sends()[0].client_request_id).toBe(sends()[1].client_request_id);
  });

  it("a balance that moved shows the new card, which needs its own yes and its own request", async () => {
    let n = 0;
    const fresh = { ...CARD, balance_paise: 25000, message: MESSAGE.replace("550", "250"), question: "Ramesh owes ₹250. Shall I send this reminder?" };
    const { sends } = mockFetch({
      "/api/interpret": { json: CARD },
      "/api/customers/1/reminder": { json: fresh },
      "/api/reminders": () => (n++ === 0 ? { status: 409, json: { error: "reminder_changed", message: "Something changed." } } : sent("submitted")),
    });
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Yes, send it" }));
    expect(await screen.findByText(fresh.message)).toBeInTheDocument();
    expect(sends()).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Yes, send it" }));
    await screen.findByText("Given to WhatsApp");
    expect(sends()[1].expected_balance_paise).toBe(25000);
    expect(sends()[1].client_request_id).not.toBe(sends()[0].client_request_id);
  });

  it("the server's failure is shown as a failure", async () => {
    mockFetch({ "/api/interpret": { json: CARD }, "/api/reminders": sent("failed", "WhatsApp rejected the access token. It may have expired. Nothing was sent.") });
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Yes, send it" }));
    expect(await screen.findByText("Not delivered")).toBeInTheDocument();
    expect(screen.getAllByText(/Nothing was sent\./).length).toBeGreaterThan(0);
  });
});

describe("number and consent", () => {
  it("asks for both before anything can be sent", async () => {
    const { calls, sends } = mockFetch({ "/api/interpret": { json: NO_NUMBER }, "/api/customers/1/whatsapp": { json: MANUAL } });
    await open();
    const save = screen.getByRole("button", { name: "Save number" });
    expect(screen.queryByRole("button", { name: /^yes/i })).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/mobile number/), "98450 12345");
    expect(save).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(save);
    await screen.findByRole("button", { name: "Yes, prepare it" });
    expect(calls.find((c) => c.method === "PUT")!.body).toEqual({ phone: "98450 12345", consent: true });
    expect(sends()).toHaveLength(0);
  });

  it("shows the server's reason when a number is refused", async () => {
    mockFetch({ "/api/interpret": { json: NO_NUMBER }, "/api/customers/1/whatsapp": { status: 422, json: { error: "phone_invalid", message: "Enter a 10-digit Indian mobile number." } } });
    await open();
    await userEvent.type(screen.getByLabelText(/mobile number/), "123");
    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(screen.getByRole("button", { name: "Save number" }));
    expect(await screen.findByText("Enter a 10-digit Indian mobile number.")).toBeInTheDocument();
  });
});

describe("when automatic sending is not set up", () => {
  it("says so, opens nothing by itself, and never claims it was sent", async () => {
    const popup = vi.spyOn(window, "open").mockReturnValue(null);
    mockFetch({ "/api/interpret": { json: MANUAL }, "/api/reminders": sent("manual") });
    await open();
    expect(screen.getByText(/Automatic sending isn't set up/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Yes, prepare it" }));
    expect(await screen.findByRole("link", { name: /open whatsapp/i })).toHaveAttribute("href", LINK);
    expect(screen.getByText(/can't see whether you sent it/)).toBeInTheDocument();
    expect(popup).not.toHaveBeenCalled();
  });
});

describe("following a reminder", () => {
  it("moves to Delivered only when the server says so", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      mockFetch({ "/api/reminders/7": { json: reminder("delivered") } });
      render(<ReminderOutcome reminder={reminder("submitted")} link={null} onDone={() => {}} onRetry={() => {}} />);
      expect(screen.getByText("Given to WhatsApp")).toBeInTheDocument();
      await vi.advanceTimersByTimeAsync(3100);
      await waitFor(() => expect(screen.getByText("Delivered")).toBeInTheDocument());
    } finally {
      vi.useRealTimers();
    }
  });

  it("the khata page lists reminders apart from the ledger and opens the same card", async () => {
    const { sends } = mockFetch({ "/api/customers/1/reminders": { json: { reminders: [reminder("sent")] } }, "/api/customers/1/reminder": { json: CARD } });
    render(<ReminderPanel customer={{ id: 1, name: "Ramesh", balance_paise: 55000 } as any} />);
    expect(await screen.findByText("Sent by WhatsApp")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remind Ramesh on WhatsApp" }));
    expect(await screen.findByText(MESSAGE)).toBeInTheDocument();
    expect(sends()).toHaveLength(0);
  });

  it("a customer who owes nothing gets no reminder button", async () => {
    mockFetch({ "/api/customers/1/reminders": { json: { reminders: [] } } });
    render(<ReminderPanel customer={{ id: 1, name: "Anil", balance_paise: 0 } as any} />);
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("by voice", () => {
  it("a spoken request reads the question, hears the yes, and sends once", async () => {
    installRecognition();
    const { sends } = mockFetch({ "/api/interpret": { json: CARD }, "/api/interpret/reply": { json: { kind: "reply", action: "confirm" } }, "/api/reminders": sent("submitted") });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.click(screen.getByTestId("mic"));
    const first = FakeRecognition.last!;
    act(() => first.speak("Send Ramesh a WhatsApp reminder"));
    act(() => first.stop());
    await screen.findByText("Not sent");
    await waitFor(() => expect(FakeRecognition.last).not.toBe(first)); // listening for the answer
    expect(sends()).toHaveLength(0);
    act(() => FakeRecognition.last!.speak("yes"));
    act(() => FakeRecognition.last!.stop());
    await screen.findByText("Given to WhatsApp");
    expect(sends()).toHaveLength(1);
  });

  it("does not listen while a phone number is being typed", async () => {
    installRecognition();
    mockFetch({ "/api/interpret": { json: NO_NUMBER } });
    render(<Assistant onSaved={() => {}} notify={() => {}} />);
    await userEvent.click(screen.getByTestId("mic"));
    const first = FakeRecognition.last!;
    act(() => first.speak("Remind Ramesh"));
    act(() => first.stop());
    await screen.findByLabelText(/mobile number/);
    await new Promise((r) => setTimeout(r, 300));
    expect(FakeRecognition.last).toBe(first);
  });
});

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import ReminderPanel from "../components/ReminderPanel";

const OLD = "+91 98450 12345";
const past = { id: 7, customer_id: 1, customer_name: "Ramesh", phone: OLD, balance_paise: 55000, message: "m", channel: "manual", state: "manual", error: null, created_at: new Date().toISOString(), updated_at: new Date().toISOString() };

/** A tiny stand-in for the server: one customer's number and agreement. */
function server(start: { phone: string | null; consent: boolean }, refuse = false) {
  const state = { ...start };
  const puts: any[] = [];
  const urls: string[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input: any, init?: any) => {
    const url = String(input);
    urls.push(`${init?.method ?? "GET"} ${url}`);
    let status = 200;
    let json: any;
    if (init?.method === "PUT") {
      const body = JSON.parse(init.body);
      puts.push(body);
      if (refuse) [status, json] = [422, { error: "phone_invalid", message: "Enter a 10-digit Indian mobile number." }];
      else {
        const d = body.phone.replace(/\D/g, "").slice(-10);
        Object.assign(state, { phone: `+91 ${d.slice(0, 5)} ${d.slice(5)}`, consent: body.consent });
        json = {};
      }
    } else if (url.endsWith("/reminders")) json = { reminders: [past] };
    else if (url.endsWith("/reminder"))
      json = { kind: "reminder", status: "ready", customer: { id: 1, name: "Ramesh" }, balance_paise: 55000, message: "Namaste", phone: state.phone, channel: "manual", recent: null, question: "Shall I?", notes: [], name_candidates: [], transcript: "" };
    else json = { ...state };
    return new Response(JSON.stringify(json), { status, headers: { "Content-Type": "application/json" } });
  });
  render(<ReminderPanel customer={{ id: 1, name: "Ramesh", balance_paise: 55000 } as any} />);
  return { puts, urls };
}
const field = () => screen.getByLabelText(/WhatsApp number/, { selector: "input" });
const tick = () => screen.getByRole("checkbox");
const save = () => screen.getByRole("button", { name: "Save number" });

describe("a customer's WhatsApp number", () => {
  it("adds a first number with the customer's agreement", async () => {
    const { puts } = server({ phone: null, consent: false });
    await userEvent.click(await screen.findByRole("button", { name: "Add number" }));
    expect(save()).toBeDisabled();
    await userEvent.type(field(), "+91 98860 54321");
    await userEvent.click(tick());
    await userEvent.click(save());
    expect(await screen.findByText("+91 98860 54321")).toBeInTheDocument();
    expect(puts).toEqual([{ phone: "+91 98860 54321", consent: true }]);
  });

  it("shows the number, and a new one needs its own agreement", async () => {
    const { puts, urls } = server({ phone: OLD, consent: true });
    expect(await screen.findByText(OLD)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Change number" }));
    expect(field()).toHaveValue(OLD);
    expect(tick()).toBeChecked();
    expect(save()).toBeDisabled(); // nothing changed yet
    await userEvent.clear(field());
    await userEvent.type(field(), "9886054321");
    expect(tick()).not.toBeChecked();
    await userEvent.click(tick());
    await userEvent.click(save());
    expect(await screen.findByText(/Ramesh agreed to reminders on this number/)).toBeInTheDocument();
    expect(puts).toEqual([{ phone: "9886054321", consent: true }]);
    expect(screen.getByText(new RegExp(OLD.replace("+", "\\+")))).toBeInTheDocument(); // history keeps the old number
    await userEvent.click(screen.getByRole("button", { name: "Remind Ramesh on WhatsApp" }));
    expect((await screen.findAllByText("+91 98860 54321")).length).toBe(2); // the row and the card
    expect(urls.some((u) => u.includes("/api/transactions") || u === "POST /api/reminders")).toBe(false);
  });

  it("a tick never covers digits typed after it", async () => {
    server({ phone: null, consent: false });
    await userEvent.click(await screen.findByRole("button", { name: "Add number" }));
    await userEvent.type(field(), "98860");
    await userEvent.click(tick());
    await userEvent.type(field(), "54321");
    expect(tick()).not.toBeChecked();
  });

  it("without agreement the number is saved and reminders stay off", async () => {
    const { puts } = server({ phone: OLD, consent: true });
    await userEvent.click(await screen.findByRole("button", { name: "Change number" }));
    await userEvent.clear(field());
    await userEvent.type(field(), "9886054321");
    await userEvent.click(save());
    expect(await screen.findByText(/Reminders are off until Ramesh agrees/)).toBeInTheDocument();
    expect(puts).toEqual([{ phone: "9886054321", consent: false }]);
  });

  it("a refused number keeps the form and the old number", async () => {
    server({ phone: OLD, consent: true }, true);
    await userEvent.click(await screen.findByRole("button", { name: "Change number" }));
    await userEvent.clear(field());
    await userEvent.type(field(), "12345");
    await userEvent.click(save());
    expect(await screen.findByText("Enter a 10-digit Indian mobile number.")).toBeInTheDocument();
    expect(field()).toHaveValue("12345");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByText(OLD)).toBeInTheDocument();
  });

  it("changing the number closes a reminder card that shows the old one", async () => {
    server({ phone: OLD, consent: true });
    await userEvent.click(await screen.findByRole("button", { name: "Remind Ramesh on WhatsApp" }));
    await screen.findByRole("button", { name: "Yes, prepare it" });
    await userEvent.click(screen.getByRole("button", { name: "Change number" }));
    expect(screen.queryByRole("button", { name: "Yes, prepare it" })).not.toBeInTheDocument();
  });
});

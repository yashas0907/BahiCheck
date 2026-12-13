import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import Landing from "../landing/Landing";

const status = (configured: boolean) =>
  vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(JSON.stringify({ configured, delivery_updates: false }), { status: 200, headers: { "Content-Type": "application/json" } }));

describe("landing page", () => {
  it("opens the app, and its example saves nothing", async () => {
    const f = status(false);
    render(<Landing />);
    expect(screen.getAllByRole("link", { name: "Open BahiCheck" })[0]).toHaveAttribute("href", "/#/home");
    await userEvent.click(screen.getByRole("button", { name: "₹900" }));
    expect(screen.getByText(/This leaves ₹650 as an advance/)).toBeInTheDocument();
    expect(f.mock.calls.map((c) => String(c[0]))).toEqual(["/api/whatsapp/status"]);
  });

  it.each([[false, "On this server: automatic sending is not set up."], [true, "On this server: WhatsApp Business is set up."]])("labels WhatsApp by what the server has (configured: %s)", async (configured, label) => {
    status(configured);
    render(<Landing />);
    expect(await screen.findByText(label)).toBeInTheDocument();
  });

  it("claims nothing about this server when it can't ask", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("offline"));
    render(<Landing />);
    expect(await screen.findByText(/Automatic sending works only/)).toBeInTheDocument();
    expect(screen.queryByText(/On this server/)).not.toBeInTheDocument();
  });
});

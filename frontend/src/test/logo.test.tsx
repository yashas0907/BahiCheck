import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";

afterEach(() => void (window.location.hash = ""));

describe("the BahiCheck logo", () => {
  it.each(["#/home", "#/speak", "#/speak/type", "#/khata", "#/khata/1", "#/history"])("on %s is a link to the landing page", async (hash) => {
    vi.spyOn(globalThis, "fetch").mockImplementation(() => new Promise(() => {}));
    window.location.hash = hash;
    render(<App />);
    const logos = screen.getAllByRole("link", { name: "BahiCheck welcome page" });
    expect(logos).toHaveLength(2); // sidebar, and the top bar on a phone
    for (const logo of logos) expect(logo).toHaveAttribute("href", "/welcome");
  });

  it("is the first thing Tab reaches, and no other menu item leads there", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(() => new Promise(() => {}));
    window.location.hash = "#/home";
    render(<App />);
    await userEvent.tab();
    expect(screen.getAllByRole("link", { name: "BahiCheck welcome page" })[0]).toHaveFocus();
    await userEvent.click(within(document.querySelector(".sidebar") as HTMLElement).getByRole("button", { name: /Customers/ }));
    expect(window.location.hash).toBe("#/khata");
    expect(window.location.pathname).toBe("/");
  });
});

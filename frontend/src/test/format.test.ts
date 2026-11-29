import { describe, expect, it } from "vitest";
import { formatINR, paiseToRupeeInput, rupeesToPaise } from "../lib/format";
import { confirmQuestion } from "../components/ConfirmCard";

describe("money formatting", () => {
  it("formats paise with Indian grouping", () => {
    expect(formatINR(25000)).toBe("₹250");
    expect(formatINR(25050)).toBe("₹250.50");
    expect(formatINR(12500000)).toBe("₹1,25,000");
    expect(formatINR(-30000)).toBe("−₹300");
  });
  it("parses typed rupees safely", () => {
    expect(rupeesToPaise("250")).toBe(25000);
    expect(rupeesToPaise("₹1,250.5")).toBe(125050);
    expect(rupeesToPaise("0.1")).toBe(10);
    for (const bad of ["", "0", "-5", "1.234", "abc", "99999999"]) expect(rupeesToPaise(bad)).toBeNull();
    expect(paiseToRupeeInput(25050)).toBe("250.50");
  });
  it("builds the confirmation question", () => {
    expect(confirmQuestion({ type: "credit", method: "credit", amount_paise: 25000, customer: "Ramesh" })).toBe("Add ₹250 to Ramesh's outstanding balance?");
    expect(confirmQuestion({ type: "repayment", method: "cash", amount_paise: 10000, customer: "Ramesh" })).toBe("Record ₹100 cash repayment from Ramesh?");
    expect(confirmQuestion({ type: "sale", method: "upi", amount_paise: 18000, customer: "" })).toBe("Record a ₹180 UPI sale?");
  });
});

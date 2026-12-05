// Money is always integer paise from the API. Formatting is display-only.

export function formatINR(paise: number | null | undefined, opts: { sign?: boolean } = {}): string {
  if (paise === null || paise === undefined) return "—";
  const neg = paise < 0;
  const abs = Math.abs(paise);
  const rupees = Math.floor(abs / 100);
  const rem = abs % 100;
  const grouped = rupees.toLocaleString("en-IN");
  const body = `₹${grouped}${rem ? "." + String(rem).padStart(2, "0") : ""}`;
  if (neg) return `−${body}`;
  return opts.sign && paise > 0 ? `+${body}` : body;
}

/** Parse a rupee string typed by the user into paise; null if invalid. */
export function rupeesToPaise(input: string): number | null {
  const s = input.replace(/[₹,\s]/g, "");
  if (!/^\d+(\.\d{1,2})?$/.test(s)) return null;
  const [whole, frac = ""] = s.split(".");
  const paise = Number(whole) * 100 + Number(frac.padEnd(2, "0"));
  if (!Number.isSafeInteger(paise) || paise <= 0 || paise > 10_00_000 * 100) return null;
  return paise;
}

export function paiseToRupeeInput(paise: number | null | undefined): string {
  if (!paise) return "";
  const r = Math.floor(paise / 100);
  const p = paise % 100;
  return p ? `${r}.${String(p).padStart(2, "0")}` : String(r);
}

const timeFmt = new Intl.DateTimeFormat("en-IN", { hour: "numeric", minute: "2-digit", hour12: true, timeZone: "Asia/Kolkata" });
const dateFmt = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
const dayKeyFmt = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" });

export function dayKey(d: Date): string {
  return dayKeyFmt.format(d);
}

export function formatWhen(iso: string, now = new Date()): string {
  const d = new Date(iso);
  const k = dayKey(d);
  const today = dayKey(now);
  const yesterday = dayKey(new Date(now.getTime() - 86_400_000));
  const t = timeFmt.format(d);
  if (k === today) return `Today, ${t}`;
  if (k === yesterday) return `Yesterday, ${t}`;
  return `${dateFmt.format(d)}, ${t}`;
}

export function formatDayHeading(iso: string, now = new Date()): string {
  const d = new Date(iso);
  const k = dayKey(d);
  if (k === dayKey(now)) return "Today";
  if (k === dayKey(new Date(now.getTime() - 86_400_000))) return "Yesterday";
  return new Intl.DateTimeFormat("en-IN", { weekday: "long", day: "numeric", month: "long", timeZone: "Asia/Kolkata" }).format(d);
}

export const TYPE_LABEL: Record<string, string> = {
  credit: "Udhaar",
  repayment: "Repayment",
  sale: "Sale",
};

export const METHOD_LABEL: Record<string, string> = { cash: "Cash", upi: "UPI", credit: "On credit" };

export function initials(name: string | null | undefined): string {
  if (!name) return "₹";
  const parts = name.trim().split(/\s+/);
  return (parts[0][0] + (parts[1]?.[0] ?? "")).toUpperCase();
}

/** An entry's date for the confirmation card, in India time: "Today · Sat 5 Dec", "Thu 3 Dec". null = today. */
export function entryDateLabel(iso: string | null, now = new Date()): string {
  const d = iso ? new Date(iso) : now;
  const short = new Intl.DateTimeFormat("en-IN", { weekday: "short", day: "numeric", month: "short", timeZone: "Asia/Kolkata" }).format(d);
  const k = dayKey(d);
  if (k === dayKey(now)) return `Today · ${short}`;
  if (k === dayKey(new Date(now.getTime() - 86_400_000))) return `Yesterday · ${short}`;
  return short;
}

/** "Thursday 3 December": how a non-today date is said aloud. */
export function spokenDate(iso: string, now = new Date()): string {
  const d = new Date(iso);
  if (dayKey(d) === dayKey(new Date(now.getTime() - 86_400_000))) return "yesterday";
  return new Intl.DateTimeFormat("en-IN", { weekday: "long", day: "numeric", month: "long", timeZone: "Asia/Kolkata" }).format(d);
}

export function isTodayIST(iso: string | null, now = new Date()): boolean {
  return !iso || dayKey(new Date(iso)) === dayKey(now);
}

/** The stored time for an India calendar day "YYYY-MM-DD": null (= now) for today, else midday IST. */
export function occurredAtForDay(key: string, now = new Date()): string | null {
  return key === dayKey(now) ? null : `${key}T12:00:00+05:30`;
}

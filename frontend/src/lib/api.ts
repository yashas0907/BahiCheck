export type TxnType = "credit" | "repayment" | "sale";
export type Method = "credit" | "cash" | "upi";
export type Period = "today" | "yesterday" | "week" | "month" | "all";

export interface Transaction {
  id: number;
  type: TxnType;
  method: Method;
  amount_paise: number;
  customer_id: number | null;
  customer_name: string | null;
  description: string | null;
  source: "voice" | "text" | "manual" | "sample";
  occurred_at: string;
  created_at: string;
  is_sample: boolean;
  is_reversal: boolean;
  reverses_id: number | null;
  void_reason: string | null;
  voided: boolean;
  voided_by: number | null;
  running_balance_paise?: number;
}

export interface CustomerSummary {
  id: number;
  name: string;
  is_sample: boolean;
  credit_total_paise: number;
  repaid_total_paise: number;
  balance_paise: number;
  last_activity: string | null;
  entries: number;
}

export interface Totals {
  sales_paid_paise: number;
  credit_given_paise: number;
  total_sales_paise: number;
  sales_cash_paise: number;
  sales_upi_paise: number;
  repayments_paise: number;
  repayments_cash_paise: number;
  repayments_upi_paise: number;
  cash_received_paise: number;
  upi_received_paise: number;
  total_received_paise: number;
  entry_count: number;
}

export interface Dashboard {
  today: Totals;
  total_outstanding_paise: number;
  debtor_count: number;
  customer_count: number;
  debtors: CustomerSummary[];
  recent: Transaction[];
  has_sample_data: boolean;
  generated_at: string;
}

export interface Draft {
  type: TxnType | null;
  method: Method | null;
  amount_paise: number | null;
  customer_name: string | null;
  description: string | null;
  occurred_at: string | null;
  customer_id: number | null;
  is_new_customer: boolean;
  similar_customers: { id: number; name: string }[];
  current_balance_paise: number | null;
  new_balance_paise: number | null;
  warnings: string[];
  /** An identical entry saved a few minutes ago: probably the same sentence said twice. */
  possible_duplicate?: { id: number; minutes_ago: number } | null;
}

export interface TransactionResult {
  kind: "transaction";
  status: "ready" | "needs_clarification";
  draft: Draft;
  missing: string[];
  amount_candidates: number[];
  name_candidates: string[];
  question: string;
  notes: string[];
  transcript: string;
}

export interface AnswerResult {
  kind: "answer";
  intent: string;
  text: string;
  customer?: CustomerSummary;
  customers?: CustomerSummary[];
  transactions?: Transaction[];
  total_paise?: number;
  period?: Period;
  similar?: { id: number; name: string }[];
}

export interface NotUnderstood {
  kind: "not_understood";
  text: string;
  suggestions?: string[];
}

/** A bare "yes" / "cancel" / "undo" / "cash" said when no card is waiting. */
export interface CommandResult {
  kind: "command";
  command: "confirm" | "cancel" | "undo" | "answer";
  text: string;
  transcript: string;
}

/** "Add a new customer named Ravi": adds the customer only, after a yes. No money is recorded. */
export interface CustomerResult {
  kind: "customer";
  status: "ready";
  customer_name: string;
  similar_customers: { id: number; name: string; is_sample?: boolean }[];
  question: string;
  notes: string[];
  transcript: string;
}

/** "Send Ramesh a WhatsApp reminder": who, which number and the exact message. Nothing is sent yet. */
export interface ReminderResult {
  kind: "reminder";
  status: "ready" | "needs_customer" | "needs_contact";
  customer: { id: number; name: string } | null;
  balance_paise: number | null;
  message: string | null;
  phone: string | null;
  /** "api": BahiCheck sends it through WhatsApp. "manual": the shopkeeper sends it from WhatsApp. */
  channel: "api" | "manual" | null;
  recent: Reminder | null;
  question: string;
  notes: string[];
  name_candidates: string[];
  transcript: string;
}

export interface Reminder {
  id: number;
  customer_id: number;
  customer_name: string;
  phone: string;
  balance_paise: number;
  message: string;
  channel: "api" | "manual";
  state: "manual" | "pending" | "submitted" | "sent" | "delivered" | "read" | "failed";
  error: string | null;
  created_at: string;
  updated_at: string;
}

/** The registered WhatsApp number, and whether the customer agreed to reminders on it. */
export interface Contact {
  phone: string | null;
  consent: boolean;
}

/** The card, or an answer when there is nothing to remind about. */
export type ReminderCardData = ReminderResult | AnswerResult;

export type InterpretResult = TransactionResult | CustomerResult | ReminderResult | AnswerResult | NotUnderstood | CommandResult;

/** The confirmation card waiting for an answer, sent with a spoken or typed reply. */
export interface Pending {
  kind?: "transaction" | "customer" | "reminder";
  type: TxnType | null;
  method: Method | null;
  amount_paise: number | null;
  customer_name: string | null;
  description: string | null;
  occurred_at: string | null;
  missing: string[];
  name_candidates: string[];
  amount_candidates: number[];
  question: string;
  transcript: string | null;
}

export type ReplyResult =
  | { kind: "reply"; action: "update"; understood: string; result: TransactionResult | ReminderResult }
  | { kind: "reply"; action: "confirm" | "cancel" | "undo" }
  | { kind: "reply"; action: "unclear"; text: string };

export class ApiError extends Error {
  status: number;
  code: string;
  data: Record<string, unknown>;
  constructor(status: number, code: string, message: string, data: Record<string, unknown> = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.data = data;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
  } catch {
    throw new ApiError(0, "network", "Can't reach the BahiCheck server. Check that it is running.");
  }
  let data: any = null;
  try {
    data = await res.json();
  } catch {
    /* non-JSON */
  }
  if (!res.ok) {
    let message = data?.message;
    if (!message && Array.isArray(data?.detail)) {
      message = data.detail.map((d: any) => d.msg).join("; ");
    }
    throw new ApiError(res.status, data?.error ?? "error", message ?? `Request failed (${res.status})`, data ?? {});
  }
  return data as T;
}

export interface SaveBody {
  type: TxnType;
  amount_paise: number;
  method: Method | null;
  customer_name: string | null;
  description: string | null;
  source: "voice" | "text" | "manual";
  transcript: string | null;
  occurred_at: string | null;
  client_request_id: string;
  allow_new_customer: boolean;
  /** The card showed a same-sounding customer and the shopkeeper still confirmed a new one. */
  confirm_different_customer?: boolean;
  /** Repayments: the balance the card showed. The server refuses the save if it has changed. */
  expected_balance_paise?: number | null;
  /** The shopkeeper's yes to keeping the extra as an advance, for exactly this entry. */
  advance_confirmation?: { customer_name: string; amount_paise: number; advance_paise: number; client_request_id: string };
}

export const api = {
  health: () => request<{ status: string }>("/api/health"),
  dashboard: () => request<Dashboard>("/api/dashboard"),
  customers: () => request<{ customers: CustomerSummary[]; total_outstanding_paise: number }>("/api/customers"),
  customer: (id: number) => request<{ customer: CustomerSummary; entries: Transaction[] }>(`/api/customers/${id}`),
  transactions: (period: Period, type?: TxnType) =>
    request<{ transactions: Transaction[]; totals: Totals }>(
      `/api/transactions?period=${period}${type ? `&type=${type}` : ""}`,
    ),
  interpret: (text: string, language: string) =>
    request<InterpretResult>("/api/interpret", { method: "POST", body: JSON.stringify({ text, language }) }),
  reply: (text: string, pending: Pending) =>
    request<ReplyResult>("/api/interpret/reply", { method: "POST", body: JSON.stringify({ text, pending }) }),
  createCustomer: (name: string, confirmDifferent = false) =>
    request<{ customer: { id: number; name: string; is_sample: boolean } }>("/api/customers", {
      method: "POST",
      body: JSON.stringify({ name, confirm_different: confirmDifferent }),
    }),
  preview: (body: Omit<SaveBody, "source" | "transcript" | "client_request_id" | "allow_new_customer" | "expected_balance_paise" | "advance_confirmation">) =>
    request<Draft>("/api/transactions/preview", { method: "POST", body: JSON.stringify(body) }),
  save: (body: SaveBody) =>
    request<{ transaction: Transaction; duplicate: boolean; customer_balance_paise: number | null }>(
      "/api/transactions",
      { method: "POST", body: JSON.stringify(body) },
    ),
  void: (id: number, reason: string) =>
    request<{ transaction: Transaction; customer_balance_paise: number | null }>(`/api/transactions/${id}/void`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  whatsappStatus: () => request<{ configured: boolean; delivery_updates: boolean }>("/api/whatsapp/status"),
  reminderCard: (customerId: number) => request<ReminderCardData>(`/api/customers/${customerId}/reminder`),
  reminders: (customerId: number) => request<{ reminders: Reminder[] }>(`/api/customers/${customerId}/reminders`),
  reminder: (id: number) => request<Reminder>(`/api/reminders/${id}`),
  contact: (customerId: number) => request<Contact>(`/api/customers/${customerId}/whatsapp`),
  saveContact: (customerId: number, phone: string, consent: boolean) =>
    request<ReminderCardData>(`/api/customers/${customerId}/whatsapp`, { method: "PUT", body: JSON.stringify({ phone, consent }) }),
  removeContact: (customerId: number) => request<null>(`/api/customers/${customerId}/whatsapp`, { method: "DELETE" }),
  sendReminder: (body: { customer_id: number; channel: "api" | "manual"; phone: string; message: string; expected_balance_paise: number; client_request_id: string; confirm_repeat: boolean }) =>
    request<{ reminder: Reminder; duplicate: boolean; link: string | null }>("/api/reminders", { method: "POST", body: JSON.stringify(body) }),
  reset: (mode: "sample" | "empty") =>
    request<{ status: string }>("/api/demo/reset", { method: "POST", body: JSON.stringify({ mode }) }),
};

export function newRequestId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  return `req-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

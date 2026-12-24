export type Role = "viewer" | "clerk" | "approver" | "admin";
export type Locale = "en" | "cs";
export type Page<T> = { items: T[]; total: number; limit: number; offset: number };

export const ROLES: Role[] = ["viewer", "clerk", "approver", "admin"];

export type User = {
  id: string;
  email: string;
  name: string;
  role: Role;
  locale: Locale;
  active: boolean;
  created_at: string;
  last_sign_in_at: string | null;
};

export type Session = { token: string; user: User };

export type Notification = {
  id: string;
  template: string;
  subject: string;
  body: string;
  read_at: string | null;
  created_at: string;
};

export type AccountKind = "seller" | "buyer" | "cash" | "fees" | "clearing" | "fx";
export type Balances = { ledger: number; held: number; available: number };

export type Account = {
  id: string;
  name: string;
  kind: AccountKind;
  currency: string;
  owner_email: string | null;
  merchant_ref: string | null;
  status: "open" | "frozen" | "closed";
  created_at: string;
  balances: Balances;
};

export type AccountLine = {
  entry_id: string;
  date: string;
  kind: string;
  memo: string;
  ref: string | null;
  amount: number;
};

export type Posting = {
  account_id: string;
  account_name: string;
  amount: number;
  currency: string;
};

export type JournalEntry = {
  id: string;
  entry_date: string;
  kind: "manual" | "transfer" | "payout" | "reversal";
  memo: string;
  ref: string | null;
  created_by: string;
  created_at: string;
  reversed_by: string | null;
  postings: Posting[];
};

export type Transfer = {
  id: string;
  from_account: string;
  to_account: string;
  amount: number;
  fee: number;
  currency: string;
  fee_plan: string | null;
  memo: string;
  entry_id: string;
  status: "posted" | "reversed";
  created_by: string;
  created_at: string;
};

export type Hold = {
  id: string;
  account_id: string;
  amount: number;
  reason: string;
  status: "active" | "released" | "captured" | "expired";
  expires_on: string;
  created_by: string;
  created_at: string;
  closed_at: string | null;
};

export type FeePlan = {
  code: string;
  label: string;
  flat: number;
  bps: number;
  min_fee: number;
  max_fee: number | null;
  active: boolean;
  updated_at: string;
};

export type FeeQuote = { plan: string; amount: number; fee: number; net: number };

export type Rate = { day: string; quote: string; rate: string };

export type PayoutQuote = {
  amount: number;
  currency: string;
  fee: number;
  net: number;
  target_currency: string;
  rate: string | null;
  margin: number;
  payout_amount: number;
};

export type Payout = {
  id: string;
  account_id: string;
  account_name: string;
  amount: number;
  currency: string;
  fee: number;
  target_currency: string;
  rate: string | null;
  margin: number;
  payout_amount: number;
  beneficiary: string;
  bank_account: string;
  reference: string;
  status: "requested" | "approved" | "sent" | "paid" | "failed" | "cancelled";
  overdue: boolean;
  failure_reason: string | null;
  batch_id: string | null;
  entry_id: string | null;
  created_by: string;
  approved_by: string | null;
  created_at: string;
  updated_at: string;
};

export type PayoutBatch = {
  id: string;
  run_date: string;
  currency: string;
  status: "open" | "sent" | "settled";
  payout_count: number;
  total: number;
  created_by: string;
  created_at: string;
  sent_at: string | null;
  payouts?: Payout[];
};

export type StatementLine = {
  date: string;
  kind: string;
  memo: string;
  ref: string | null;
  amount: number;
  balance: number;
};

export type Statement = {
  account_id: string;
  account_name: string;
  currency: string;
  period: string;
  closed: boolean;
  opening: number;
  closing: number;
  credits: number;
  debits: number;
  fees: number;
  sales_count: number;
  average_sale: number;
  equivalent: { currency: string; amount: number; rate: string } | null;
  lines: StatementLine[];
};

export type StatementSummary = {
  id: string;
  account_id: string;
  period: string;
  opening: number;
  closing: number;
  credits: number;
  debits: number;
  fees: number;
  created_at: string;
};

export type BankLine = {
  id: number;
  file_id: string;
  line_no: number;
  booked_on: string;
  amount: number;
  currency: string;
  reference: string;
  counterparty: string;
  status: "matched" | "mismatch" | "suggested" | "unmatched" | "ignored";
  payout_id: string | null;
  payout_reference: string | null;
};

export type BankFile = {
  id: string;
  filename: string;
  line_count: number;
  matched_count: number;
  uploaded_by: string;
  created_at: string;
  lines?: BankLine[];
};

export type WebhookEndpoint = {
  id: string;
  account_id: string | null;
  url: string;
  events: string[];
  active: boolean;
  created_at: string;
  secret?: string;
};

export type WebhookDelivery = {
  id: string;
  endpoint_id: string;
  event: string;
  status: "pending" | "delivered" | "failed";
  attempts: number;
  next_attempt_at: string | null;
  response_code: number | null;
  created_at: string;
};

export type Activity = {
  id: number;
  at: string;
  actor: string;
  action: string;
  subject_type: string;
  subject_id: string;
  detail: Record<string, unknown>;
};

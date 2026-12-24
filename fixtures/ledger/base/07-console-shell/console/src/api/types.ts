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

import { http, query } from "./client";
import type { Account, AccountLine, FeePlan, FeeQuote, Hold } from "./types";
import type { JournalEntry, Page, Transfer } from "./types";

type Paging = { limit?: number; offset?: number };

export type AccountFilter = Paging & { kind?: string; status?: string; q?: string };
export type NewAccount = {
  name: string;
  kind: string;
  currency: string;
  owner_email?: string;
  merchant_ref?: string;
};

export function listAccounts(filter: AccountFilter = {}): Promise<Page<Account>> {
  return http.get(`/api/accounts${query(filter)}`);
}

export function openAccount(body: NewAccount): Promise<Account> {
  return http.post("/api/accounts", body);
}

export function getAccount(id: string): Promise<Account> {
  return http.get(`/api/accounts/${id}`);
}

export function setAccountStatus(id: string, status: Account["status"]): Promise<Account> {
  return http.post(`/api/accounts/${id}/status`, { status });
}

export function accountLines(
  id: string,
  filter: { from?: string; to?: string } = {},
): Promise<{ items: AccountLine[] }> {
  return http.get(`/api/accounts/${id}/lines${query(filter)}`);
}

export type EntryFilter = Paging & {
  from?: string;
  to?: string;
  account_id?: string;
  kind?: string;
};
export type NewEntry = {
  memo: string;
  entry_date?: string;
  postings: { account_id: string; amount: number }[];
};

export function listEntries(filter: EntryFilter = {}): Promise<Page<JournalEntry>> {
  return http.get(`/api/journal${query(filter)}`);
}

export function postEntry(body: NewEntry): Promise<JournalEntry> {
  return http.post("/api/journal", body);
}

export function getEntry(id: string): Promise<JournalEntry> {
  return http.get(`/api/journal/${id}`);
}

export function reverseEntry(id: string, memo?: string): Promise<JournalEntry> {
  return http.post(`/api/journal/${id}/reverse`, memo ? { memo } : {});
}

export type TransferFilter = Paging & { account_id?: string };
export type NewTransfer = {
  from_account: string;
  to_account: string;
  amount: number;
  memo?: string;
  fee_plan?: string;
};

export function listTransfers(filter: TransferFilter = {}): Promise<Page<Transfer>> {
  return http.get(`/api/transfers${query(filter)}`);
}

export function createTransfer(body: NewTransfer): Promise<Transfer> {
  return http.post("/api/transfers", body);
}

export function reverseTransfer(id: string): Promise<Transfer> {
  return http.post(`/api/transfers/${id}/reverse`);
}

export type HoldFilter = Paging & { account_id?: string; status?: string };
export type NewHold = { account_id: string; amount: number; reason: string; days?: number };

export function listHolds(filter: HoldFilter = {}): Promise<Page<Hold>> {
  return http.get(`/api/holds${query(filter)}`);
}

export function placeHold(body: NewHold): Promise<Hold> {
  return http.post("/api/holds", body);
}

export function extendHold(id: string, days: number): Promise<Hold> {
  return http.post(`/api/holds/${id}/extend`, { days });
}

export function releaseHold(id: string): Promise<Hold> {
  return http.post(`/api/holds/${id}/release`);
}

export function captureHold(id: string, toAccount: string): Promise<Hold> {
  return http.post(`/api/holds/${id}/capture`, { to_account: toAccount });
}

export type FeePlanInput = Omit<FeePlan, "code" | "updated_at">;

export function listFeePlans(): Promise<{ items: FeePlan[] }> {
  return http.get("/api/fees");
}

export function quoteFee(code: string, amount: number): Promise<FeeQuote> {
  return http.get(`/api/fees/${code}/quote${query({ amount })}`);
}

export function saveFeePlan(code: string, body: FeePlanInput): Promise<FeePlan> {
  return http.put(`/api/fees/${code}`, body);
}

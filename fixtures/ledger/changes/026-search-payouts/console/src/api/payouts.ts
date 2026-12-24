import { download, http, query } from "./client";
import type { Page, Payout, PayoutBatch, PayoutQuote, Rate } from "./types";

export type PayoutFilter = {
  status?: string;
  account_id?: string;
  q?: string;
  limit?: number;
  offset?: number;
};

export type NewPayout = {
  account_id: string;
  amount: number;
  target_currency?: string;
  beneficiary: string;
  bank_account: string;
};

export type QuoteInput = { account_id: string; amount: number; target_currency: string };

export function listPayouts(filter: PayoutFilter = {}): Promise<Page<Payout>> {
  return http.get(`/api/payouts${query(filter)}`);
}

export function requestPayout(body: NewPayout): Promise<Payout> {
  return http.post("/api/payouts", body);
}

export function quotePayout(input: QuoteInput): Promise<PayoutQuote> {
  return http.get(`/api/payouts/quote${query(input)}`);
}

export function getPayout(id: string): Promise<Payout> {
  return http.get(`/api/payouts/${id}`);
}

export function approvePayout(id: string): Promise<Payout> {
  return http.post(`/api/payouts/${id}/approve`);
}

export function cancelPayout(id: string): Promise<Payout> {
  return http.post(`/api/payouts/${id}/cancel`);
}

export function failPayout(id: string, reason: string): Promise<Payout> {
  return http.post(`/api/payouts/${id}/fail`, { reason });
}

export function listBatches(
  filter: { limit?: number; offset?: number } = {},
): Promise<Page<PayoutBatch>> {
  return http.get(`/api/payout-batches${query(filter)}`);
}

export function createBatch(body: { currency: string; run_date?: string }): Promise<PayoutBatch> {
  return http.post("/api/payout-batches", body);
}

export function getBatch(id: string): Promise<PayoutBatch> {
  return http.get(`/api/payout-batches/${id}`);
}

export function sendBatch(id: string): Promise<PayoutBatch> {
  return http.post(`/api/payout-batches/${id}/send`);
}

export function downloadBatch(id: string, filename: string): Promise<void> {
  return download(`/api/payout-batches/${id}/export`, filename);
}

export function listRates(): Promise<{ items: Rate[] }> {
  return http.get("/api/rates");
}

export function saveRates(
  day: string,
  rates: Record<string, string>,
): Promise<{ items: Rate[] }> {
  return http.post("/api/rates", { day, rates });
}

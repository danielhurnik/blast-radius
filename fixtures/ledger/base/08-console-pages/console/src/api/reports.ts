import { download, http, query } from "./client";
import type { Activity, BankFile, BankLine, Page, Statement, StatementSummary } from "./types";

export function listStatements(accountId: string): Promise<{ items: StatementSummary[] }> {
  return http.get(`/api/statements${query({ account_id: accountId })}`);
}

export function getStatement(accountId: string, period: string): Promise<Statement> {
  return http.get(`/api/statements/${accountId}/${period}`);
}

export function downloadStatement(accountId: string, period: string): Promise<void> {
  return download(
    `/api/statements/${accountId}/${period}/csv`,
    `statement-${accountId}-${period}.csv`,
  );
}

export function listBankFiles(): Promise<{ items: BankFile[] }> {
  return http.get("/api/recon/files");
}

export function uploadBankFile(filename: string, content: string): Promise<BankFile> {
  return http.post("/api/recon/files", { filename, content });
}

export function getBankFile(id: string): Promise<BankFile> {
  return http.get(`/api/recon/files/${id}`);
}

export function matchLine(id: number, payoutId: string): Promise<BankLine> {
  return http.post(`/api/recon/lines/${id}/match`, { payout_id: payoutId });
}

export function ignoreLine(id: number): Promise<BankLine> {
  return http.post(`/api/recon/lines/${id}/ignore`);
}

export type ActivityFilter = {
  subject_type?: string;
  subject_id?: string;
  actor?: string;
  limit?: number;
  offset?: number;
};

export function listActivity(filter: ActivityFilter = {}): Promise<Page<Activity>> {
  return http.get(`/api/activity${query(filter)}`);
}

import type { AuditCheck, AuditEntry, DemoState, Neighbour, RetrieveRequest, RetrievalResult, RunEvent, RunSummary, SourceSlice, Span } from '@blast-radius/api-client';

/** What `tools/record.mjs` has written down while the demo played. Every answer is exactly what the API said. */
export interface Recording {
  /** Milliseconds since 1970, like every other time in here. */
  started: number;
  ended: number;
  /** What the demo runner said and when. `null` means that the API was down. */
  demo: { at: number; state: DemoState | null }[];
  events: RunEvent[];
  runs: RunSummary[];
  trace: Span[];
  audit: AuditEntry[];
  auditCheck: AuditCheck;
  searches: { request: Required<RetrieveRequest>; result: RetrievalResult }[];
  /** Whole files. */
  sources: SourceSlice[];
  neighbours: { file: string; symbol: string | null; found: Neighbour[] }[];
  /** By path: everything that was the same from beginning to end. */
  answers: Record<string, unknown>;
}

// Types and calls of the local API. `generated/` is made from the Python models, so a change there breaks this build
// until the page follows.
import createClient from 'openapi-fetch';
import type { paths, Problem } from './generated/schema';

export type * from './generated/schema';
export { followRun, type Connection } from './follow-run';

/** Looks `fetch` up for every call, so that a test can replace it. */
export const api = createClient<paths>({ baseUrl: '/', fetch: (request) => globalThis.fetch(request) });

/** The API said no. The message is a sentence for people. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, problem: Problem | undefined) {
    super(problem?.message ?? 'Blast Radius is not answering. Is it still running?');
    this.name = 'ApiError';
    this.status = status;
    this.code = problem?.error ?? 'unreachable';
  }
}

interface Reply<T> {
  data?: T;
  error?: Problem;
  response: Response;
}

/** Turns an answer into its data or an `ApiError`: `await unwrap(api.GET('/api/system'))`. */
export async function unwrap<T>(call: Promise<Reply<T>>): Promise<T> {
  let reply: Reply<T>;
  try {
    reply = await call;
  } catch {
    throw new ApiError(0, undefined);
  }
  if (!reply.response.ok) throw new ApiError(reply.response.status, reply.error);
  return reply.data as T;
}

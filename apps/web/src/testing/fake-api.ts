import { vi } from 'vitest';

export interface Call {
  route: string;
  body: unknown;
}

/** Answers requests by method and path, and records them: `fakeApi({ 'GET /api/audit': [] })`. Anything else is a 404. */
export function fakeApi(answers: Record<string, unknown>): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal('fetch', async (request: Request) => {
    const route = `${request.method} ${new URL(request.url).pathname}`;
    calls.push({ route, body: request.method === 'POST' ? await request.json() : undefined });
    const answer = answers[route];
    if (answer instanceof Response) return answer.clone();
    if (answer === undefined) return problem(404, 'not_found', `Nothing at ${route}.`);
    return Response.json(answer);
  });
  return calls;
}

export const problem = (status: number, error: string, message: string) => Response.json({ error, message }, { status });

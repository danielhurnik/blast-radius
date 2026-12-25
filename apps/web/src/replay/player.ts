import type { DemoState, RetrieveRequest, SourceSlice } from '@blast-radius/api-client';
import type { Recording } from './recording';

const NOT_HERE = 'This page plays a recording, so it cannot do that. On your own computer it can: the link is at the top.';
const ALL = ['lexical', 'vector', 'graph'];
const AT_ONCE = { active: false, taken_over: true };

/**
 * Stands in for the API: it gives the recorded answers at the recorded times. `now` runs like a clock, but in the time
 * of the recording, and stops at its end.
 */
export class Player {
  readonly #recording: Recording;
  readonly #clock: () => number;
  #offset: number;
  #takenOver = false;

  constructor(recording: Recording, clock: () => number = Date.now) {
    this.#recording = recording;
    this.#clock = clock;
    this.#offset = recording.started - clock();
  }

  get now(): number {
    return this.#takenOver ? this.#recording.ended : Math.min(this.#clock() + this.#offset, this.#recording.ended);
  }

  /** What the demo runner has said last, or `null` while the API is down. */
  get #said(): DemoState | null {
    return this.#recording.demo.findLast(({ at }) => at <= this.now)?.state ?? null;
  }

  get isDown(): boolean {
    return this.#said === null;
  }

  /** The events of a run from its first one up to now. */
  events(runId: string) {
    return this.#recording.events.filter((event) => event.run_id === runId && this.#hasHappened(event.ts));
  }

  answer(method: string, url: URL, body: unknown): Response {
    if (this.isDown) throw new TypeError('The API was down at this point.');
    return method === 'GET' ? this.#read(url) : this.#change(url.pathname, body);
  }

  #read({ pathname, searchParams }: URL): Response {
    const { audit, auditCheck, trace, runs, sources, neighbours, answers } = this.#recording;
    const rows = audit.filter(({ ts }) => this.#hasHappened(ts));
    if (pathname === '/api/demo') return Response.json({ ...this.#said, ...(this.#takenOver && AT_ONCE) });
    if (pathname === '/api/audit') return Response.json(rows);
    if (pathname === '/api/audit/check') return Response.json({ ...auditCheck, rows: rows.length });
    if (pathname === '/api/runs') return Response.json(this.now === this.#recording.ended ? runs : []);
    if (pathname.endsWith('/trace')) {
      return Response.json(trace.filter(({ started_at, ms }) => Date.parse(started_at) + (ms ?? 0) <= this.now));
    }
    if (pathname === '/api/source') {
      const file = sources.find((source) => source.file === searchParams.get('file'));
      if (file) return Response.json(cut(file, Number(searchParams.get('start')), Number(searchParams.get('end') ?? Infinity)));
    }
    if (pathname === '/api/neighbours') {
      const asked = [searchParams.get('file'), searchParams.get('symbol')];
      const known = neighbours.find(({ file, symbol }) => file === asked[0] && symbol === asked[1]);
      if (known) return Response.json(known.found);
    }
    return pathname in answers ? Response.json(answers[pathname]) : problem(404, 'not_recorded', NOT_HERE);
  }

  #change(path: string, body: unknown): Response {
    if (path === '/api/demo/take-over') {
      this.#takenOver = true;
      return Response.json({ ...this.#said, ...AT_ONCE });
    }
    const { searches, runs, events } = this.#recording;
    const { snapshot, ticket, channels = ALL } = body as Partial<Required<RetrieveRequest>>;
    if (path === '/api/retrieve') {
      const found = searches.find(({ request }) => request.ticket === ticket && request.snapshot === snapshot && request.channels.join() === channels.join());
      if (found) return Response.json(found.result);
    }
    const started = events.find((event) => event.type === 'run.started');
    if (path === '/api/runs' && started && started.ticket === ticket) {
      this.#offset = Date.parse(started.ts) - this.#clock();
      this.#takenOver = false;
      return Response.json(runs.find(({ id }) => id === started.run_id), { status: 202 });
    }
    return problem(409, 'recorded', NOT_HERE);
  }

  #hasHappened(ts: string): boolean {
    return Date.parse(ts) <= this.now;
  }
}

function cut(file: SourceSlice, start: number, end: number): SourceSlice {
  const lines = file.text.split('\n').slice(start - 1, end);
  return { ...file, start_line: start, end_line: start + Math.max(lines.length, 1) - 1, text: lines.join('\n') };
}

const problem = (status: number, error: string, message: string) => Response.json({ error, message }, { status });

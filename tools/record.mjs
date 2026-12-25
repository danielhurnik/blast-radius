// Writes down what the API says while the demo plays, for the page that is published as a recording. The recording holds
// nothing but the demo repository, one run and the evals. `apps/web/src/replay` plays it.
import { setTimeout as pause } from 'node:timers/promises';

const ALL = ['lexical', 'vector', 'graph'];
const FEWER = [['lexical', 'vector'], ['lexical', 'graph'], ['vector', 'graph'], ['lexical'], ['vector']];
const LOOK_EVERY_MS = 100;
const LINES_AT_ONCE = 400; // the API gives no more

export class Recorder {
  #url;
  #demo = [];
  #rest;

  constructor(url) {
    this.#url = url;
  }

  /** What the demo runner has said last, `null` while the API is down. */
  get last() {
    return this.#demo.at(-1)?.state ?? null;
  }

  /** The demo runner has said its last sentence. After a restart of the API it is not active either, but has no beat. */
  get isOver() {
    return this.last !== null && !this.last.active && this.last.beat !== '';
  }

  /** Listens to the demo runner until it is done, or until `hasStopped` says that it has ended without a word. */
  async listen(hasStopped) {
    while (!hasStopped() && !this.isOver) {
      this.#note(await fetch(`${this.#url}/api/demo`).then((reply) => reply.json(), () => null));
      await pause(LOOK_EVERY_MS);
    }
  }

  #note(state) {
    const before = this.#demo.at(-1);
    if (before && JSON.stringify(before.state) === JSON.stringify(state)) return;
    this.#demo.push({ at: Date.now(), state });
    // From here on the run is over, and the models have time for the searches.
    if (state?.beat === 'audit') this.#rest = this.#ask(state.run_id);
  }

  async finish() {
    if (!this.#rest) throw new Error('The demo has ended before its run was approved.');
    const rest = await this.#rest;
    const spoken = this.#demo.slice(this.#demo.findIndex(({ state }) => state?.beat === 'ticket'));
    return { started: spoken[0].at, ended: Date.now(), demo: spoken, ...rest };
  }

  async #ask(runId) {
    const [system, agent, tickets, snapshots, evals, run, auditCheck, audit, runs] = await Promise.all(
      ['system', 'agent', 'demo/tickets', 'snapshots', 'evals', `runs/${runId}`, 'audit/check', 'audit', 'runs'].map((path) => this.#get(path)),
    );
    const events = await this.#events(runId);
    const { snapshot, ticket } = events.find(({ type }) => type === 'run.started');
    const searches = [];
    const search = async (text, channels) => {
      const request = { snapshot, ticket: text, channels };
      searches.push({ request, result: await this.#fetch('retrieve', { method: 'POST', body: JSON.stringify(request), headers: { 'content-type': 'application/json' } }) });
    };
    for (const channels of FEWER) await search(ticket, channels);
    for (const { plain, developer } of tickets) {
      await search(plain, ALL);
      await search(developer, ALL);
    }
    const { sources, neighbours } = await this.#code(snapshot, searches, events);
    return {
      events,
      runs,
      trace: await this.#get(`runs/${runId}/trace`),
      audit,
      auditCheck,
      searches,
      sources,
      neighbours,
      answers: {
        '/api/system': system,
        '/api/agent': agent,
        '/api/demo/tickets': tickets,
        '/api/snapshots': snapshots,
        '/api/ingests/latest': null,
        '/api/evals': evals,
        [`/api/runs/${runId}`]: run,
      },
      brief: { runId, markdown: await fetch(`${this.#url}/api/runs/${runId}/brief.md`).then((reply) => reply.text()) },
    };
  }

  /** Every file that somebody can get to by clicking: what was found, what is next to it, and so on. */
  async #code(snapshot, searches, events) {
    const found = [...searches.map(({ result }) => result), events.find(({ type }) => type === 'retrieval.ready')];
    const places = new Map();
    const add = (file, symbol) => places.set(`${file} ${symbol ?? ''}`, { file, symbol: symbol ?? null });
    for (const { evidence, ranked = [] } of found) {
      for (const { file, symbol } of evidence) add(file, symbol);
      for (const { file, path } of ranked) add(file, path.at(-1)?.symbol);
      for (const { file } of [...evidence, ...ranked]) add(file, null);
    }
    const neighbours = [];
    // Grows while it is walked through.
    for (const { file, symbol } of places.values()) {
      const query = new URLSearchParams({ snapshot, file, ...(symbol && { symbol }) });
      const next = await this.#get(`neighbours?${query}`);
      neighbours.push({ file, symbol, found: next });
      for (const { file } of next) add(file, null);
    }
    const sources = [];
    for (const file of new Set([...places.values()].map(({ file }) => file))) {
      sources.push(await this.#wholeFile(snapshot, file));
    }
    return { sources, neighbours };
  }

  async #wholeFile(snapshot, file) {
    const parts = [];
    for (let start = 1; parts.length === 0 || parts.at(-1).end_line === start - 1; start += LINES_AT_ONCE) {
      const part = await this.#get(`source?${new URLSearchParams({ snapshot, file, start, end: start + LINES_AT_ONCE - 1 })}`);
      if (parts.length > 0 && part.text === '') break;
      parts.push(part);
    }
    return { ...parts[0], end_line: parts.at(-1).end_line, text: parts.map(({ text }) => text).join('\n') };
  }

  async #events(runId) {
    const reply = await fetch(`${this.#url}/api/runs/${runId}/events`);
    const text = await reply.text();
    return [...text.matchAll(/^data: ?(.*)$/gm)].map(([, data]) => JSON.parse(data));
  }

  #get = (path) => this.#fetch(path);

  async #fetch(path, options) {
    for (let attempt = 1; ; attempt++) {
      const reply = await fetch(`${this.#url}/api/${path}`, options);
      if (reply.ok) return reply.json();
      if (attempt === 5) throw new Error(`/api/${path} answered ${reply.status}: ${await reply.text()}`);
      await pause(500);
    }
  }
}

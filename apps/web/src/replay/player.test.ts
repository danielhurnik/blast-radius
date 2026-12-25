import { followRun, type DemoState, type RunEvent, type Span } from '@blast-radius/api-client';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { evidence, log, RUN } from '../testing/run-log';
import { Player } from './player';
import type { Recording } from './recording';
import { streamOf } from './stand-in';

const START = Date.UTC(2026, 0, 5, 9, 0, 0);
const second = (n: number) => START + n * 1000;
const said = (caption: string): DemoState => ({ active: true, beat: caption, caption, run_id: RUN, show: 'run', taken_over: false });
const span = (span_id: string, from: number, ms: number) => ({ span_id, started_at: new Date(second(from)).toISOString(), ms }) as Span;

// One event in every second. The API is down in the third one.
const RECORDING = {
  started: START,
  ended: second(5),
  demo: [
    { at: START, state: said('It starts.') },
    { at: second(2), state: null },
    { at: second(3), state: said('It is back.') },
  ],
  events: log(
    { type: 'run.queued', ahead: 0 },
    { type: 'run.started', ticket: 'Round it.', snapshot: 'shop@1' } as never,
    { type: 'step.started' } as never,
    { type: 'step.finished' } as never,
    { type: 'run.finished' } as never,
  ),
  runs: [{ id: RUN }],
  trace: [span('short', 0, 500), span('long', 0, 4_500)],
  audit: [{ seq: 1, ts: new Date(second(1)).toISOString() }, { seq: 2, ts: new Date(second(4)).toISOString() }],
  auditCheck: { intact: true, rows: 2, head: 'ab', broken_at: null },
  searches: [
    { request: { snapshot: 'shop@1', ticket: 'Round it.', channels: ['lexical'] }, result: { evidence: [evidence('E01', 'a.py')] } },
    { request: { snapshot: 'shop@1', ticket: 'Round it.', channels: ['lexical', 'vector', 'graph'] }, result: { evidence: [] } },
  ],
  sources: [{ file: 'a.py', start_line: 1, end_line: 4, language: 'python', text: 'one\ntwo\nthree\nfour' }],
  neighbours: [{ file: 'a.py', symbol: null, found: [] }],
  answers: { '/api/agent': { nodes: [] } },
} as unknown as Recording;

let player: Player;

beforeEach(() => {
  vi.useFakeTimers({ now: Date.UTC(2030, 5, 1) });
  player = new Player(RECORDING);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const get = async (path: string): Promise<unknown> => player.answer('GET', new URL(path, 'http://page'), undefined).json();
const post = (path: string, body: unknown) => player.answer('POST', new URL(path, 'http://page'), body);

test('its clock shows the time of the recording and stops at the end', () => {
  expect(player.now).toBe(START);
  vi.advanceTimersByTime(1_500);
  expect(player.now).toBe(START + 1_500);
  vi.advanceTimersByTime(60_000);
  expect(player.now).toBe(second(5));
});

test('nothing is known before it has happened', async () => {
  vi.advanceTimersByTime(1_000);
  expect(await get('/api/demo')).toMatchObject({ caption: 'It starts.' });
  expect(await get(`/api/runs/${RUN}/trace`)).toMatchObject([{ span_id: 'short' }]);
  expect(await get('/api/audit')).toHaveLength(1);
  expect(await get('/api/audit/check')).toMatchObject({ intact: true, rows: 1 });
  expect(await get('/api/runs')).toEqual([]);
  vi.advanceTimersByTime(4_000);
  expect(await get('/api/demo')).toMatchObject({ caption: 'It is back.' });
  expect(await get(`/api/runs/${RUN}/trace`)).toHaveLength(2);
  expect(await get('/api/audit/check')).toMatchObject({ rows: 2 });
  expect(await get('/api/runs')).toHaveLength(1);
});

test('the events come one after the other, and the connection is lost while the API was down', () => {
  const seen: (RunEvent['type'] | string)[] = [];
  vi.stubGlobal('EventSource', streamOf(player));
  followRun(RUN, { onEvent: ({ type }) => seen.push(type), onConnection: (state) => seen.push(state) });
  vi.advanceTimersByTime(1_100);
  expect(seen).toEqual(['connecting', 'open', 'run.queued', 'run.started']);
  vi.advanceTimersByTime(1_000);
  expect(seen.slice(4)).toEqual(['reconnecting']);
  expect(() => post('/api/demo/take-over', {})).toThrow(TypeError);
  vi.advanceTimersByTime(5_000);
  expect(seen.slice(5)).toEqual(['open', 'step.started', 'step.finished', 'run.finished', 'ended']);
});

test('whoever takes over sees the end at once and is left alone', async () => {
  expect(await post('/api/demo/take-over', {}).json()).toMatchObject({ active: false, taken_over: true });
  expect(player.now).toBe(second(5));
  expect(player.events(RUN)).toHaveLength(5);
  expect(await get('/api/demo')).toMatchObject({ active: false, taken_over: true });
});

test('the recorded ticket plays again, any other one is refused with a reason', async () => {
  vi.advanceTimersByTime(60_000);
  const other = post('/api/runs', { snapshot: 'shop@1', ticket: 'Something else.' });
  expect([other.status, await other.json()]).toMatchObject([409, { message: expect.stringContaining('recording') as string }]);
  expect(player.now).toBe(second(5));
  expect(await post('/api/runs', { snapshot: 'shop@1', ticket: 'Round it.' }).json()).toEqual({ id: RUN });
  expect(player.now).toBe(second(1));
});

test('a search is answered if exactly that one was recorded', async () => {
  const search = { snapshot: 'shop@1', ticket: 'Round it.', channels: ['lexical'] };
  expect(await post('/api/retrieve', search).json()).toMatchObject({ evidence: [{ id: 'E01' }] });
  expect(await post('/api/retrieve', { ...search, channels: undefined }).json()).toEqual({ evidence: [] });
  expect(post('/api/retrieve', { ...search, channels: ['vector'] }).status).toBe(409);
});

test('source files are cut like the API does it', async () => {
  expect(await get('/api/source?file=a.py&start=2&end=3')).toMatchObject({ start_line: 2, end_line: 3, text: 'two\nthree' });
  expect(await get('/api/source?file=a.py&start=3&end=90')).toMatchObject({ start_line: 3, end_line: 4, text: 'three\nfour' });
  expect(await get('/api/neighbours?file=a.py')).toEqual([]);
  expect(await get('/api/neighbours?file=b.py')).toMatchObject({ error: 'not_recorded' });
  expect(await get('/api/agent')).toEqual({ nodes: [] });
});

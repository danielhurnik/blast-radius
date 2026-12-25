import type { Span } from '@blast-radius/api-client';
import { describe, expect, it } from 'vitest';
import { timelineOf } from './timeline';

const NOON = Date.UTC(2026, 0, 5, 12);

function span(span_id: string, parent_id: string | null, from: number, ms: number | null, kind: Span['kind'] = 'step'): Span {
  const started_at = new Date(NOON + from).toISOString();
  return { span_id, parent_id, trace_id: 't', run_id: 'r', name: span_id, kind, started_at, ms, status: 'ok', attributes: {} };
}

describe('timelineOf', () => {
  it('puts children below their parents', () => {
    const { bars } = timelineOf([span('query', 'search', 20, 10), span('run', null, 0, 100, 'run'), span('search', 'run', 0, 40), span('plan', 'run', 50, 50)], NOON);
    expect(bars.map((bar) => [bar.span.span_id, bar.depth])).toEqual([['run', 0], ['search', 1], ['query', 2], ['plan', 1]]);
  });

  it('cuts out the hours in which the brief waited', () => {
    const hour = 3_600_000;
    const { bars, pauses, workMs } = timelineOf([span('run', null, 0, hour + 1000, 'run'), span('a', 'run', 0, 1000), span('b', 'run', hour, 1000)], NOON);
    expect(workMs).toBe(2000);
    expect(pauses).toEqual([{ at: expect.closeTo(0.5), ms: hour - 1000 }]);
    const [run, a, b] = bars;
    expect([run!.from, run!.to, b!.to]).toEqual([0, 1, 1].map((share) => expect.closeTo(share)));
    expect(a!.to - a!.from).toBeCloseTo(0.49);
  });

  it('lets an open span grow until now', () => {
    const { bars } = timelineOf([span('a', null, 0, 1000), span('b', null, 1000, null)], NOON + 2000);
    expect(bars[1]).toMatchObject({ from: expect.closeTo(0.5), to: expect.closeTo(1) });
  });

  it('keeps a span whose parent has not been stored', () => {
    expect(timelineOf([span('lost', 'nowhere', 0, 5)], NOON).bars).toHaveLength(1);
    expect(timelineOf([], NOON)).toEqual({ bars: [], pauses: [], workMs: 0 });
  });
});

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { followRun, type Connection } from './follow-run';
import type { RunEvent } from './generated/schema';

/** What a browser's EventSource does, minus the network. */
class FakeSource {
  static readonly CLOSED = 2;
  readyState = 1;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: ((message: { data: string }) => void) | null = null;

  send(seq: number, type: RunEvent['type']) {
    this.onmessage?.({ data: JSON.stringify({ seq, type }) });
  }

  close() {
    this.readyState = FakeSource.CLOSED;
  }
}

let source: FakeSource;
let events: number[];
let states: Connection[];

beforeEach(() => {
  vi.stubGlobal('EventSource', FakeSource);
  source = new FakeSource();
  events = [];
  states = [];
});

const follow = () =>
  followRun('a/b', { onEvent: (event) => events.push(event.seq), onConnection: (state) => states.push(state) }, (url) => {
    expect(url).toBe('/api/runs/a%2Fb/events');
    return source as unknown as EventSource;
  });

describe('followRun', () => {
  it('stops after the last event, or the browser would connect again for ever', () => {
    follow();
    source.onopen?.();
    source.send(1, 'run.started');
    source.send(2, 'run.finished');
    expect(events).toEqual([1, 2]);
    expect(source.readyState).toBe(FakeSource.CLOSED);
    expect(states).toEqual(['connecting', 'open', 'ended']);
  });

  it('survives a restart of the server without losing or doubling events', () => {
    follow();
    source.send(1, 'run.started');
    source.readyState = 0; // the browser is trying again by itself
    source.onerror?.();
    source.onopen?.();
    source.send(1, 'run.started');
    source.send(2, 'step.started');
    expect(events).toEqual([1, 2]);
    expect(states).toEqual(['connecting', 'reconnecting', 'open']);
  });

  it('treats "nothing more to send" as the end and not as a failure', () => {
    follow();
    source.close();
    source.onerror?.();
    expect(states).toEqual(['connecting', 'ended']);
  });

  it('goes quiet when the page leaves', () => {
    const stop = follow();
    stop();
    expect(source.readyState).toBe(FakeSource.CLOSED);
  });
});

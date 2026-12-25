import type { RunEvent } from './generated/schema';

/** `reconnecting` is normal: the demo kills the API on purpose, and the stream continues where it stopped. */
export type Connection = 'connecting' | 'open' | 'reconnecting' | 'ended';

const LAST = new Set<RunEvent['type']>(['run.finished', 'run.failed', 'run.cancelled']);

interface Follower {
  onEvent: (event: RunEvent) => void;
  onConnection?: (state: Connection) => void;
}

/**
 * Sends every event of a run, first those that have already happened. The browser reconnects by itself and says which
 * event it saw last, so nothing is lost or doubled. Returns a function that stops.
 */
export function followRun(
  runId: string,
  { onEvent, onConnection }: Follower,
  open: (url: string) => EventSource = (url) => new EventSource(url),
): () => void {
  const source = open(`/api/runs/${encodeURIComponent(runId)}/events`);
  let seen = 0;

  const end = () => {
    source.close();
    onConnection?.('ended');
  };

  onConnection?.('connecting');
  source.onopen = () => onConnection?.('open');
  source.onerror = () => {
    // Closed means that the server has nothing more to say (204). Otherwise the browser is already trying again.
    if (source.readyState === EventSource.CLOSED) end();
    else onConnection?.('reconnecting');
  };
  source.onmessage = (message: MessageEvent<string>) => {
    const event = JSON.parse(message.data) as RunEvent;
    if (event.seq <= seen) return;
    seen = event.seq;
    onEvent(event);
    if (LAST.has(event.type)) end();
  };
  return () => source.close();
}

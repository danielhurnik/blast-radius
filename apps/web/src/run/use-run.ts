import { followRun, type Connection, type RunEvent } from '@blast-radius/api-client';
import { useEffect, useState } from 'react';
import { NEW_RUN, replay, type RunState } from './state';

interface FollowedRun {
  state: RunState;
  events: RunEvent[];
  connection: Connection;
  /** Whether the newest event has just happened. An old run is replayed at once and must not be animated. */
  live: boolean;
}

const NOTHING: FollowedRun = { state: NEW_RUN, events: [], connection: 'connecting', live: false };
const FRESH_MS = 5_000;
const COLLECT_MS = 40;

/**
 * Follows a run from its first event. Events that arrive together are applied together, so a replay draws once.
 * A component that uses this has to be keyed by the run, or it would mix two of them.
 */
export function useRun(runId: string): FollowedRun {
  const [run, setRun] = useState(NOTHING);

  useEffect(() => {
    let arrived: RunEvent[] = [];
    let timer: ReturnType<typeof setTimeout> | undefined;

    const apply = () => {
      const news = arrived;
      arrived = [];
      timer = undefined;
      const live = Date.now() - Date.parse(news.at(-1)!.ts) < FRESH_MS;
      setRun((before) => ({ ...before, state: replay(news, before.state), events: [...before.events, ...news], live }));
    };

    const stop = followRun(runId, {
      onEvent: (event) => {
        arrived.push(event);
        timer ??= setTimeout(apply, COLLECT_MS);
      },
      onConnection: (connection) => setRun((before) => ({ ...before, connection })),
    });
    return () => {
      clearTimeout(timer);
      stop();
    };
  }, [runId]);

  return run;
}

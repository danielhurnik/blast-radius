import type { Connection } from '@blast-radius/api-client';
import { count, short } from '@blast-radius/ui';
import type { ReactNode } from 'react';
import { RECORDED } from '../replay/recorded';
import type { RunState } from './state';

interface ProvenanceLineProps {
  runId: string;
  state: RunState;
  connection: Connection;
  /** What can be done with the run as a whole. */
  children: ReactNode;
}

/** Always says where the answers come from. Canned ones get a band that cannot be overlooked, on every screenshot too. */
export function ProvenanceLine({ runId, state, connection, children }: ProvenanceLineProps) {
  const { origin, restarts } = state;
  const speed = state.output.findLast((call) => call.tokensPerSecond !== null)?.tokensPerSecond ?? state.brief?.provenance.tokens_per_second;
  const scripted = origin?.provider === 'scripted';
  return (
    <>
      {scripted && (
        <p className="bg-hazard-ink px-5 py-1.5 font-semibold text-panel print:border-2 print:border-hazard-ink print:bg-transparent print:text-hazard-ink">SCRIPTED. No model was used. Every answer on this page is canned.</p>
      )}
      <div className="flex flex-wrap items-center gap-x-5 gap-y-0.5 border-b border-line px-5 py-1.5 font-mono text-[13px] text-ink-soft print:hidden">
        {origin && !scripted && (
          <span>
            <strong className="font-semibold text-ink">{RECORDED ? 'RECORDED' : 'LIVE'}</strong> {origin.model} {origin.model_digest && short(origin.model_digest)}
          </span>
        )}
        {speed != null && !scripted && <span>{Math.round(speed)} tokens/s</span>}
        {origin && <span>{origin.snapshot}</span>}
        <span>run {runId.slice(0, 8)}</span>
        {restarts > 0 && <span className="text-ink">API restarted {restarts === 1 ? 'once' : count(restarts, 'time')}, nothing lost</span>}
        <span role="status" className="text-hazard-ink">
          {connection === 'reconnecting' && 'Connection lost. Trying again.'}
        </span>
        <div className="ml-auto flex flex-wrap items-center gap-x-5 font-sans">{children}</div>
      </div>
    </>
  );
}

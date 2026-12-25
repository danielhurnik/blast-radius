import type { AuditEntry } from '@blast-radius/api-client';
import { date, Notice, short, Sign } from '@blast-radius/ui';
import { Link } from 'react-router';
import { useAuditCheck } from '../api/queries';

const EVENTS: Record<AuditEntry['event'], string> = {
  'run.created': 'Run started',
  'signoff.approve': 'Brief approved',
  'signoff.bounce': 'Brief sent back',
  'run.approved': 'Run ended, approved',
  'run.closed': 'Run ended without approval',
  'run.cancelled': 'Run cancelled',
  'run.failed': 'Run failed',
  'run.purged': 'Run deleted',
};

const ACTORS: Record<AuditEntry['actor_kind'], string> = {
  human: 'Person',
  cli: 'Command line',
  autopilot: 'Autopilot',
  eval: 'Eval',
  a2a: 'Another agent',
  system: 'Engine',
};

export function AuditTable({ entries, withRun = false }: { entries: AuditEntry[]; withRun?: boolean }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-left text-[13px]">
        <thead className="label-caps text-ink-soft">
          <tr>
            {['No.', 'When', 'What', 'Who', 'Reason', 'Brief', ...(withRun ? ['Run'] : []), 'Hash of this row'].map((name) => (
              <th key={name} scope="col" className="py-1 pr-4 font-medium whitespace-nowrap">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {entries.map((entry) => (
            <tr key={entry.seq} className="border-t border-line align-baseline">
              <td className="py-1.5 pr-4 font-mono text-ink-soft">{entry.seq}</td>
              <td className="py-1.5 pr-4 whitespace-nowrap">{date(entry.ts)}</td>
              <td className="py-1.5 pr-4 font-medium whitespace-nowrap">
                {EVENTS[entry.event]}
                {entry.acknowledged_unresolved && <span className="text-hazard-ink"> although the check objected</span>}
              </td>
              <td className="py-1.5 pr-4">
                {ACTORS[entry.actor_kind]}, account {entry.os_user}
                {entry.claimed_name && ` (says: ${entry.claimed_name})`}
              </td>
              <td className="max-w-80 py-1.5 pr-4">{entry.feedback}</td>
              <td className="py-1.5 pr-4 font-mono whitespace-nowrap">{entry.brief_sha256 && short(entry.brief_sha256)}</td>
              {withRun && (
                <td className="py-1.5 pr-4 font-mono whitespace-nowrap">
                  <Link to={`/runs/${entry.run_id}`} className="underline">
                    {entry.run_id.slice(0, 8)}
                  </Link>
                </td>
              )}
              <td className="py-1.5 font-mono whitespace-nowrap text-ink-soft">{short(entry.hash)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Whether the whole log still fits together, recomputed row by row on every request. */
export function ChainState() {
  const { data } = useAuditCheck();
  if (!data) return null;
  if (!data.intact) {
    return (
      <Notice tone="problem" title={`The chain is broken at row ${data.broken_at}`}>
        That row or one before it was changed after it had been written. Everything from there on proves nothing.
      </Notice>
    );
  }
  return (
    <p className="flex items-baseline gap-2">
      <Sign condition="good" />
      <span>
        The chain is intact over {data.rows} rows. Each row contains the hash of the one before it, so no row can be changed, removed or
        inserted without breaking all that follow.
      </span>
    </p>
  );
}

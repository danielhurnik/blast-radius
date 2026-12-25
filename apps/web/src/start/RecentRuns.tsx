import type { RunSummary } from '@blast-radius/api-client';
import { date, Notice, Sign, type Condition } from '@blast-radius/ui';
import { Link } from 'react-router';
import { messageOf, useRuns } from '../api/queries';

const STATUS: Record<RunSummary['status'], [sign: Condition, text: string]> = {
  queued: ['none', 'Waiting for its turn'],
  running: ['busy', 'Running'],
  awaiting_signoff: ['busy', 'Waiting for a decision'],
  approved: ['good', 'Approved'],
  closed: ['none', 'Ended without approval'],
  failed: ['bad', 'Failed'],
  cancelled: ['none', 'Cancelled'],
};

export function RecentRuns() {
  const { data: runs, error } = useRuns();
  return (
    <section aria-label="Runs">
      <h2 className="mb-2 text-lg font-semibold">Runs</h2>
      {error && <Notice tone="problem" title={messageOf(error)} />}
      {runs?.length === 0 && (
        <Notice title="Nothing has run yet">Start with the ticket on the left. The model needs about half a minute for a brief.</Notice>
      )}
      <ul>
        {runs?.map(({ id, title, status, created_at, provider }) => {
          const [sign, text] = STATUS[status];
          return (
            <li key={id} className="border-t border-line py-2">
              <Link to={`/runs/${id}`} className="font-medium hover:underline">
                {title}
              </Link>
              <p className="flex items-center gap-1.5 text-[13px] text-ink-soft">
                <Sign condition={sign} />
                {text}, {date(created_at)}
                {provider === 'scripted' && ', scripted'}
              </p>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

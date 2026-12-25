import type { Plan } from '@blast-radius/api-client';
import { count } from '@blast-radius/ui';
import type { PlanChanges } from '../draft';
import { EvidenceLink } from '../EvidenceLink';
import { Prose } from './Prose';

const CHANGE = { new: 'New', reworded: 'Changed', same: null };

export function PlanSteps({ plan, changes }: { plan: Plan | undefined; changes: PlanChanges | null }) {
  if (!plan) return null;
  return (
    <>
      <ol className="flex flex-col gap-3">
        {plan.steps.map(({ n, action, evidence_ids }) => {
          const change = CHANGE[changes?.steps.get(n) ?? 'same'];
          return (
            <li key={n} className={`grid grid-cols-[2.25rem_1fr] gap-x-2 ${change ? 'border-l-2 border-ink -ml-3 pl-2.5' : ''}`}>
              <span className="font-mono text-ink-soft">{n}</span>
              <div>
                <p className="max-w-prose">
                  <Prose>{action}</Prose>
                </p>
                <p className="flex flex-wrap gap-x-2 text-[13px] text-ink-soft">
                  {evidence_ids.map((id) => (
                    <EvidenceLink key={id} id={id} />
                  ))}
                  {change && <span className="font-medium text-ink">{change} in this revision</span>}
                </p>
              </div>
            </li>
          );
        })}
      </ol>
      {changes && changes.removed.length > 0 && (
        <details className="mt-3 text-[13px] text-ink-soft">
          <summary className="cursor-pointer">{count(changes.removed.length, 'step')} of the last revision dropped</summary>
          <ul className="mt-1 flex flex-col gap-1 pl-4">
            {changes.removed.map((step) => (
              <li key={step.n} className="line-through">
                {step.action}
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}

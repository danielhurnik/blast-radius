import type { CriticFinding } from '@blast-radius/api-client';
import { workingStep, type RunState } from '../state';
import { Prose } from './Prose';

/** What the check has found. It is a program and not a model: it looks every name up in the code graph. */
export function CheckNotes({ state }: { state: RunState }) {
  const ofThisRevision = state.plans.filter((version) => version.revision === state.steps.plan.revision);
  const sentBack = ofThisRevision.filter((version) => version.report?.action === 'revise');
  const last = ofThisRevision.at(-1)?.report;
  const open = last && last.action !== 'revise' ? last.findings : [];

  return (
    <>
      {sentBack.map(({ attempt, report }) => (
        <Note key={attempt} title={`The check sent plan ${attempt} back`} findings={report!.findings.filter(({ severity }) => severity === 'blocking')} />
      ))}
      {open.length > 0 && (
        <Note
          title={last!.action === 'give_up' ? 'The check still objects and has given up' : 'For the reviewer to know'}
          findings={open}
          quiet={last!.action === 'accept'}
        />
      )}
      {workingStep(state) === 'critic' && <p className="mt-3 text-[13px] text-ink-soft">Looking up every name in the code graph.</p>}
    </>
  );
}

function Note({ title, findings, quiet = false }: { title: string; findings: CriticFinding[]; quiet?: boolean }) {
  return (
    <div className={`mt-4 border-l-2 px-3 py-2 text-[13px] ${quiet ? 'border-line' : 'border-hazard bg-hazard-wash'}`}>
      <p className={`font-semibold ${quiet ? '' : 'text-hazard-ink'}`}>{title}</p>
      <ul>
        {findings.map((finding, index) => (
          <li key={index}>
            <Prose>{finding.message}</Prose>
            {finding.injected && <strong className="font-semibold"> This mistake was planted by the demo.</strong>}
          </li>
        ))}
      </ul>
    </div>
  );
}

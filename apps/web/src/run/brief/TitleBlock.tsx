import type { Brief, SignoffDecided } from '@blast-radius/api-client';
import { date, duration, short, Sign } from '@blast-radius/ui';
import type { ReactNode } from 'react';
import type { RunState } from '../state';

/** The corner of a technical drawing that says who drew it, who checked it and who approved it. */
export function TitleBlock({ state, brief }: { state: RunState; brief: Brief | null }) {
  const approval = state.decisions.findLast((decision) => decision.decision === 'approve');
  return (
    <dl className="break-inside-avoid border-t-2 border-ink text-[13px] leading-snug print:border-2">
      <Row title="Drawn">{brief ? <Drawn brief={brief} /> : <Pending>{undrawn(state)}</Pending>}</Row>
      <Row title="Checked">{brief ? <Checked brief={brief} /> : <Pending />}</Row>
      <Row title="Approved">{approval ? <Approved decision={approval} /> : <Pending>{UNSIGNED[state.status]}</Pending>}</Row>
      <div className="grid grid-cols-2 border-t border-line font-mono text-ink-soft">
        <p className="border-r border-line px-3 py-2">{state.origin?.snapshot}</p>
        <p className="px-3 py-2">{brief && `Revision ${brief.revision}, ${short(brief.sha256)}`}</p>
      </div>
    </dl>
  );
}

const UNSIGNED: Partial<Record<RunState['status'], string>> = {
  awaiting_signoff: 'Waiting for a decision',
  closed: 'Not approved. It was sent back as often as allowed.',
  cancelled: 'Not approved. The run was cancelled.',
  failed: 'Not approved. The run has failed.',
};

function undrawn({ status, origin }: RunState): string {
  if (status === 'failed' || status === 'cancelled') return 'Not finished';
  if (!origin) return '';
  return origin.provider === 'scripted' ? 'Scripted answers are being filled in' : `${origin.model} is at work`;
}

function Row({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="grid min-h-12 grid-cols-[6.5rem_1fr] border-t border-line first:border-t-0">
      <dt className="label-caps border-r border-line px-3 py-2 text-ink-soft">{title}</dt>
      <dd className="px-3 py-2">{children}</dd>
    </div>
  );
}

const Pending = ({ children }: { children?: ReactNode }) => <span className="text-ink-soft">{children}</span>;

function Drawn({ brief: { provenance } }: { brief: Brief }) {
  if (provenance.provider === 'scripted') {
    return <strong className="font-semibold text-hazard-ink">Scripted answers. No model was used.</strong>;
  }
  return (
    <>
      <p className="font-mono">
        {provenance.model} {provenance.model_digest && short(provenance.model_digest)}, seed {provenance.seed}
      </p>
      <p className="text-ink-soft">
        {provenance.input_tokens.toLocaleString('en-GB')} tokens read, {provenance.output_tokens.toLocaleString('en-GB')} written in{' '}
        {duration(provenance.ms)}
      </p>
    </>
  );
}

function Checked({ brief: { critic, check_status } }: { brief: Brief }) {
  const passed = check_status === 'passed';
  return (
    <>
      <p className={`flex items-center gap-1.5 font-semibold ${passed ? 'text-clear' : 'text-hazard-ink'}`}>
        <Sign condition={passed ? 'good' : 'bad'} />
        {passed ? 'Passed' : 'Unresolved: the check still objects'}
      </p>
      <p className="text-ink-soft">
        {critic.names_verified} of {critic.names_checked} names exist in this commit, {critic.dependents_examined} of {critic.dependents_total}{' '}
        direct users examined
      </p>
    </>
  );
}

function Approved({ decision }: { decision: SignoffDecided }) {
  return (
    <>
      <p className="flex items-center gap-1.5 font-semibold text-clear">
        <Sign condition="good" />
        {nameOf(decision)}
      </p>
      <p className="text-ink-soft">
        {date(decision.ts)}, audit entry <span className="font-mono">{short(decision.audit_hash)}</span>
      </p>
    </>
  );
}

/** Never lets the demo or another program pass for a person. */
function nameOf({ actor_kind, claimed_name }: SignoffDecided): string {
  if (actor_kind === 'human') return claimed_name ? `${claimed_name} (name not verified)` : 'A person at this computer';
  if (actor_kind === 'cli') return 'From the command line';
  return { autopilot: 'Autopilot, not a person', eval: 'Eval run, not a person', a2a: 'Another agent, not a person', system: 'The engine' }[actor_kind];
}

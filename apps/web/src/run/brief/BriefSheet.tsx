import type { Brief, Plan } from '@blast-radius/api-client';
import { ROLES } from '@blast-radius/impact-map';
import { count, Notice, Path } from '@blast-radius/ui';
import type { ReactNode } from 'react';
import { compare, judgementsOf, planOf, type Judgement } from '../draft';
import { EvidenceLink } from '../EvidenceLink';
import type { RunState } from '../state';
import { CheckNotes } from './CheckNotes';
import { PlanSteps } from './PlanSteps';
import { Prose } from './Prose';
import { TitleBlock } from './TitleBlock';

/** The impact brief: what the reviewer reads, sends back or signs. It fills up while the model writes. */
export function BriefSheet({ state }: { state: RunState }) {
  const judgements = judgementsOf(state);
  const by = (role: Judgement['role']) => judgements.filter((judgement) => judgement.role === role);
  const notSorted = by(null).filter(({ why }) => why !== '');
  const shown = planOf(state);
  const current = state.brief && state.waiting === null && state.steps.plan.revision > state.brief.revision ? null : state.brief;
  const nothingToDo = state.impacts !== null && by('edit').length + by('check').length === 0;

  return (
    <article className="bg-panel text-[15px] leading-[1.55]">
      <div className="px-7 pt-6 pb-8">
        <p className="label-caps text-ink-soft">Impact brief{state.steps.plan.revision > 1 && `, revision ${state.steps.plan.revision}`}</p>
        <h1 className="mt-1 text-xl leading-snug font-semibold text-balance">{state.origin?.title ?? 'Waiting for its turn'}</h1>
        <Feedback state={state} />

        <Section title="May have to change" show={notSorted.length > 0}>
          <Judgements items={notSorted} />
        </Section>
        <Section title="Most likely to change" show={by('edit').length > 0}>
          <Judgements items={by('edit')} />
        </Section>
        <Section title="Also worth checking" show={by('check').length > 0}>
          <Judgements items={by('check')} />
        </Section>
        {nothingToDo && (
          <div className="mt-6">
            <Notice title="Nothing in the evidence seems to be affected">
              Either the ticket is about something that does not exist yet, or the search missed the right place. Sending the brief back
              with a file name or a term from the code usually helps.
            </Notice>
          </div>
        )}

        <Section title="Plan" show={(shown?.plan.steps.length ?? 0) > 0}>
          <PlanSteps plan={shown?.plan} changes={shown && changesSince(state, shown.plan)} />
          <CheckNotes state={state} />
        </Section>
        {current && <Unverified brief={current} />}
        <PlanDetails plan={shown?.plan} />
        {current && <FromTheGraph brief={current} />}

        {by('unaffected').length > 0 && (
          <details className="mt-7">
            <summary className="cursor-pointer text-ink-soft">
              {count(by('unaffected').length, 'other piece', 'other pieces')} of evidence {ROLES.unaffected}
            </summary>
            <Judgements items={by('unaffected')} />
          </details>
        )}
      </div>
      <TitleBlock state={state} brief={current} />
    </article>
  );
}

export function Section({ title, show = true, children }: { title: string; show?: boolean; children: ReactNode }) {
  if (!show) return null;
  return (
    <section className="mt-7">
      <h2 className="mb-2 border-b border-line pb-1 font-semibold">{title}</h2>
      {children}
    </section>
  );
}

/** Why the reviewer sent the last brief back, in front of what came of it. */
function Feedback({ state }: { state: RunState }) {
  const last = state.decisions.findLast((decision) => decision.decision === 'bounce');
  if (!last || last.revision !== state.steps.plan.revision - 1) return null;
  return (
    <blockquote className="mt-4 border-l-2 border-ink pl-4">
      <p className="text-[13px] text-ink-soft">Revision {last.revision} was sent back:</p>
      <p className="max-w-prose">{last.feedback}</p>
    </blockquote>
  );
}

function Judgements({ items }: { items: Judgement[] }) {
  return (
    <ul className="flex flex-col gap-3">
      {items.map(({ evidence, why, note }) => (
        <li key={evidence.id} className="grid grid-cols-[2.25rem_1fr] gap-x-2">
          <span>
            <EvidenceLink id={evidence.id} />
          </span>
          <div className="min-w-0">
            <p className="text-[13px] leading-snug">
              <Path path={evidence.file} />
              {evidence.symbol && <span className="font-mono">, {evidence.symbol}</span>}
            </p>
            <p className="max-w-prose">
              <Prose>{why}</Prose>
            </p>
            {note && <p className="max-w-prose text-[13px] text-hazard-ink">{note}</p>}
          </div>
        </li>
      ))}
    </ul>
  );
}

/** Compared with the plan of the last brief that somebody has read, not with attempts that only the check has seen. */
function changesSince(state: RunState, plan: Plan) {
  const before = state.plans.findLast((version) => version.revision < state.steps.plan.revision);
  return before ? compare(before.plan, plan) : null;
}

function PlanDetails({ plan }: { plan: Plan | undefined }) {
  if (!plan) return null;
  return (
    <>
      <Section title="New names" show={plan.new_names.length > 0}>
        <ul className="flex flex-col gap-1">
          {plan.new_names.map(({ name, purpose }, index) => (
            <li key={index}>
              <code className="font-mono text-[13px]">{name}</code>: <Prose>{purpose}</Prose>
            </li>
          ))}
        </ul>
      </Section>
      <Section title="Risks" show={plan.risks.length > 0}>
        <ul className="flex flex-col gap-2">
          {plan.risks.map(({ text, evidence_id }, index) => (
            <li key={index} className="grid grid-cols-[2.25rem_1fr] gap-x-2">
              <span>
                <EvidenceLink id={evidence_id} />
              </span>
              <span className="max-w-prose">
                <Prose>{text}</Prose>
              </span>
            </li>
          ))}
        </ul>
      </Section>
      <Section title="Open questions" show={plan.questions.length > 0}>
        <ul className="flex list-[square] flex-col gap-1 pl-5">
          {plan.questions.map((question, index) => (
            <li key={index} className="max-w-prose">
              <Prose>{question}</Prose>
            </li>
          ))}
        </ul>
      </Section>
    </>
  );
}

/** Steps that name code which does not exist, after the check has given up. Never shown as part of the plan. */
function Unverified({ brief }: { brief: Brief }) {
  if (brief.unverified.length === 0) return null;
  return (
    <section className="mt-7 border-2 border-hazard px-4 py-3">
      <h2 className="font-semibold text-hazard-ink">Could not be verified, so not part of the plan</h2>
      <ul className="mt-2 flex flex-col gap-2">
        {brief.unverified.map(({ action, reason }, index) => (
          <li key={index} className="max-w-prose">
            <Prose>{action}</Prose>{' '}
            <span className="text-hazard-ink">
              <Prose>{reason}</Prose>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Two lists that no model has touched: they are read from the code graph. */
function FromTheGraph({ brief }: { brief: Brief }) {
  return (
    <>
      <Section title="Tests that reach this code" show={brief.tests.length > 0}>
        <ul className="flex flex-col gap-1 text-[13px]">
          {brief.tests.map(({ file, hops }) => (
            <li key={file}>
              <Path path={file} />
              <span className="text-ink-soft">, {hops === 0 ? 'matches the ticket' : `${count(hops, 'step')} away`}</span>
            </li>
          ))}
        </ul>
      </Section>
      <Section title="Uses the edited code, but the model has not seen it" show={brief.not_examined.length > 0}>
        <ul className="flex flex-col gap-1 text-[13px]">
          {brief.not_examined.map(({ file, symbol, line, uses }) => (
            <li key={`${file}:${line}`}>
              <Path path={file} />
              <span className="font-mono">
                :{line}
                {symbol && ` ${symbol}`}
              </span>
              <span className="text-ink-soft"> uses </span>
              <EvidenceLink id={uses} />
            </li>
          ))}
        </ul>
      </Section>
    </>
  );
}

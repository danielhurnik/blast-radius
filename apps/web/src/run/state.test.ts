import { describe, expect, it } from 'vitest';
import { analysed, approved, begun, decided, finding, log, planned, searched, step, submitted } from '../testing/run-log';
import { NEW_RUN, reduce, replay, timesSentBack, workingStep } from './state';

const everything = log(
  ...begun,
  ...searched,
  ...analysed,
  ...planned('Edit nowhere', { passed: false, action: 'revise', findings: [finding()] }),
  ...planned('Round half up', { attempt: 2 }),
  ...submitted(),
  ...decided('bounce', 1, 'Say how we find the wrong payouts.'),
  ...planned('Round half up and list the payouts', { revision: 2 }),
  ...submitted(2),
  ...decided('approve', 2),
  ...approved,
);

describe('the state of a run', () => {
  it('follows a run from the queue to its approval', () => {
    const end = replay(everything);
    expect(end.status).toBe('approved');
    expect(end.files.map((file) => file.file)).toEqual(['server/money.py', 'server/payouts.py']);
    expect(end.plans.map(({ revision, attempt }) => [revision, attempt])).toEqual([[1, 1], [1, 2], [2, 1]]);
    expect(end.decisions.map((decision) => decision.decision)).toEqual(['bounce', 'approve']);
    expect(end.brief?.revision).toBe(2);
    expect(Object.values(end.steps).every((step) => step.status === 'done')).toBe(true);
  });

  it('counts how often the check sent the plan back, per revision', () => {
    const end = replay(everything);
    expect(timesSentBack(end, 1)).toBe(1);
    expect(timesSentBack(end, 2)).toBe(0);
  });

  it('can be continued from any point', () => {
    for (let cut = 0; cut <= everything.length; cut += 1) {
      expect(replay(everything.slice(cut), replay(everything.slice(0, cut)))).toEqual(replay(everything));
    }
  });

  it('never changes a state it was given', () => {
    const frozen = replay(log(...begun, ...searched));
    const before = structuredClone(frozen);
    replay(log(...analysed, ...planned('x'), ...submitted()), frozen);
    expect(frozen).toEqual(before);
  });

  it('collects what the model writes, call by call', () => {
    const writing = replay(log(...begun, ...searched, ...analysed.slice(0, 4)));
    expect(writing.output).toEqual([
      { step: 'analyse', text: '{"E01": {"why": "Rounds", "change": "yes"}}', tokensPerSecond: null, done: false },
    ]);
    expect(workingStep(writing)).toBe('analyse');
  });
});

describe('a step that starts a second time, because the API died in the middle of it', () => {
  const restart = { type: 'run.resumed', reason: 'restart' } as const;

  it.each([
    ['retrieve', [...begun], searched],
    ['analyse', [...begun, ...searched], analysed],
    ['plan', [...begun, ...searched, ...analysed], planned('Round half up')],
  ] as const)('%s shows nothing twice', (name, before, work) => {
    const once = replay(log(...before, ...work));
    for (let done = 1; done < work.length; done += 1) {
      const again = replay(log(...before, ...work.slice(0, done), { ...restart, step: name }, ...work));
      expect(again.restarts).toBe(1);
      expect(withoutTimes({ ...again, restarts: 0 })).toEqual(withoutTimes(once));
    }
  });

  it('keeps the plans that were already checked', () => {
    const first = planned('Edit nowhere', { passed: false, action: 'revise' });
    const second = planned('Round half up', { attempt: 2 });
    const state = replay(log(...begun, ...searched, ...analysed, ...first, ...second.slice(0, 2), { ...restart, step: 'plan' }, ...second));
    expect(state.plans.map((version) => version.plan.steps[0]?.action)).toEqual(['Edit nowhere', 'Round half up']);
  });

  it('still waits for a decision if it was waiting before', () => {
    const state = replay(log(...begun, ...searched, ...submitted(), { ...restart, step: 'signoff' }));
    expect(state.status).toBe('awaiting_signoff');
    expect(state.waiting?.interrupt_id).toBe('ask-1');
  });
});

describe('a decision', () => {
  const waiting = replay(log(...begun, ...searched, ...analysed, ...planned('x'), ...submitted()));

  it('is possible only while the brief waits for one', () => {
    expect(waiting.waiting).not.toBeNull();
    expect(replay(log(...decided('bounce')), waiting).waiting).toBeNull();
  });

  it('leaves the old brief on screen until there is a new one', () => {
    const revising = replay(log(...decided('bounce'), step('plan', 1, 2).started), waiting);
    expect(revising.brief?.revision).toBe(1);
    expect(workingStep(revising)).toBe('plan');
    expect(revising.steps.signoff.status).toBe('waiting');
  });
});

describe('a run that ends early', () => {
  const analysing = replay(log(...begun, ...searched, ...analysed.slice(0, 3)));

  it('says which step it was in when it failed', () => {
    const failed = reduce(analysing, log({ type: 'run.failed', step: 'analyse', error: 'The model stopped.' })[0]!);
    expect(failed).toMatchObject({ status: 'failed', error: 'The model stopped.' });
    expect(failed.steps.analyse.status).toBe('stopped');
  });

  it('takes the question back when it is cancelled', () => {
    const asked = replay(log(...submitted()), analysing);
    const cancelled = reduce(asked, log({ type: 'run.cancelled' })[0]!);
    expect(cancelled).toMatchObject({ status: 'cancelled', waiting: null });
  });
});

it('starts out waiting', () => {
  expect(workingStep(NEW_RUN)).toBeNull();
});

function withoutTimes(state: typeof NEW_RUN) {
  const steps = Object.fromEntries(Object.entries(state.steps).map(([name, step]) => [name, { ...step, startedAt: null }]));
  return { ...state, steps };
}

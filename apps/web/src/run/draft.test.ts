import { describe, expect, it } from 'vitest';
import { analysed, begun, impact, log, plan, planned, searched, step, type Payload } from '../testing/run-log';
import { compare, judgementsOf, mapFilesOf, planOf } from './draft';
import { replay } from './state';

const answering = (name: 'analyse' | 'plan', text: string): Payload[] => [
  step(name).started,
  { type: 'llm.started', step: name },
  { type: 'llm.delta', step: name, text },
];

describe('while the model is still writing', () => {
  /** One call for every piece of evidence, the last one unfinished. */
  const judging = (...answers: string[]) =>
    replay(
      log(
        ...begun,
        ...searched,
        step('analyse').started,
        ...answers.flatMap((text): Payload[] => [
          { type: 'llm.started', step: 'analyse' },
          { type: 'llm.delta', step: 'analyse', text },
        ]),
      ),
    );

  it('shows each judgement as soon as it is there', () => {
    const state = judging('{"E01": {"why": "Names a colour", "change": "no"}}', '{"E02": {"why": "Calls');
    expect(judgementsOf(state).map(({ role, why }) => [role, why])).toEqual([
      ['unaffected', 'Names a colour'],
      [null, 'Calls'],
    ]);
    expect(mapFilesOf(state).map(({ file, role, evidence }) => [file, role, evidence])).toEqual([
      ['server/money.py', 'unaffected', ['E01']],
      ['server/payouts.py', null, ['E02']],
    ]);
  });

  it('does not sort what may change before everything has been judged', () => {
    const state = judging('{"E01": {"why": "Rounds down", "change": "yes"}}', '{"E02": {"why": "Calls it", "change": "yes"}}');
    expect(judgementsOf(state).map(({ role, why }) => [role, why])).toEqual([
      [null, 'Rounds down'],
      [null, 'Calls it'],
    ]);
  });

  it('shows the plan step by step', () => {
    const text = '{"steps": [{"targets": ["E01", "E02"], "action": "Round half up"}, {"targets": ["E';
    const shown = planOf(replay(log(...begun, ...searched, ...analysed, ...answering('plan', text))));
    expect(shown?.version).toBeNull();
    expect(shown?.plan.steps).toEqual([
      { n: 1, action: 'Round half up', evidence_ids: ['E01', 'E02'] },
      { n: 2, action: '', evidence_ids: ['E'] },
    ]);
  });
});

it('prefers the finished result to what was streamed', () => {
  const state = replay(log(...begun, ...searched, ...analysed, ...planned('Round half up')));
  expect(judgementsOf(state)[0]).toMatchObject({ role: 'edit', why: 'Why E01' });
  expect(planOf(state)?.version).toMatchObject({ revision: 1, attempt: 1, report: { passed: true } });
});

it('colours a file by its strongest judgement', () => {
  const state = replay(log(...begun, ...searched));
  const evidence = [state.evidence[0]!, { ...state.evidence[0]!, id: 'E03' }];
  const impacts = [impact('E01', 'server/money.py', 'unaffected'), impact('E03', 'server/money.py', 'check')];
  expect(mapFilesOf({ ...state, evidence, impacts })[0]).toMatchObject({ role: 'check', evidence: ['E01', 'E03'] });
});

describe('comparing two plans', () => {
  it('tells new, reworded and unchanged steps apart', () => {
    const { steps, removed } = compare(
      plan('Round half up in `split`', 'Update the statement test', 'Tell the finance team'),
      plan('Round half up in `split`', 'Update the test of the statement', 'List all payouts since April that were too low'),
    );
    expect([...steps.values()]).toEqual(['same', 'reworded', 'new']);
    expect(removed.map((step) => step.action)).toEqual(['Tell the finance team']);
  });

  it('copes with empty plans', () => {
    expect(compare(plan(), plan('a')).steps.get(1)).toBe('new');
    expect(compare(plan('a'), plan()).removed).toHaveLength(1);
  });
});

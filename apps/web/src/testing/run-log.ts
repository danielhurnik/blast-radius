import type {
  Brief,
  CriticFinding,
  CriticReport,
  Evidence,
  ImpactItem,
  Plan,
  RankedFile,
  RunEvent,
} from '@blast-radius/api-client';

/** Event logs for tests, written as short as a test wants to read them. */

type WithoutHeader<E> = E extends RunEvent ? Omit<E, 'seq' | 'run_id' | 'ts'> : never;
export type Payload = WithoutHeader<RunEvent>;

export const RUN = 'run-1';
const HASH = 'ab'.repeat(32);

export function log(...payloads: Payload[]): RunEvent[] {
  return payloads.map(
    (payload, index) =>
      ({ ...payload, seq: index + 1, run_id: RUN, ts: new Date(Date.UTC(2026, 0, 5, 9, 0, index)).toISOString() }) as RunEvent,
  );
}

export function ranked(file: string, more: Partial<RankedFile> = {}): RankedFile {
  return {
    rank: 1,
    file,
    language: 'python',
    is_test: false,
    score: 1,
    seed_score: 1,
    graph_score: 0,
    relation: 'entry',
    hops: 0,
    found_by: ['lexical'],
    symbols: [],
    path: [],
    ...more,
  };
}

export function evidence(id: string, file: string, more: Partial<Evidence> = {}): Evidence {
  return {
    id,
    file,
    symbol: null,
    kind: 'function',
    start_line: 1,
    end_line: 9,
    relation: 'entry',
    hops: 0,
    found_by: ['lexical'],
    rank: 1,
    path: [],
    snippet: '',
    ...more,
  };
}

export function impact(id: string, file: string, role: ImpactItem['role'], more: Partial<ImpactItem> = {}): ImpactItem {
  return {
    evidence_id: id,
    file,
    symbol: null,
    start_line: 1,
    end_line: 9,
    relation: 'entry',
    hops: 0,
    role,
    why: `Why ${id}`,
    note: '',
    ...more,
  };
}

export function plan(...actions: string[]): Plan {
  return {
    steps: actions.map((action, index) => ({ n: index + 1, action, evidence_ids: ['E01'] })),
    new_names: [],
    risks: [],
    questions: [],
  };
}

export function report(more: Partial<CriticReport> = {}): CriticReport {
  return {
    revision: 1,
    attempt: 1,
    passed: true,
    names_checked: 2,
    names_verified: 2,
    citations: 1,
    dependents_total: 1,
    dependents_examined: 1,
    findings: [],
    action: 'accept',
    ...more,
  };
}

export function finding(more: Partial<CriticFinding> = {}): CriticFinding {
  return {
    code: 'unknown_name',
    severity: 'blocking',
    message: 'There is no server/nowhere.py in this snapshot.',
    step: 1,
    evidence_ids: [],
    names: ['server/nowhere.py'],
    injected: false,
    ...more,
  };
}

export function brief(more: Partial<Brief> = {}): Brief {
  return {
    run_id: RUN,
    revision: 1,
    ticket_title: 'Payouts are a cent short',
    ticket_sha256: HASH,
    impacts: [impact('E01', 'server/money.py', 'edit')],
    plan: plan('Round half up in `split`'),
    unverified: [],
    tests: [],
    not_examined: [],
    critic: report(),
    check_status: 'passed',
    provenance: {
      provider: 'ollama',
      model: 'gemma3:4b',
      model_digest: HASH,
      embedding_model: 'nomic-embed-text',
      embedding_digest: HASH,
      seed: 7,
      prompt_version: '1',
      retrieval_config: '065b1965c990',
      snapshot: 'ledger@02ef74f5e3a8',
      commit: '02ef74f5e3a8',
      input_tokens: 4000,
      output_tokens: 700,
      tokens_per_second: 58,
      ms: 14_000,
    },
    sha256: HASH,
    ...more,
  };
}

/** The parts of a run that most tests need in front of what they are about. */
export const begun: Payload[] = [
  { type: 'run.queued', ahead: 0 },
  {
    type: 'run.started',
    kind: 'interactive',
    snapshot: 'ledger@02ef74f5e3a8',
    title: 'Payouts are a cent short',
    ticket: 'Payouts are a cent short\n\nA seller noticed.',
    provider: 'ollama',
    model: 'gemma3:4b',
    model_digest: HASH,
    channels: ['lexical', 'vector', 'graph'],
  },
];

export const step = (name: 'retrieve' | 'analyse' | 'plan' | 'critic' | 'signoff' | 'finalize', attempt = 1, revision = 1) => ({
  started: { type: 'step.started', step: name, attempt, revision } as const,
  finished: { type: 'step.finished', step: name, attempt, revision, ms: 100, summary: `${name} is done` } as const,
});

export const searched: Payload[] = [
  step('retrieve').started,
  { type: 'retrieval.entry_points', files: [ranked('server/money.py')], terms: [] },
  {
    type: 'retrieval.ring',
    relation: 'dependent',
    hops: 1,
    files: [ranked('server/payouts.py', { rank: 2, relation: 'dependent', hops: 1, found_by: ['graph'] })],
  },
  {
    type: 'retrieval.ready',
    corpus_files: 120,
    evidence: [evidence('E01', 'server/money.py'), evidence('E02', 'server/payouts.py', { relation: 'dependent', hops: 1 })],
    tests: [],
    queries: [],
    config_hash: '065b1965c990',
    ms: 90,
  },
  step('retrieve').finished,
];

export const analysed: Payload[] = [
  step('analyse').started,
  { type: 'llm.started', step: 'analyse' },
  { type: 'llm.delta', step: 'analyse', text: '{"E01": {"why": "Rounds", ' },
  { type: 'llm.delta', step: 'analyse', text: '"change": "yes"}}' },
  { type: 'llm.finished', step: 'analyse', input_tokens: 700, output_tokens: 40, tokens_per_second: 60, ms: 1200 },
  { type: 'analysis.ready', revision: 1, impacts: [impact('E01', 'server/money.py', 'edit')] },
  step('analyse').finished,
];

/** One plan, checked. */
export function planned(action: string, checked: Partial<CriticReport> = {}): Payload[] {
  const result = report(checked);
  const { revision, attempt } = result;
  return [
    step('plan', attempt, revision).started,
    { type: 'plan.ready', revision, attempt, plan: plan(action) },
    step('plan', attempt, revision).finished,
    step('critic', attempt, revision).started,
    { type: 'critic.report', report: result },
    step('critic', attempt, revision).finished,
  ];
}

export function submitted(revision = 1): Payload[] {
  return [
    step('signoff', 1, revision).started,
    { type: 'brief.ready', brief: brief({ revision }) },
    { type: 'signoff.requested', interrupt_id: `ask-${revision}`, brief_sha256: HASH, revision },
  ];
}

export function decided(decision: 'approve' | 'bounce', revision = 1, feedback = ''): Payload[] {
  return [
    {
      type: 'signoff.decided',
      decision,
      feedback,
      actor_kind: 'human',
      claimed_name: '',
      revision,
      audit_hash: HASH,
    },
    { type: 'run.resumed', reason: 'signoff', step: 'signoff' },
    step('signoff', 1, revision).finished,
  ];
}

export const approved: Payload[] = [
  step('finalize').started,
  step('finalize').finished,
  { type: 'run.finished', outcome: 'approved', ms: 30_000 },
];

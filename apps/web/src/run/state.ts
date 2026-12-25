import type {
  Brief,
  CriticReport,
  Evidence,
  ImpactItem,
  Plan,
  QueryRecord,
  RankedFile,
  RunDetail,
  RunEvent,
  RunStarted,
  SignoffDecided,
  SignoffRequested,
  StepStarted,
  TicketTerm,
} from '@blast-radius/api-client';

/**
 * Everything the run screen shows, computed from the run's event log and from nothing else.
 *
 * `reduce` is pure, so replaying the stored log of an old run, following a live one and reconnecting after a crash all
 * end in the same picture. The engine is the only writer; see `models/events.py` for what each event means.
 */
export interface RunState {
  status: RunDetail['status'];
  /** Runs before this one. The graphics card does one at a time. */
  ahead: number;
  origin: RunStarted | null;
  steps: Record<StepName, Step>;
  /** Times the API was restarted while this run was going on. */
  restarts: number;

  terms: TicketTerm[];
  /** Entry points first, then ring after ring. */
  files: RankedFile[];
  corpusFiles: number | null;
  evidence: Evidence[];
  tests: RankedFile[];
  queries: QueryRecord[];

  /** What the model has written in the current step, one entry per call. */
  output: ModelCall[];
  impacts: ImpactItem[] | null;
  /** Every plan of this run with its check, oldest first. */
  plans: PlanVersion[];
  /** The newest brief. It stays readable while the next revision is being written. */
  brief: Brief | null;
  waiting: SignoffRequested | null;
  decisions: SignoffDecided[];
  error: string | null;
  ms: number | null;
}

export type StepName = StepStarted['step'];

export interface Step {
  status: 'waiting' | 'working' | 'done' | 'stopped';
  attempt: number;
  revision: number;
  startedAt: string | null;
  ms: number | null;
  summary: string;
}

export interface ModelCall {
  step: StepName;
  text: string;
  tokensPerSecond: number | null;
  done: boolean;
}

export interface PlanVersion {
  revision: number;
  attempt: number;
  plan: Plan;
  report: CriticReport | null;
}

/** The order of the graph. A step that starts again takes everything after it back. */
export const STEPS = ['retrieve', 'analyse', 'plan', 'critic', 'signoff', 'finalize'] as const satisfies readonly StepName[];

const IDLE: Step = { status: 'waiting', attempt: 0, revision: 0, startedAt: null, ms: null, summary: '' };

export const NEW_RUN: RunState = {
  status: 'queued',
  ahead: 0,
  origin: null,
  steps: Object.fromEntries(STEPS.map((name) => [name, IDLE])) as Record<StepName, Step>,
  restarts: 0,
  terms: [],
  files: [],
  corpusFiles: null,
  evidence: [],
  tests: [],
  queries: [],
  output: [],
  impacts: null,
  plans: [],
  brief: null,
  waiting: null,
  decisions: [],
  error: null,
  ms: null,
};

export function reduce(state: RunState, event: RunEvent): RunState {
  switch (event.type) {
    case 'run.queued':
      return { ...state, status: 'queued', ahead: event.ahead };

    case 'run.started':
      return { ...state, status: 'running', ahead: 0, origin: event };

    case 'run.resumed':
      if (event.reason === 'signoff') return { ...state, status: 'running', waiting: null };
      // A brief that was waiting for a decision still waits for it after a restart.
      return { ...state, status: state.waiting ? 'awaiting_signoff' : 'running', restarts: state.restarts + 1 };

    case 'step.started':
      return start(state, event);

    case 'step.finished':
      return withStep(state, event.step, { status: 'done', ms: event.ms, summary: event.summary });

    case 'retrieval.entry_points':
      return { ...state, terms: event.terms, files: event.files };

    case 'retrieval.ring':
      return { ...state, files: [...state.files, ...event.files] };

    case 'retrieval.ready':
      return {
        ...state,
        corpusFiles: event.corpus_files,
        evidence: event.evidence,
        tests: event.tests,
        queries: event.queries,
      };

    case 'llm.started':
      return { ...state, output: [...state.output, { step: event.step, text: '', tokensPerSecond: null, done: false }] };

    case 'llm.delta':
      return withLastCall(state, (call) => ({ ...call, text: call.text + event.text }));

    case 'llm.finished':
      return withLastCall(state, (call) => ({ ...call, tokensPerSecond: event.tokens_per_second, done: true }));

    case 'analysis.ready':
      return { ...state, impacts: event.impacts };

    case 'plan.ready':
      return {
        ...state,
        plans: [...state.plans, { revision: event.revision, attempt: event.attempt, plan: event.plan, report: null }],
      };

    case 'critic.report':
      return {
        ...state,
        plans: state.plans.map((version) => (isSame(version, event.report) ? { ...version, report: event.report } : version)),
      };

    case 'brief.ready':
      return { ...state, brief: event.brief };

    case 'signoff.requested':
      return { ...state, status: 'awaiting_signoff', waiting: event };

    case 'signoff.decided':
      return { ...state, waiting: null, decisions: [...state.decisions, event] };

    case 'run.finished':
      return { ...state, status: event.outcome, waiting: null, ms: event.ms };

    case 'run.failed':
      return { ...stop(state), status: 'failed', error: event.error };

    case 'run.cancelled':
      return { ...stop(state), status: 'cancelled' };

    default: {
      // A new event type in Python makes this line a type error until the page handles it.
      const missing: never = event;
      return missing;
    }
  }
}

export const replay = (events: readonly RunEvent[], from: RunState = NEW_RUN): RunState => events.reduce(reduce, from);

export const workingStep = (state: RunState): StepName | null =>
  STEPS.find((name) => state.steps[name].status === 'working') ?? null;

/** How often the check has sent the plan of this revision back. */
export const timesSentBack = (state: RunState, revision: number): number =>
  state.plans.filter((version) => version.revision === revision && version.report?.action === 'revise').length;

/**
 * A step starts from nothing. If the API died in the middle of it, the same step starts a second time, and what its
 * first try had already sent must not be shown twice.
 */
function start(state: RunState, event: StepStarted): RunState {
  const at = STEPS.indexOf(event.step);
  const reruns = <T>(step: StepName, fresh: T, current: T): T => (STEPS.indexOf(step) >= at ? fresh : current);

  const steps = { ...state.steps };
  for (const later of STEPS.slice(at)) steps[later] = IDLE;
  steps[event.step] = { ...IDLE, status: 'working', attempt: event.attempt, revision: event.revision, startedAt: event.ts };

  return {
    ...state,
    steps,
    output: [],
    terms: reruns('retrieve', NEW_RUN.terms, state.terms),
    files: reruns('retrieve', NEW_RUN.files, state.files),
    corpusFiles: reruns('retrieve', NEW_RUN.corpusFiles, state.corpusFiles),
    evidence: reruns('retrieve', NEW_RUN.evidence, state.evidence),
    tests: reruns('retrieve', NEW_RUN.tests, state.tests),
    queries: reruns('retrieve', NEW_RUN.queries, state.queries),
    impacts: reruns('analyse', NEW_RUN.impacts, state.impacts),
    plans: plansBefore(state.plans, event),
  };
}

/** The plans that are still valid when a step starts. Earlier attempts and earlier revisions stay: they are history. */
function plansBefore(plans: PlanVersion[], event: StepStarted): PlanVersion[] {
  switch (event.step) {
    case 'retrieve':
    case 'analyse':
      return [];
    case 'plan':
      return plans.filter((version) => !isSame(version, event));
    case 'critic':
      return plans.map((version) => (isSame(version, event) ? { ...version, report: null } : version));
    default:
      return plans;
  }
}

function isSame(a: { revision: number; attempt: number }, b: { revision: number; attempt: number }): boolean {
  return a.revision === b.revision && a.attempt === b.attempt;
}

function withStep(state: RunState, name: StepName, change: Partial<Step>): RunState {
  return { ...state, steps: { ...state.steps, [name]: { ...state.steps[name], ...change } } };
}

function withLastCall(state: RunState, change: (call: ModelCall) => ModelCall): RunState {
  const last = state.output.at(-1);
  return last ? { ...state, output: [...state.output.slice(0, -1), change(last)] } : state;
}

function stop(state: RunState): RunState {
  const working = workingStep(state);
  return { ...(working ? withStep(state, working, { status: 'stopped' }) : state), waiting: null };
}

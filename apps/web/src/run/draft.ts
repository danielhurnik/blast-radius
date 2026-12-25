import type { Evidence, Plan, PlanStep, RetrievalResult } from '@blast-radius/api-client';
import type { MapFile, Role } from '@blast-radius/impact-map';
import { readPartialJson } from './partial-json';
import type { PlanVersion, RunState } from './state';

/*
 * What the brief says so far. The model needs several seconds for its answers, so the sheet fills up while it writes:
 * from the unfinished JSON first, and from the checked result as soon as there is one.
 */

export interface Judgement {
  evidence: Evidence;
  /** `null` until the model has judged all pieces: what it wants to change is sorted at the end. */
  role: Role | null;
  why: string;
  /** What the graph says when it does not fit the model's answer. */
  note: string;
}

/** One entry for every piece of evidence, in the order the model reads them. */
export function judgementsOf({ evidence, impacts, output }: RunState): Judgement[] {
  const answers = new Map<string, unknown>(
    impacts
      ? impacts.map((impact) => [impact.evidence_id, impact])
      : output.filter((call) => call.step === 'analyse').flatMap((call) => Object.entries(fields(readPartialJson(call.text)))),
  );
  return evidence.map((item) => {
    const { role, change, why, note } = fields(answers.get(item.id));
    const known = isRole(role) ? role : change === 'no' ? 'unaffected' : null;
    return { evidence: item, role: known, why: text(why), note: text(note) };
  });
}

/** The plan as it is being written, or the newest finished one. */
export function planOf(state: RunState): { plan: Plan; version: PlanVersion | null } | null {
  if (state.steps.plan.status === 'working') {
    const call = state.output.findLast((call) => call.step === 'plan');
    return call ? { plan: planFrom(readPartialJson(call.text)), version: null } : null;
  }
  const version = state.plans.at(-1);
  return version ? { plan: version.plan, version } : null;
}

function planFrom(answer: unknown): Plan {
  const { steps, new_names, risks, questions } = fields(answer);
  return {
    steps: entries(steps).map(({ action, targets }, index) => ({
      n: index + 1,
      action: text(action),
      evidence_ids: array(targets).filter((id) => typeof id === 'string'),
    })),
    new_names: entries(new_names).map(({ name, purpose }) => ({ name: text(name), purpose: text(purpose) })),
    risks: entries(risks).map((risk) => ({ text: text(risk.text), evidence_id: text(risk.evidence) })),
    questions: array(questions).map(text),
  };
}

const STRENGTH: Record<Role, number> = { edit: 3, check: 2, unaffected: 1 };

/** Every file that was found, with the strongest thing the model said about any part of it. */
export function mapFilesOf(state: RunState): MapFile[] {
  const byFile = Map.groupBy(judgementsOf(state), (judgement) => judgement.evidence.file);
  return state.files.map((file) => {
    const judged = byFile.get(file.file) ?? [];
    const roles = judged.flatMap(({ role }) => (role ? [role] : []));
    return {
      ...file,
      role: roles.toSorted((a, b) => STRENGTH[b] - STRENGTH[a])[0] ?? null,
      evidence: judged.map(({ evidence }) => evidence.id),
    };
  });
}

/** Search results as map files. What the model said about a file stays visible in a preview. */
export function filesOf(result: RetrievalResult, judged: readonly MapFile[] = []): MapFile[] {
  const known = new Map(judged.map((file) => [file.file, file]));
  const ids = Map.groupBy(result.evidence, (item) => item.file);
  return result.ranked.map((file) => ({
    ...file,
    role: known.get(file.file)?.role ?? null,
    evidence: known.get(file.file)?.evidence ?? ids.get(file.file)?.map((item) => item.id) ?? [],
  }));
}

export interface PlanChanges {
  /** For each step of the new plan, by number: whether the old plan had it. */
  steps: Map<number, 'same' | 'reworded' | 'new'>;
  removed: PlanStep[];
}

/** Compares two plans step by step. A model rarely repeats itself to the letter, so similar wording counts as the same step. */
export function compare(before: Plan, after: Plan): PlanChanges {
  const left = [...before.steps];
  const steps: PlanChanges['steps'] = new Map();
  for (const step of after.steps) {
    const [best] = left.toSorted((a, b) => likeness(b.action, step.action) - likeness(a.action, step.action));
    if (!best || likeness(best.action, step.action) < 0.5) {
      steps.set(step.n, 'new');
      continue;
    }
    left.splice(left.indexOf(best), 1);
    steps.set(step.n, best.action === step.action ? 'same' : 'reworded');
  }
  return { steps, removed: left };
}

/** Share of words that two sentences have in common, from 0 to 1. */
function likeness(a: string, b: string): number {
  const [left, right] = [a, b].map((sentence) => new Set(sentence.toLowerCase().match(/[\p{L}\p{N}_.]+/gu))) as [Set<string>, Set<string>];
  const all = left.union(right).size;
  return all === 0 ? 1 : left.intersection(right).size / all;
}

const isRole = (value: unknown): value is Role => typeof value === 'string' && value in STRENGTH;
const text = (value: unknown): string => (typeof value === 'string' ? value : '');
const array = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);
const entries = (value: unknown) => array(value).map(fields);

function fields(value: unknown): Record<string, unknown> {
  return typeof value === 'object' && value !== null ? (value as Record<string, unknown>) : {};
}

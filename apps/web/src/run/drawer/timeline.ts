import type { Span } from '@blast-radius/api-client';

/*
 * A run can wait hours for its reviewer. On an ordinary time axis the few seconds of work would vanish, so pauses in
 * which nothing happens are cut out and marked.
 */

export interface Bar {
  span: Span;
  depth: number;
  /** Shares of the whole width, 0 to 1. */
  from: number;
  to: number;
}

export interface Timeline {
  bars: Bar[];
  pauses: { at: number; ms: number }[];
  /** Time in which something happened. */
  workMs: number;
}

const LONGEST_GAP = 1_500;
const PAUSE = 0.02;

export function timelineOf(spans: readonly Span[], now: number): Timeline {
  const start = (span: Span) => Date.parse(span.started_at);
  const end = (span: Span) => (span.ms === null ? now : start(span) + span.ms);

  // The root span is open during a pause as well, so it says nothing about where the work is.
  const stretches: { from: number; to: number }[] = [];
  for (const span of spans.filter(({ kind }) => kind !== 'run').toSorted((a, b) => start(a) - start(b))) {
    const last = stretches.at(-1);
    if (last && start(span) - last.to <= LONGEST_GAP) last.to = Math.max(last.to, end(span));
    else stretches.push({ from: start(span), to: end(span) });
  }

  const workMs = stretches.reduce((sum, { from, to }) => sum + to - from, 0);
  const room = 1 - PAUSE * Math.max(0, stretches.length - 1);
  const share = workMs > 0 ? room / workMs : 0;

  const position = (time: number) => {
    let at = 0;
    for (const { from, to } of stretches) {
      if (time <= from) return at;
      if (time <= to) return at + (time - from) * share;
      at += (to - from) * share + PAUSE;
    }
    return 1;
  };

  return {
    bars: nested(spans).map(({ span, depth }) => ({ span, depth, from: position(start(span)), to: position(end(span)) })),
    pauses: stretches.slice(1).map(({ from }, index) => ({ at: position(from) - PAUSE / 2, ms: from - stretches[index]!.to })),
    workMs,
  };
}

/** Children below their parent, in the order they started. A span whose parent is missing counts as a root. */
function nested(spans: readonly Span[]): { span: Span; depth: number }[] {
  const known = new Set(spans.map((span) => span.span_id));
  const children = Map.groupBy(
    spans.toSorted((a, b) => Date.parse(a.started_at) - Date.parse(b.started_at)),
    (span) => (span.parent_id && known.has(span.parent_id) ? span.parent_id : null),
  );
  const below = (parent: string | null, depth: number): { span: Span; depth: number }[] =>
    (children.get(parent) ?? []).flatMap((span) => [{ span, depth }, ...below(span.span_id, depth + 1)]);
  return below(null, 0);
}

import type { EvalCase, EvalReport } from '@blast-radius/api-client';
import { count, Path, Sign } from '@blast-radius/ui';
import { useState, type ReactNode } from 'react';
import { Choice } from './Choice';
import { RANKERS, type Ranker } from './rankers';

const PLAIN = 'hybrid';
const GRAPH = 'hybrid+graph';

const gain = (item: EvalCase) => (item.recall_at_10[GRAPH] ?? 0) - (item.recall_at_10[PLAIN] ?? 0);

const ORDERS = {
  id: ['In order', (a: EvalCase, b: EvalCase) => a.id.localeCompare(b.id, 'en', { numeric: true })],
  best: ['Graph helped most', (a: EvalCase, b: EvalCase) => gain(b) - gain(a)],
  worst: ['Graph hurt most', (a: EvalCase, b: EvalCase) => gain(a) - gain(b)],
} as const;

/** Every single case, because an average hides the ones that are worth a look. */
export function CaseTable({ report }: { report: EvalReport }) {
  const rankers = (Object.keys(RANKERS) as Ranker[]).filter((ranker) => report.cases[0]?.top[ranker]);
  const [order, setOrder] = useState<keyof typeof ORDERS>('id');
  const [ranker, setRanker] = useState<Ranker>(GRAPH);

  return (
    <Fold className="mt-6" summary={<summary className="cursor-pointer font-medium">{count(report.cases.length, 'case')}, one by one</summary>}>
      <div className="mt-3 flex flex-wrap gap-x-6 gap-y-2 text-[13px]">
        <Choice label="Order" value={order} options={Object.entries(ORDERS).map(([key, [title]]) => [key, title])} onChange={setOrder} />
        <Choice label="First ten files of" value={ranker} options={rankers.map((name) => [name, RANKERS[name]])} onChange={setRanker} />
      </div>
      <ul className="mt-3">
        {report.cases.toSorted(ORDERS[order][1]).map((item) => (
          <li key={item.id} className="border-t border-line">
            <Fold summary={<CaseSummary item={item} />}>
              <CaseFiles item={item} ranker={ranker} />
            </Fold>
          </li>
        ))}
      </ul>
    </Fold>
  );
}

/** Builds what is inside when it is first opened. All cases with all their files would be 20,000 elements. */
function Fold({ summary, className, children }: { summary: ReactNode; className?: string; children: ReactNode }) {
  const [wasOpened, setWasOpened] = useState(false);
  return (
    <details className={className} onToggle={() => setWasOpened(true)}>
      {summary}
      {wasOpened && children}
    </details>
  );
}

function CaseSummary({ item }: { item: EvalCase }) {
  return (
    <summary className="grid cursor-pointer grid-cols-[minmax(0,1fr)_auto] items-baseline gap-4 py-1.5">
      <span>
        <span className="font-mono text-[13px] text-ink-soft">{item.id}</span> {item.title !== item.id && item.title}
      </span>
      <span className="font-mono text-[13px]">
        {(item.recall_at_10[PLAIN] ?? 0).toFixed(2)} → {(item.recall_at_10[GRAPH] ?? 0).toFixed(2)}
      </span>
    </summary>
  );
}

function CaseFiles({ item, ranker }: { item: EvalCase; ranker: Ranker }) {
  const top = item.top[ranker] ?? [];
  const missed = item.expected.filter((file) => !top.includes(file));
  return (
    <div className="grid gap-x-10 gap-y-3 pb-4 text-[13px] mid:grid-cols-2">
      <div>
        <h3 className="label-caps text-ink-soft">{RANKERS[ranker]}</h3>
        <ol>
          {top.map((file, index) => (
            <li key={file} className="flex items-baseline gap-2">
              <span className="w-5 text-right font-mono text-ink-soft">{index + 1}</span>
              <span className="w-4">{item.expected.includes(file) && <Sign condition="good" />}</span>
              <Path path={file} />
            </li>
          ))}
        </ol>
      </div>
      <div>
        <h3 className="label-caps text-ink-soft">Edited by the commit, but not in this list</h3>
        {missed.length === 0 ? <p>None.</p> : <ul>{missed.map((file) => <li key={file}><Path path={file} /></li>)}</ul>}
      </div>
    </div>
  );
}

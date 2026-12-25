import type { EvalRow } from '@blast-radius/api-client';
import { RANKERS } from './rankers';

const COLUMNS: [key: Exclude<keyof EvalRow, 'ranker'>, title: string, meaning: string][] = [
  ['recall_at_10', 'Recall at 10', 'Share of the right files among the first ten. This is the primary metric.'],
  ['recall_at_5', 'at 5', 'Share of the right files among the first five.'],
  ['hit_at_1', 'First is right', 'How often the first file is a right one.'],
  ['mrr', 'MRR', 'One divided by the rank of the first right file, on average.'],
  ['ndcg_at_10', 'nDCG', 'Like recall at 10, but a right file counts more the higher it stands.'],
];

const FLOORS = new Set(['random', 'churn']);

export function RankerTable({ rows }: { rows: EvalRow[] }) {
  const contenders = rows.filter(({ ranker }) => !FLOORS.has(ranker));
  const best = Object.fromEntries(COLUMNS.map(([key]) => [key, Math.max(...contenders.map((row) => row[key]))]));
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse">
        <caption className="label-caps pb-1 text-left text-ink-soft">Results, the best of each column in bold</caption>
        <thead>
          <tr className="border-b border-ink text-[13px]">
            <th scope="col" className="py-1.5 pr-4 text-left font-medium">
              Search
            </th>
            {COLUMNS.map(([key, title, meaning]) => (
              <th key={key} scope="col" title={meaning} className="py-1.5 pl-3 text-right font-medium whitespace-nowrap">
                {title}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.ranker} className={`border-b border-line ${FLOORS.has(row.ranker) ? 'text-ink-soft' : ''}`}>
              <th scope="row" className="py-1.5 pr-4 text-left font-normal whitespace-nowrap">
                {RANKERS[row.ranker]}
              </th>
              {COLUMNS.map(([key]) => (
                <td key={key} className={`py-1.5 pl-3 text-right font-mono ${!FLOORS.has(row.ranker) && row[key] === best[key] ? 'font-semibold' : ''}`}>
                  {row[key].toFixed(2)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

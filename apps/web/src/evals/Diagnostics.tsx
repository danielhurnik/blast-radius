import type { EvalDiagnostics } from '@blast-radius/api-client';
import { count } from '@blast-radius/ui';
import { RANKERS, type Ranker } from './rankers';

const WAYS: Record<EvalDiagnostics['reach'][number]['way'], string> = {
  dependents: 'Files that use it, two steps',
  dependencies: 'Files it uses, two steps',
  either: 'Both',
  similar: 'As many files with the most similar code',
  same_folder: 'Files in the same folder',
};

const percent = (share: number) => `${Math.round(100 * share)}%`;

/** Tells two kinds of misses apart: a search that starts in the wrong place, and a graph that leads elsewhere. */
export function Diagnostics({ found: { entry_points, reach, reach_cases } }: { found: EvalDiagnostics }) {
  const starts = Object.entries(entry_points).map(([ranker, share]) => `${RANKERS[ranker as Ranker].toLowerCase()} ${percent(share)}`);
  return (
    <details className="mt-6">
      <summary className="cursor-pointer font-medium">Where misses come from</summary>
      <p className="mt-2 max-w-prose">
        The graph walk starts from the first ten files of the text search. How often one of them is right: {starts.join(', ')}.
      </p>
      {reach.length > 0 && (
        <table className="mt-3 border-collapse">
          <caption className="pb-1 text-left">
            If one right file were known, in the {count(reach_cases, 'case')} with more than one:
          </caption>
          <thead>
            <tr className="border-b border-ink text-[13px]">
              <th scope="col" className="py-1.5 pr-6 text-left font-medium">
                Looking at
              </th>
              <th scope="col" className="py-1.5 pr-6 text-right font-medium">
                Finds of the others
              </th>
              <th scope="col" className="py-1.5 text-right font-medium">
                Files looked at
              </th>
            </tr>
          </thead>
          <tbody>
            {reach.map(({ way, found, files }) => (
              <tr key={way} className="border-b border-line">
                <th scope="row" className="py-1.5 pr-6 text-left font-normal">
                  {WAYS[way]}
                </th>
                <td className="py-1.5 pr-6 text-right font-mono">{percent(found)}</td>
                <td className="py-1.5 text-right font-mono">{Math.round(files)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </details>
  );
}

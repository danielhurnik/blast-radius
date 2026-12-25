import type { EvalContrast } from '@blast-radius/api-client';
import { count } from '@blast-radius/ui';
import type { ReactNode } from 'react';

const VERDICTS: Record<EvalContrast['verdict'], string> = {
  better: 'The graph helps.',
  worse: 'The graph hurts.',
  'no detectable difference': 'No detectable difference.',
};

export interface IntervalRow {
  name: ReactNode;
  note?: string;
  contrast: EvalContrast;
}

/**
 * What the graph adds: the mean difference per case and its 95% interval, on one scale for all rows. An interval that
 * crosses the zero line proves nothing either way. Every number is also written out, so the drawing can be ignored.
 */
export function Intervals({ title, rows }: { title: string; rows: IntervalRow[] }) {
  if (rows.length === 0) return null;
  const furthest = Math.max(...rows.flatMap(({ contrast }) => [Math.abs(contrast.ci_low), Math.abs(contrast.ci_high)]));
  const limit = Math.max(0.05, Math.ceil(furthest * 20) / 20);
  const position = (value: number) => `${50 + (50 * value) / limit}%`;

  return (
    <figure>
      <figcaption className="label-caps pb-1 text-ink-soft">{title}</figcaption>
      <div className="grid grid-cols-[minmax(7.5rem,2fr)_minmax(12rem,3fr)] gap-x-6 border-t border-ink">
        <span />
        <div aria-hidden="true" className="relative h-7 font-mono text-[13px] text-ink-soft">
          {[-limit, 0, limit].map((value) => (
            <span
              key={value}
              className={`absolute top-1.5 ${value === 0 ? '-translate-x-1/2' : value > 0 ? '-translate-x-full' : ''}`}
              style={{ left: position(value) }}
            >
              {signed(value, 2)}
            </span>
          ))}
        </div>
        {rows.map(({ name, note, contrast: { mean_difference, ci_low, ci_high, wins, ties, losses, p_value, verdict } }, index) => (
          <div key={index} className="col-span-2 grid grid-cols-subgrid border-t border-line py-3">
            <div>
              <p>{name}</p>
              {note && <p className="text-[13px] text-ink-soft">{note}</p>}
            </div>
            <div>
              <div aria-hidden="true" className="relative h-5 bg-panel">
                <span className="absolute inset-y-0 left-1/2 w-px bg-ink-soft" />
                <span
                  className="absolute top-1/2 h-0.5 -translate-y-1/2 bg-ink"
                  style={{ left: position(ci_low), width: `${(50 * (ci_high - ci_low)) / limit}%` }}
                />
                <span className="absolute top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2 bg-ink" style={{ left: position(mean_difference) }} />
              </div>
              <p className="mt-1 text-[13px]">
                <strong className="font-semibold">{VERDICTS[verdict]}</strong>{' '}
                <span className="font-mono">
                  {signed(mean_difference)} ({signed(ci_low)} to {signed(ci_high)})
                </span>
              </p>
              <p className="text-[13px] text-ink-soft">
                Better in {count(wins, 'case')}, the same in {ties}, worse in {losses}. p = {p_value.toFixed(p_value < 0.01 ? 4 : 2)}
              </p>
            </div>
          </div>
        ))}
      </div>
    </figure>
  );
}

/** With a real minus sign, and enough digits that a number which only just misses zero does not seem to reach it. */
function signed(value: number, digits = 3): string {
  if (value === 0) return '0';
  const size = Math.abs(value);
  return `${value > 0 ? '+' : '\u2212'}${size.toFixed(Math.max(digits, -Math.floor(Math.log10(size))))}`;
}

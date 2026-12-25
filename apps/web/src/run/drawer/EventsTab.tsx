import type { RunEvent } from '@blast-radius/api-client';
import { clock } from '@blast-radius/ui';
import { useState } from 'react';

/** The raw log. Everything above is computed from these lines and nothing else. */
export function EventsTab({ events }: { events: RunEvent[] }) {
  const [withOutput, setWithOutput] = useState(false);
  const shown = withOutput ? events : events.filter((event) => event.type !== 'llm.delta');
  return (
    <div className="px-5 py-3 text-[13px]">
      <label className="flex cursor-pointer items-center gap-2">
        <input type="checkbox" className="accent-ink" checked={withOutput} onChange={(change) => setWithOutput(change.target.checked)} />
        Show the pieces of model output as well
      </label>
      <ol className="mt-2">
        {shown.map(({ seq, ts, type, run_id, ...rest }) => (
          <li key={seq} className="border-t border-line">
            <details>
              <summary className="grid cursor-pointer grid-cols-[3.5rem_5rem_13rem_1fr] gap-3 py-1 font-mono">
                <span className="text-right text-ink-soft">{seq}</span>
                <span className="text-ink-soft">{clock(ts)}</span>
                <span>{type}</span>
                <span className="truncate text-ink-soft">{JSON.stringify(rest)}</span>
              </summary>
              <pre className="overflow-x-auto bg-panel p-3 font-mono whitespace-pre-wrap">{JSON.stringify(rest, null, 2)}</pre>
            </details>
          </li>
        ))}
      </ol>
    </div>
  );
}

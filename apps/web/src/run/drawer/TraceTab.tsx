import type { Span } from '@blast-radius/api-client';
import { duration, Notice } from '@blast-radius/ui';
import { useMemo, useState } from 'react';
import { messageOf, useTrace } from '../../api/queries';
import { timelineOf } from './timeline';

const LOOK: Record<Span['kind'], string> = {
  run: 'bg-line',
  step: 'bg-ink-soft',
  llm: 'bg-ink',
  embedding: 'bg-ink',
  cypher: 'bg-ink',
  other: 'bg-ink-soft',
};

/** Where the time went. The spans have the shape of OpenTelemetry, but never leave this computer. */
export function TraceTab({ runId, live }: { runId: string; live: boolean }) {
  const { data: spans, error, dataUpdatedAt } = useTrace(runId, live);
  const [chosen, setChosen] = useState<string | null>(null);
  const timeline = useMemo(() => timelineOf(spans ?? [], dataUpdatedAt), [spans, dataUpdatedAt]);
  const span = spans?.find(({ span_id }) => span_id === chosen);

  if (error || timeline.bars.length === 0) {
    return (
      <div className="p-5">
        <Notice tone={error ? 'problem' : 'plain'} title={error ? messageOf(error) : 'Nothing has been recorded yet'} />
      </div>
    );
  }
  return (
    <div className="grid h-full min-h-0 mid:grid-cols-[1fr_26rem]">
      <div className="overflow-auto px-5 py-3">
        <p className="mb-2 text-[13px] text-ink-soft">
          {duration(timeline.workMs)} of work{timeline.pauses.length > 0 && `, without ${timeline.pauses.map((pause) => duration(pause.ms)).join(' and ')} of waiting`}
        </p>
        <ul>
          {timeline.bars.map(({ span, depth, from, to }) => (
            <li key={span.span_id}>
              <button
                type="button"
                aria-pressed={span.span_id === chosen}
                onClick={() => setChosen(span.span_id)}
                className={`grid w-full cursor-pointer grid-cols-[15rem_1fr_4.5rem] items-center gap-3 py-0.5 text-left text-[13px] hover:bg-grid ${span.span_id === chosen ? 'bg-grid' : ''}`}
              >
                <span className="truncate" style={{ paddingLeft: depth * 14 }}>
                  {span.name}
                </span>
                <span className="relative h-3 bg-panel">
                  <span
                    className={`absolute inset-y-0 min-w-0.5 ${span.status === 'error' ? 'bg-hazard' : LOOK[span.kind]}`}
                    style={{ left: `${from * 100}%`, width: `${(to - from) * 100}%` }}
                  />
                </span>
                <span className="text-right font-mono text-ink-soft">{span.ms === null ? 'open' : duration(span.ms)}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
      <div className="overflow-auto border-line bg-panel px-5 py-3 mid:border-l">
        {span ? <SpanDetails span={span} /> : <p className="text-ink-soft">Choose a line to see its details, for a model call its prompt and answer.</p>}
      </div>
    </div>
  );
}

function SpanDetails({ span }: { span: Span }) {
  return (
    <>
      <h3 className="font-semibold">{span.name}</h3>
      <dl className="mt-2 flex flex-col gap-2 text-[13px]">
        {Object.entries(span.attributes).map(([name, value]) => (
          <div key={name}>
            <dt className="font-mono text-ink-soft">{name}</dt>
            <dd className="font-mono break-words whitespace-pre-wrap">{typeof value === 'string' ? value : JSON.stringify(value)}</dd>
          </div>
        ))}
      </dl>
    </>
  );
}

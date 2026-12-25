import type { IngestRun, SystemStatus } from '@blast-radius/api-client';
import { count, Notice, Sign, type Condition } from '@blast-radius/ui';
import { useLatestIngest } from '../api/queries';

const PARTS: Record<SystemStatus['components'][number]['name'], string> = {
  api: 'API',
  neo4j: 'Neo4j, the code graph',
  ollama: 'Ollama, which runs the models',
  chat_model: 'Language model',
  embedding_model: 'Embedding model',
  demo_index: 'Index of the demo repository',
};

const STEPS: Record<IngestRun['steps'][number]['name'], string> = {
  discover: 'List the files of the commit',
  parse: 'Read them with tree-sitter',
  resolve: 'Tie calls to their targets',
  chunk: 'Cut the code into pieces',
  embed: 'Turn the pieces into vectors',
  load: 'Write everything to Neo4j',
  verify: 'Count again in the database',
};

const SIGNS: Record<IngestRun['status'], Condition> = { pending: 'none', running: 'busy', done: 'good', failed: 'bad' };

/** Lies over the empty map while there is something to wait for. */
export function Progress({ system, hasRepository }: { system: SystemStatus | undefined; hasRepository: boolean }) {
  const { data: ingest } = useLatestIngest();
  const missing = system?.components.filter(({ state }) => state !== 'ready') ?? [];
  const indexing = ingest?.status === 'running' || ingest?.status === 'failed';

  if (missing.length === 0 && !indexing && (hasRepository || !system)) return null;
  return (
    <div className="absolute inset-0 grid place-items-center overflow-auto p-6">
      <div className="flex max-w-lg flex-col gap-5 border border-ink bg-panel p-6">
        {missing.length > 0 && (
          <section>
            <h2 className="mb-2 font-semibold">Not ready yet</h2>
            <ul className="flex flex-col gap-1.5">
              {missing.map(({ name, state, detail }) => (
                <li key={name} className="flex items-baseline gap-2">
                  <Sign condition={state === 'down' ? 'bad' : 'busy'} />
                  <span>
                    {PARTS[name]}
                    {detail && <span className="block text-[13px] text-ink-soft">{detail}</span>}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        )}
        {indexing && <Indexing ingest={ingest} />}
        {missing.length === 0 && !indexing && !hasRepository && (
          <Notice title="No repository has been indexed">Open “Index another repository” on the left and choose its folder.</Notice>
        )}
      </div>
    </div>
  );
}

function Indexing({ ingest }: { ingest: IngestRun }) {
  return (
    <section>
      <h2 className="mb-2 font-semibold">
        Indexing <span className="font-mono text-[13px]">{ingest.snapshot}</span>
      </h2>
      <ol className="flex flex-col gap-1.5">
        {ingest.steps.map(({ name, status, counts }) => (
          <li key={name} className="flex items-baseline gap-2">
            <Sign condition={SIGNS[status]} />
            <span className={status === 'pending' ? 'text-ink-soft' : ''}>{STEPS[name]}</span>
            <span className="ml-auto pl-4 text-right font-mono text-[13px] text-ink-soft sm:whitespace-nowrap">
              {Object.entries(counts)
                .slice(0, 2)
                .map(([what, amount]) => `${amount.toLocaleString('en-GB')} ${what.replaceAll('_', ' ')}`)
                .join(', ')}
            </span>
          </li>
        ))}
      </ol>
      {ingest.error && (
        <div className="mt-3">
          <Notice tone="problem" title="Indexing has failed">
            {ingest.error}
          </Notice>
        </div>
      )}
      {!ingest.error && <p className="mt-3 text-[13px] text-ink-soft">{count(ingest.steps.filter(({ status }) => status === 'done').length, 'step')} of {ingest.steps.length} done</p>}
    </section>
  );
}

import type { QueryRecord } from '@blast-radius/api-client';
import { Button, count, duration, Notice } from '@blast-radius/ui';
import { useState } from 'react';

/** Every Cypher query of this run, exactly as Neo4j got it. */
export function QueriesTab({ queries }: { queries: QueryRecord[] }) {
  if (queries.length === 0) {
    return (
      <div className="p-5">
        <Notice title="No query has run yet">They appear here when the search is done.</Notice>
      </div>
    );
  }
  return (
    <ul className="flex flex-col divide-y divide-line">
      {queries.map((query, index) => (
        <li key={index} className="grid gap-x-6 gap-y-2 px-5 py-4 mid:grid-cols-[18rem_1fr]">
          <div>
            <h3 className="font-semibold">{query.name}</h3>
            <p className="text-ink-soft">{query.purpose}</p>
            <p className="mt-1 font-mono text-[13px]">
              {count(query.rows, 'row')}, {duration(query.ms)}
            </p>
            <div className="mt-2">
              <CopyButton text={query.cypher} />
            </div>
          </div>
          <div className="min-w-0">
            <pre className="overflow-x-auto bg-panel p-3 font-mono text-[13px] leading-5">{query.cypher}</pre>
            <details className="mt-1 text-[13px] text-ink-soft">
              <summary className="cursor-pointer">Parameters</summary>
              <pre className="overflow-x-auto p-3 font-mono">{JSON.stringify(query.params, null, 2)}</pre>
            </details>
          </div>
        </li>
      ))}
    </ul>
  );
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <Button
      onClick={async () => {
        await navigator.clipboard.writeText(text);
        setCopied(true);
      }}
    >
      {copied ? 'Copied' : 'Copy query'}
    </Button>
  );
}

import type { EvalCut, EvalReport } from '@blast-radius/api-client';
import { count, date, Notice, short } from '@blast-radius/ui';
import { useState } from 'react';
import { messageOf, useEvals } from '../api/queries';
import { CaseTable } from './CaseTable';
import { Choice } from './Choice';
import { Diagnostics } from './Diagnostics';
import { Intervals } from './Intervals';
import { RankerTable } from './RankerTable';
import { RANKERS } from './rankers';

export function EvalsScreen() {
  const { data: reports, error } = useEvals();
  return (
    <div className="px-5 py-6 wide:overflow-y-auto wide:px-10">
      <div className="grid max-w-[92rem] gap-x-12 gap-y-6 wide:grid-cols-2">
        <div className="max-w-prose">
          <h1 className="text-2xl font-semibold">Does the code graph help?</h1>
          <p className="mt-2">
            Each case is a real change. The search gets the ticket and the code as it was before, and has to rank the files that the change
            went on to edit. A file that is affected but needed no edit counts as a miss.
          </p>
          <p className="mt-2">
            The primary metric is recall at 10, the share of those files among the first ten. No language model takes part, so these numbers
            judge the search and not the brief.
          </p>
        </div>
        {reports && reports.length > 1 && (
          <Intervals
            title="Recall at 10 of the whole search with the graph, minus without it"
            rows={reports.map(({ id, dataset, cuts }) => ({
              name: (
                <a href={`#${id}`} className="underline decoration-line underline-offset-3 hover:decoration-ink">
                  {dataset.title}
                </a>
              ),
              note: `${count(dataset.cases, 'case')}, ${dataset.origin === 'demo' ? 'written by this project' : dataset.ticket_source}`,
              contrast: cuts[0]!.contrasts.find(({ primary }) => primary)!,
            }))}
          />
        )}
      </div>
      {error && (
        <div className="mt-6">
          <Notice tone="problem" title={messageOf(error)} />
        </div>
      )}
      {reports?.length === 0 && (
        <div className="mt-6">
          <Notice title="No results yet">
            <code className="font-mono text-[13px]">npm run eval</code> measures the demo repository. It takes a few minutes.
          </Notice>
        </div>
      )}
      {reports?.map((report) => <Report key={report.id} report={report} />)}
    </div>
  );
}

const ORIGINS: Record<EvalReport['dataset']['origin'], string> = {
  public: 'Code and tickets were written by strangers.',
  demo: 'This project wrote the code and the tickets itself, so this is a regression test and no evidence of quality.',
  own: 'A repository on this computer. These results are not published.',
};

const CUTS: Record<EvalCut['name'], string> = {
  all: 'All cases',
  not_localized: 'Only tickets that do not name an edited file or a symbol in one',
  code_only: 'Only code files',
};

function Report({ report }: { report: EvalReport }) {
  const { dataset, cuts } = report;
  const [chosen, setChosen] = useState<EvalCut['name']>('all');
  const cut = cuts.find(({ name }) => name === chosen) ?? cuts[0]!;
  return (
    <article id={report.id} className="mt-10 max-w-[92rem] border-t-2 border-ink pt-4">
      <h2 className="text-xl font-semibold">{dataset.title}</h2>
      <p className={dataset.origin === 'demo' ? 'text-hazard-ink' : 'text-ink-soft'}>{ORIGINS[dataset.origin]}</p>
      <ul className="mt-4 flex max-w-prose list-[square] flex-col gap-1 pl-5">
        {report.statement.map((sentence) => (
          <li key={sentence}>{sentence}</li>
        ))}
      </ul>
      {cuts.length > 1 && (
        <div className="mt-6">
          <Choice label="Score" value={cut.name} options={cuts.map(({ name, cases }) => [name, `${CUTS[name]} (${cases})`])} onChange={setChosen} />
        </div>
      )}
      <div className="mt-4 grid gap-x-12 gap-y-8 wide:grid-cols-2">
        <RankerTable rows={cut.rows} />
        <Intervals
          title="Recall at 10 with the graph, minus without it"
          rows={cut.contrasts.map((contrast) => ({
            name: <span className={contrast.primary ? 'font-semibold' : ''}>{RANKERS[contrast.baseline]}</span>,
            note: contrast.primary ? 'The question this eval was made for' : undefined,
            contrast,
          }))}
        />
      </div>
      <Diagnostics found={report.diagnostics} />
      <Origin report={report} />
      <CaseTable report={report} />
    </article>
  );
}

/** Everything needed to repeat or to doubt the numbers above it. */
function Origin({ report: { dataset, ...report } }: { report: EvalReport }) {
  const facts: [string, string][] = [
    ['Cases', `${dataset.cases} (${dataset.split})`],
    ['Tickets', dataset.ticket_source],
    ['Files to choose from', `${Math.round(dataset.corpus_files_mean)} on average, ${dataset.expected_files_mean.toFixed(1)} of them edited`],
    ['Calls and references resolved', `${Math.round(100 * dataset.sites_resolved_share)}%`],
    ['Edited files that are not indexed', String(dataset.not_indexed)],
    ['Parameters', report.config_hash],
    ['Embeddings', `${report.embedding_model} ${report.embedding_digest ? short(report.embedding_digest) : ''}`],
    ['Code', `${report.code_commit.slice(0, 12)}${report.code_dirty ? ' with uncommitted changes' : ''}`],
    ['Measured', date(report.created_at)],
  ];
  return (
    <dl className="mt-6 flex flex-wrap gap-x-8 gap-y-2 border-y border-line py-3 text-[13px]">
      {facts.map(([name, value]) => (
        <div key={name}>
          <dt className="text-ink-soft">{name}</dt>
          <dd>{value}</dd>
        </div>
      ))}
      {Object.entries(dataset.excluded).length > 0 && (
        <div>
          <dt className="text-ink-soft">Left out by the rules</dt>
          <dd>
            {Object.entries(dataset.excluded)
              .map(([reason, amount]) => `${reason} (${amount})`)
              .join(', ')}
          </dd>
        </div>
      )}
    </dl>
  );
}

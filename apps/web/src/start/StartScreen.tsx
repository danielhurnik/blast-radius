import { Notice } from '@blast-radius/ui';
import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router';
import { messageOf, useSearch, useSnapshots, useStartRun, useSystem } from '../api/queries';
import { DeskProvider, useNewDesk } from '../run/desk';
import { filesOf } from '../run/draft';
import { CodeTab } from '../run/drawer/CodeTab';
import { Drawer } from '../run/drawer/Drawer';
import { QueriesTab } from '../run/drawer/QueriesTab';
import { MapPanel } from '../run/MapPanel';
import { RecentRuns } from './RecentRuns';
import { Progress } from './Progress';
import { RepositoryForm } from './RepositoryForm';
import { TicketForm } from './TicketForm';

interface Question {
  snapshot: string;
  ticket: string;
}

/** Where a ticket goes in. "Only search" draws the map without the model, so the two can be told apart. */
export function StartScreen() {
  const { data: system } = useSystem();
  const { data: snapshots = [] } = useSnapshots();
  const [chosen, setChosen] = useState<string | null>(null);
  const [searched, setSearched] = useState<Question | null>(null);
  const start = useStartRun();
  const navigate = useNavigate();

  const search = useSearch(searched);
  const files = useMemo(() => (search.data ? filesOf(search.data) : []), [search.data]);
  const desk = useNewDesk(search.data?.evidence ?? []);
  const snapshot = snapshots.find(({ id }) => id === chosen) ?? snapshots.find(({ is_demo }) => is_demo) ?? snapshots[0];
  const error = start.error ?? search.error;

  return (
    <DeskProvider value={desk}>
      <div className="grid min-h-0 flex-1 wide:grid-cols-[27rem_minmax(0,1fr)_22rem] wide:grid-rows-[minmax(0,1fr)]">
        <div className="flex flex-col gap-7 px-5 py-4 wide:overflow-y-auto wide:border-r wide:border-line">
          <TicketForm
            ready={system?.ready === true && snapshot !== undefined}
            busy={start.isPending || search.isFetching}
            onSearch={(ticket) => snapshot && setSearched({ snapshot: snapshot.id, ticket })}
            onStart={(ticket) =>
              snapshot && start.mutate({ snapshot: snapshot.id, ticket }, { onSuccess: (run) => void navigate(`/runs/${run.id}`) })
            }
          />
          {error && <Notice tone="problem" title={messageOf(error)} />}
          <RepositoryForm snapshots={snapshots} current={snapshot} onChoose={setChosen} />
        </div>
        <div className="relative h-[36rem] min-w-0 wide:h-auto">
          <MapPanel files={files} focus={desk.focus} onFocus={desk.point} onOpen={(file) => desk.open({ tab: 'code', file })} animate request={search.data ? searched : null} />
          {files.length === 0 && <Progress system={system} hasRepository={snapshot !== undefined} />}
        </div>
        <div className="px-5 py-4 wide:overflow-y-auto wide:border-l wide:border-line">
          <RecentRuns />
        </div>
      </div>
      {search.data && (
        <Drawer>
          {{
            code: () => <CodeTab snapshot={search.data.snapshot} files={search.data.ranked} />,
            queries: () => <QueriesTab queries={search.data.queries} />,
          }}
        </Drawer>
      )}
    </DeskProvider>
  );
}

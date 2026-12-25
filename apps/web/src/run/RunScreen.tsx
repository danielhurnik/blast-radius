import { ApiError, type Connection, type RunEvent } from '@blast-radius/api-client';
import { Notice } from '@blast-radius/ui';
import { useMemo } from 'react';
import { Link, useParams } from 'react-router';
import { useAgentGraph, useRunDetail } from '../api/queries';
import { BriefSheet } from './brief/BriefSheet';
import { DecisionBar } from './brief/DecisionBar';
import { DeskProvider, useNewDesk } from './desk';
import { mapFilesOf } from './draft';
import { AuditTab } from './drawer/AuditTab';
import { CodeTab } from './drawer/CodeTab';
import { Drawer } from './drawer/Drawer';
import { EventsTab } from './drawer/EventsTab';
import { QueriesTab } from './drawer/QueriesTab';
import { TraceTab } from './drawer/TraceTab';
import { MapPanel } from './MapPanel';
import { ProvenanceLine } from './ProvenanceLine';
import { RunActions } from './RunActions';
import type { RunState } from './state';
import { StepRail } from './StepRail';
import { TicketText } from './TicketText';
import { useRun } from './use-run';

export function RunScreen() {
  const { id = '' } = useParams();
  return <FollowedRun key={id} runId={id} />;
}

function FollowedRun({ runId }: { runId: string }) {
  const { error } = useRunDetail(runId);
  const run = useRun(runId);
  if (error instanceof ApiError && error.status === 404) {
    return (
      <div className="p-8">
        <Notice title="There is no such run">
          It may have been deleted.{' '}
          <Link to="/" className="underline">
            Start a new one
          </Link>
        </Notice>
      </div>
    );
  }
  return <RunView runId={runId} {...run} />;
}

interface RunViewProps {
  runId: string;
  state: RunState;
  events: RunEvent[];
  connection: Connection;
  live: boolean;
}

const OVER = new Set<RunState['status']>(['approved', 'closed', 'failed', 'cancelled']);

/** One run: the ticket on the left, what it touches in the middle, the brief on the right, the evidence below. */
export function RunView({ runId, state, events, connection, live }: RunViewProps) {
  const { data: graph } = useAgentGraph();
  const desk = useNewDesk(state.evidence);
  const files = useMemo(() => mapFilesOf(state), [state]);
  const over = OVER.has(state.status);
  const origin = state.origin;

  // Searching again needs the graphics card, which belongs to the model until the run pauses.
  const idle = over || state.status === 'awaiting_signoff';
  const request = useMemo(() => (origin && idle ? { snapshot: origin.snapshot, ticket: origin.ticket } : null), [origin, idle]);

  function openFile(file: string) {
    const evidence = files.find((found) => found.file === file)?.evidence[0];
    desk.open(evidence ? { tab: 'code', evidence } : { tab: 'code', file });
  }

  return (
    <DeskProvider value={desk}>
      <ProvenanceLine runId={runId} state={state} connection={connection}>
        <RunActions runId={runId} over={over} hasBrief={state.brief !== null} />
      </ProvenanceLine>
      <div className="grid min-h-0 flex-1 mid:max-wide:grid-cols-[19rem_1fr] wide:grid-cols-[19rem_minmax(0,1fr)_minmax(31rem,32%)] wide:grid-rows-[minmax(0,1fr)] print:block">
        <div className="flex flex-col gap-6 px-5 py-4 wide:overflow-y-auto wide:border-r wide:border-line print:hidden">
          <section aria-label="Ticket">
            <h2 className="label-caps mb-1 text-ink-soft">Ticket</h2>
            {origin ? <TicketText text={origin.ticket} terms={state.terms} /> : <Queue ahead={state.ahead} />}
          </section>
          <section aria-label="Steps">
            <h2 className="label-caps mb-2 text-ink-soft">Agent</h2>
            {graph && <StepRail graph={graph} state={state} />}
          </section>
        </div>
        <div className="h-[36rem] min-w-0 mid:max-wide:order-first mid:max-wide:col-span-2 wide:h-auto print:hidden">
          <MapPanel files={files} focus={desk.focus} onFocus={desk.point} onOpen={openFile} animate={live} request={request} />
        </div>
        <div className="flex min-h-0 min-w-0 flex-col border-line bg-panel wide:border-l">
          <div className="min-h-0 flex-1 wide:overflow-y-auto">
            {state.error && (
              <div className="px-7 pt-5">
                <Notice tone="problem" title={state.error} />
              </div>
            )}
            <BriefSheet state={state} />
          </div>
          {state.waiting && state.brief && (
            <DecisionBar key={state.waiting.interrupt_id} runId={runId} waiting={state.waiting} brief={state.brief} />
          )}
        </div>
      </div>
      <Drawer>
        {{
          code: () => <CodeTab snapshot={origin?.snapshot ?? ''} files={state.files} />,
          queries: () => <QueriesTab queries={state.queries} />,
          trace: () => <TraceTab runId={runId} live={!over} />,
          events: () => <EventsTab events={events} />,
          audit: () => <AuditTab runId={runId} />,
        }}
      </Drawer>
    </DeskProvider>
  );
}

function Queue({ ahead }: { ahead: number }) {
  if (ahead === 0) return <p className="text-ink-soft">Starting.</p>;
  return <Notice title={ahead === 1 ? 'One run is ahead of this one' : `${ahead} runs are ahead of this one`}>The graphics card does one at a time.</Notice>;
}

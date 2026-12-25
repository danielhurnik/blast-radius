import { Notice } from '@blast-radius/ui';
import { messageOf, useAudit } from '../api/queries';
import { AuditTable, ChainState } from './AuditTable';

export function AuditScreen() {
  const { data, error } = useAudit();
  return (
    <div className="flex flex-col gap-6 px-5 py-6 wide:overflow-y-auto wide:px-10">
      <div className="max-w-prose">
        <h1 className="text-2xl font-semibold">Audit log</h1>
        <p className="mt-2">
          Every start, decision and end of a run, in the order in which it happened. Rows are only ever added. There is no login, so the log
          names the Windows account and what the reviewer has typed, and says which decisions came from the autopilot.
        </p>
      </div>
      <div className="max-w-4xl">
        <ChainState />
      </div>
      {error && <Notice tone="problem" title={messageOf(error)} />}
      {data?.length === 0 && <Notice title="The log is empty">It begins with the first run.</Notice>}
      {data && data.length > 0 && <AuditTable entries={data} withRun />}
    </div>
  );
}

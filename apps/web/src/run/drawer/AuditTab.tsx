import { Notice } from '@blast-radius/ui';
import { messageOf, useAudit } from '../../api/queries';
import { AuditTable, ChainState } from '../../audit/AuditTable';

export function AuditTab({ runId }: { runId: string }) {
  const { data, error } = useAudit(runId);
  return (
    <div className="flex flex-col gap-4 px-5 py-4">
      <ChainState />
      {error && <Notice tone="problem" title={messageOf(error)} />}
      {data && <AuditTable entries={data} />}
    </div>
  );
}

import { useState, type ComponentProps } from 'react';
import { useNavigate } from 'react-router';
import { messageOf, useCancel, usePurge } from '../api/queries';

interface RunActionsProps {
  runId: string;
  over: boolean;
  hasBrief: boolean;
}

export function RunActions({ runId, over, hasBrief }: RunActionsProps) {
  const cancel = useCancel(runId);
  const purge = usePurge(runId);
  const navigate = useNavigate();
  const [asking, setAsking] = useState(false);
  const error = cancel.error ?? purge.error;

  if (asking) {
    return (
      <div role="group" aria-label="Delete this run" className="flex flex-wrap items-center gap-x-4 text-ink">
        <span>Delete ticket, brief, events and trace for good? The audit log keeps its rows, with the reasons that were given.</span>
        <Action className="text-hazard-ink" disabled={purge.isPending} onClick={() => purge.mutate(undefined, { onSuccess: () => void navigate('/') })}>
          Delete
        </Action>
        <Action onClick={() => setAsking(false)}>Keep</Action>
      </div>
    );
  }
  return (
    <>
      {error && (
        <span role="alert" className="text-hazard-ink">
          {messageOf(error)}
        </span>
      )}
      {hasBrief && (
        <>
          <a href={`${import.meta.env.BASE_URL}api/runs/${encodeURIComponent(runId)}/brief.md`} download={`brief-${runId.slice(0, 8)}.md`} className={LOOK}>
            Markdown
          </a>
          <Action onClick={() => window.print()}>Print</Action>
        </>
      )}
      {over ? (
        <Action onClick={() => setAsking(true)}>Delete run</Action>
      ) : (
        <Action disabled={cancel.isPending} onClick={() => cancel.mutate(undefined)}>
          Cancel run
        </Action>
      )}
    </>
  );
}

const LOOK = 'cursor-pointer underline decoration-line underline-offset-3 hover:text-ink hover:decoration-ink disabled:opacity-50';

function Action({ className = '', ...rest }: ComponentProps<'button'>) {
  return <button type="button" className={`${LOOK} ${className}`} {...rest} />;
}

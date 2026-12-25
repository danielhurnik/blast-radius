import type { Brief, SignoffRequest, SignoffRequested } from '@blast-radius/api-client';
import { Button, Notice } from '@blast-radius/ui';
import { useId, useState, type FormEvent } from 'react';
import { useDecide } from '../../api/queries';

interface DecisionBarProps {
  runId: string;
  waiting: SignoffRequested;
  brief: Brief;
}

/**
 * The only place where a run can be approved. The answer names the question and the exact brief it was given for, so a
 * page that was left open cannot sign something that nobody has read.
 */
export function DecisionBar({ runId, waiting, brief }: DecisionBarProps) {
  const { mutate, isPending, error } = useDecide(runId);
  const [bouncing, setBouncing] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [reviewer, setReviewer] = useState('');
  const [acknowledged, setAcknowledged] = useState(false);
  const ids = { feedback: useId(), reviewer: useId() };
  const unresolved = brief.check_status === 'unresolved';

  function decide(decision: SignoffRequest['decision']) {
    mutate({
      decision,
      feedback: decision === 'bounce' ? feedback.trim() : '',
      reviewer: reviewer.trim(),
      acknowledge_unresolved: decision === 'approve' && unresolved && acknowledged,
      interrupt_id: waiting.interrupt_id,
      brief_sha256: waiting.brief_sha256,
    });
  }

  function sendBack(event: FormEvent) {
    event.preventDefault();
    if (feedback.trim()) decide('bounce');
  }

  return (
    <section aria-label="Decision" className="border-t-2 border-ink bg-panel px-7 py-4 print:hidden">
      {error && (
        <div className="mb-3">
          <Notice tone="problem" title={error.message} />
        </div>
      )}
      {bouncing ? (
        <form onSubmit={sendBack} className="flex flex-col gap-3">
          <label htmlFor={ids.feedback} className="font-medium">
            What should be different?
          </label>
          <textarea
            id={ids.feedback}
            autoFocus
            required
            rows={3}
            maxLength={2000}
            value={feedback}
            onChange={(event) => setFeedback(event.target.value)}
            className="border border-ink bg-panel p-2"
          />
          <div className="flex gap-3">
            <Button type="submit" look="primary" disabled={isPending || !feedback.trim()}>
              Send back
            </Button>
            <Button onClick={() => setBouncing(false)}>Keep the brief</Button>
          </div>
        </form>
      ) : (
        <div className="flex flex-col gap-3">
          {unresolved && (
            <label className="flex items-start gap-2">
              <input type="checkbox" className="mt-1 accent-ink" checked={acknowledged} onChange={(event) => setAcknowledged(event.target.checked)} />I
              approve although the check objects.
            </label>
          )}
          <div className="flex flex-wrap items-end gap-3">
            <Button look="approve" disabled={isPending || (unresolved && !acknowledged)} onClick={() => decide('approve')}>
              Approve
            </Button>
            <Button disabled={isPending} onClick={() => setBouncing(true)}>
              Send back…
            </Button>
            <div className="ml-auto">
              <label htmlFor={ids.reviewer} className="block text-[13px] text-ink-soft" title="Written to the audit log as an unverified name.">
                Your name (not verified)
              </label>
              <input
                id={ids.reviewer}
                value={reviewer}
                maxLength={80}
                onChange={(event) => setReviewer(event.target.value)}
                className="w-44 border border-line bg-panel px-2 py-1"
              />
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

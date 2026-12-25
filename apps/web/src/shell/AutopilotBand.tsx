import { Link } from 'react-router';
import { useAutopilot } from './use-autopilot';

/** The only dark part of the page, so that nobody mistakes the demo for a person at work. */
export function AutopilotBand() {
  const autopilot = useAutopilot();
  if (!autopilot) return null;
  const { news, takeOver } = autopilot;

  return (
    <section aria-label="Demo" className="flex min-h-14 flex-wrap items-center gap-x-6 gap-y-2 bg-ink px-5 py-2.5 text-panel print:hidden">
      <p className="label-caps font-semibold">{news?.taken_over ? 'You have the controls' : 'Autopilot'}</p>
      <p aria-live="polite" className="min-w-72 flex-1 text-[17px] leading-snug">
        {news?.taken_over ? 'The demo does nothing more.' : (news?.caption ?? 'The demo is starting.')}
      </p>
      {news?.active ? (
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={takeOver}
            className="cursor-pointer border border-panel px-3 py-1.5 font-medium outline-panel hover:bg-panel hover:text-ink"
          >
            Take over
          </button>
          <span className="text-line">or press any key</span>
        </div>
      ) : (
        news && (
          <Link to="/" className="underline underline-offset-4 outline-panel">
            Try a ticket yourself
          </Link>
        )
      )}
    </section>
  );
}

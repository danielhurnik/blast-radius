import type { DemoTicket } from '@blast-radius/api-client';
import { Button } from '@blast-radius/ui';
import { useId, useState, type FormEvent } from 'react';
import { useDemoTickets } from '../api/queries';

interface TicketFormProps {
  ready: boolean;
  busy: boolean;
  onStart: (ticket: string) => void;
  onSearch: (ticket: string) => void;
}

type Voice = 'plain' | 'developer';

const VOICES: Record<Voice, string> = { plain: 'As reported', developer: 'As a developer would write it' };

export function TicketForm({ ready, busy, onStart, onSearch }: TicketFormProps) {
  const { data: tickets = [] } = useDemoTickets();
  const [ticket, setTicket] = useState<DemoTicket | null>(null);
  const [voice, setVoice] = useState<Voice>('plain');
  const [written, setWritten] = useState<string | null>(null);
  const field = useId();

  // Somebody's own text always wins. Until there is one, the field shows an example.
  const example = ticket ?? tickets[0];
  const text = written ?? example?.[voice] ?? '';
  const possible = ready && !busy && text.trim().length >= 8;

  function choose(next: DemoTicket) {
    setTicket(next);
    setWritten(null);
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (possible) onStart(text.trim());
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3">
      <div className="flex items-baseline justify-between">
        <label htmlFor={field} className="text-lg font-semibold">
          Ticket
        </label>
        {written === null && example && <span className="text-[13px] text-ink-soft">From a {example.reporter}</span>}
      </div>
      <textarea
        id={field}
        rows={11}
        maxLength={20_000}
        value={text}
        placeholder="Paste a ticket: what is wrong, or what somebody wants."
        onChange={(event) => setWritten(event.target.value)}
        className="border border-ink bg-panel p-3 leading-normal placeholder:text-ink-soft"
      />
      {written === null && example && (
        <fieldset className="flex flex-wrap gap-x-5 gap-y-1">
          <legend className="sr-only">Wording</legend>
          {(Object.keys(VOICES) as Voice[]).map((name) => (
            <label key={name} className="flex cursor-pointer items-center gap-1.5">
              <input type="radio" name="voice" className="accent-ink" checked={voice === name} onChange={() => setVoice(name)} />
              {VOICES[name]}
            </label>
          ))}
        </fieldset>
      )}
      <div className="flex flex-wrap gap-3">
        <Button type="submit" look="primary" disabled={!possible}>
          Map the blast radius
        </Button>
        <Button disabled={!possible} onClick={() => onSearch(text.trim())}>
          Only search
        </Button>
      </div>
      {tickets.length > 0 && (
        <section aria-label="Example tickets" className="mt-2">
          <h2 className="label-caps mb-1 text-ink-soft">Tickets of the demo repository</h2>
          <ul className="flex flex-col">
            {tickets.map((item) => (
              <li key={item.id} className="border-t border-line">
                <button
                  type="button"
                  aria-pressed={written === null && item === example}
                  onClick={() => choose(item)}
                  className={`w-full cursor-pointer py-1.5 text-left hover:underline ${written === null && item === example ? 'font-semibold' : ''}`}
                >
                  {item.title}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </form>
  );
}

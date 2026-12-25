import type { TicketTerm } from '@blast-radius/api-client';
import { count } from '@blast-radius/ui';
import { cut } from './cut';

/** The ticket with everything underlined that the text search used: dotted for a word, solid for a name or a path. */
export function TicketText({ text, terms }: { text: string; terms: readonly TicketTerm[] }) {
  return (
    <p className="max-w-prose whitespace-pre-wrap">
      {cut(text, terms).map(({ text, term }, index) =>
        term ? (
          <span
            key={index}
            title={`Found in ${count(term.hits, 'candidate file')}`}
            className={`underline underline-offset-3 ${term.kind === 'word' ? 'decoration-ink-soft decoration-dotted' : 'decoration-ink'}`}
          >
            {text}
          </span>
        ) : (
          text
        ),
      )}
    </p>
  );
}

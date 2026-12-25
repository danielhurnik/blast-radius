import type { TicketTerm } from '@blast-radius/api-client';

export interface Piece {
  text: string;
  term?: TicketTerm;
}

/** Python counts characters, JavaScript counts UTF-16 units. They differ after an emoji, hence the array. */
export function cut(text: string, terms: readonly TicketTerm[]): Piece[] {
  const characters = Array.from(text);
  const slice = (from: number, to?: number) => characters.slice(from, to).join('');
  const pieces: Piece[] = [];
  let at = 0;
  for (const term of terms.toSorted((a, b) => a.start - b.start)) {
    if (term.start < at) continue;
    if (term.start > at) pieces.push({ text: slice(at, term.start) });
    pieces.push({ text: slice(term.start, term.end), term });
    at = term.end;
  }
  if (at < characters.length) pieces.push({ text: slice(at) });
  return pieces;
}

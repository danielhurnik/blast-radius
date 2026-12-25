import type { TicketTerm } from '@blast-radius/api-client';
import { expect, it } from 'vitest';
import { cut } from './cut';

const term = (start: number, end: number): TicketTerm => ({ text: '', start, end, kind: 'word', hits: 1 });
const parts = (text: string, ...terms: TicketTerm[]) => cut(text, terms).map((piece) => (piece.term ? `[${piece.text}]` : piece.text));

it('underlines what the search used', () => {
  expect(parts('a payout is short', term(12, 17), term(2, 8))).toEqual(['a ', '[payout]', ' is ', '[short]']);
});

it('counts characters like Python does, also behind an emoji', () => {
  expect(parts('💶💶 fee', term(3, 6))).toEqual(['💶💶 ', '[fee]']);
});

it('shows every character once when terms overlap', () => {
  expect(parts('payout fee', term(0, 6), term(3, 10)).join('').replace(/[[\]]/g, '')).toBe('payout fee');
});

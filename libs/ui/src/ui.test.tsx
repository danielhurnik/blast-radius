import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { count, duration, list, Notice, Path, short } from './index';

afterEach(cleanup);

it.each([
  [0.2, '<1 ms'],
  [840, '840 ms'],
  [1240, '1.2 s'],
  [59_960, '1 min 0 s'],
  [125_000, '2 min 5 s'],
])('%d ms are written as %s', (ms, text) => {
  expect(duration(ms)).toBe(text);
});

it('counts in proper English', () => {
  expect([count(1, 'file'), count(0, 'file'), count(1200, 'match', 'matches')]).toEqual(['1 file', '0 files', '1,200 matches']);
  expect([list([]), list(['a']), list(['a', 'b', 'c'])]).toEqual(['', 'a', 'a, b and c']);
});

it('shortens a digest with or without its algorithm', () => {
  expect(short(`sha256:${'ab'.repeat(32)}`)).toBe('abababababab');
});

it('keeps the whole path readable', () => {
  render(<Path path="server/larkspur/money.py" />);
  expect(document.body).toHaveProperty('textContent', 'server/larkspur/money.py');
});

it('announces a problem, but not a hint', () => {
  render(<Notice title="Nothing here yet" />);
  expect(screen.queryByRole('alert')).toBeNull();
  render(<Notice tone="problem" title="Neo4j has stopped" />);
  expect(screen.getByRole('alert').textContent).toContain('Neo4j has stopped');
});

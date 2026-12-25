import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { ImpactMap, ImpactTable, type ImpactMapProps } from './index';
import { ledgerFiles } from './sample';

const files = ledgerFiles();

afterEach(cleanup);

function Map({ onOpen = () => {} }: Partial<ImpactMapProps>) {
  const [focus, setFocus] = useState<string | null>(null);
  return <ImpactMap files={files} focus={focus} onFocus={setFocus} onOpen={onOpen} />;
}

it('is one stop for the Tab key, and the arrow keys move inside it', () => {
  render(<Map />);
  const marks = screen.getAllByRole('button');
  expect(marks).toHaveLength(files.length);
  expect(marks.filter((mark) => mark.tabIndex === 0)).toHaveLength(1);

  const first = marks.find((mark) => mark.tabIndex === 0)!;
  first.focus();
  fireEvent.keyDown(first, { key: 'ArrowUp' });
  expect(document.activeElement).not.toBe(first);
  expect(screen.getAllByRole('button').filter((mark) => mark.tabIndex === 0)).toEqual([document.activeElement]);
});

it('says in words what a mark shows', () => {
  render(<Map />);
  expect(screen.getByRole('button', { name: /^server\/larkspur\/money\.py, most likely to change, matches the ticket/ })).toBeTruthy();
  expect(screen.getByRole('button', { name: /handlers\/statements\.py, not shown to the model, uses money\.py over 2 steps$/ })).toBeTruthy();
});

it('opens a file with the pointer and with the keyboard', () => {
  const onOpen = vi.fn();
  render(<Map onOpen={onOpen} />);
  const mark = screen.getByRole('button', { name: /^server\/larkspur\/money\.py/ });
  fireEvent.click(mark);
  fireEvent.keyDown(mark, { key: 'Enter' });
  expect(onOpen.mock.calls).toEqual([['server/larkspur/money.py'], ['server/larkspur/money.py']]);
});

it('lists the same files as a table', () => {
  render(<ImpactTable files={files} focus={null} onFocus={() => {}} onOpen={() => {}} />);
  expect(screen.getAllByRole('row')).toHaveLength(files.length + 1);
});

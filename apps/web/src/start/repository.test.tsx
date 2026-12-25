import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it } from 'vitest';
import { fakeApi, problem } from '../testing/fake-api';
import { renderPage } from '../testing/render';
import { RepositoryForm } from './RepositoryForm';

const PATH = 'Folder of a git repository on this computer';

async function browse(answer: unknown) {
  const calls = fakeApi({ 'POST /api/folder': answer, 'POST /api/snapshots': {} });
  renderPage(<RepositoryForm snapshots={[]} current={undefined} onChoose={() => undefined} />);
  await userEvent.click(screen.getByText('Index another repository'));
  await userEvent.type(screen.getByLabelText(PATH), 'typed');
  await userEvent.click(screen.getByRole('button', { name: 'Browse…' }));
  return calls;
}

it('takes the folder that was chosen in the window', async () => {
  const calls = await browse({ path: 'C:\\code\\shop' });
  expect(await screen.findByDisplayValue('C:\\code\\shop')).toBeVisible();
  await userEvent.click(screen.getByRole('button', { name: 'Index' }));
  expect(calls.at(-1)).toEqual({ route: 'POST /api/snapshots', body: { path: 'C:\\code\\shop', ref: 'HEAD' } });
});

it('keeps what was typed when the window is closed without a choice', async () => {
  await browse({ path: null });
  expect(screen.getByLabelText(PATH)).toHaveValue('typed');
});

it('says so when no window can be shown', async () => {
  await browse(problem(503, 'unavailable', 'Type the path instead.'));
  expect(await screen.findByText('Type the path instead.')).toBeVisible();
});

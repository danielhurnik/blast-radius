import type { DemoState } from '@blast-radius/api-client';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useLocation } from 'react-router';
import { beforeEach, expect, it } from 'vitest';
import { fakeApi, type Call } from '../testing/fake-api';
import { renderPage } from '../testing/render';
import { AutopilotBand } from './AutopilotBand';

const TAKE_OVER = 'POST /api/demo/take-over';
const says = (more: Partial<DemoState>): DemoState => ({
  active: true,
  beat: 'search',
  caption: 'The search has found ten files.',
  run_id: null,
  show: 'run',
  taken_over: false,
  ...more,
});

let answers: Record<string, unknown>;
let calls: Call[];

beforeEach(() => {
  answers = { 'GET /api/system': { demo: true, ready: true }, 'GET /api/demo': says({}), [TAKE_OVER]: says({ active: false, taken_over: true }) };
  calls = fakeApi(answers);
});

function Address() {
  return <output>{useLocation().pathname}</output>;
}

const show = () => renderPage(<><AutopilotBand /><Address /></>);
const address = () => screen.getByRole('status').textContent;
const takeOvers = () => calls.filter((call) => call.route === TAKE_OVER);

it('is not there unless this is a demo', async () => {
  answers['GET /api/system'] = { demo: false, ready: true };
  show();
  await waitFor(() => expect(calls).toHaveLength(1));
  expect(screen.queryByRole('region', { name: 'Demo' })).toBeNull();
});

it('goes where the demo goes', async () => {
  answers['GET /api/demo'] = says({ run_id: 'r1' });
  show();
  await waitFor(() => expect(address()).toBe('/runs/r1'));
  answers['GET /api/demo'] = says({ run_id: 'r1', show: 'evals' });
  await waitFor(() => expect(address()).toBe('/evals'), { timeout: 2500 });
});

it('keeps the last message while the API restarts and has forgotten it', async () => {
  answers['GET /api/demo'] = says({ run_id: 'r1' });
  show();
  await screen.findByText('The search has found ten files.');
  const asked = calls.length;
  answers['GET /api/demo'] = says({ active: false, beat: '', caption: '' });
  await waitFor(() => expect(calls.length).toBeGreaterThan(asked), { timeout: 2500 });
  expect(screen.getByText('The search has found ten files.')).toBeVisible();
  expect(address()).toBe('/runs/r1');
});

it('stops the demo on any key, but not on one that means nothing to the page', async () => {
  show();
  await screen.findByRole('button', { name: 'Take over' });
  await userEvent.keyboard('{Shift}{F11}{Control>}+{/Control}');
  expect(takeOvers()).toHaveLength(0);
  answers['GET /api/demo'] = says({ active: false, taken_over: true });
  await userEvent.keyboard(' ');
  expect(takeOvers()).toHaveLength(1);
  expect(await screen.findByText('You have the controls')).toBeVisible();
  await userEvent.keyboard('x');
  expect(takeOvers()).toHaveLength(1);
});

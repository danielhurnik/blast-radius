import type { EvalContrast, EvalReport } from '@blast-radius/api-client';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it } from 'vitest';
import { fakeApi } from '../testing/fake-api';
import { renderPage } from '../testing/render';
import { EvalsScreen } from './EvalsScreen';

const contrast = (more: Partial<EvalContrast>): EvalContrast => ({
  baseline: 'hybrid',
  treatment: 'hybrid+graph',
  metric: 'recall_at_10',
  primary: true,
  mean_difference: 0.03,
  ci_low: 0.004,
  ci_high: 0.06,
  p_value: 0.03,
  wins: 2,
  ties: 1,
  losses: 0,
  verdict: 'better',
  ...more,
});

const row = (ranker: EvalReport['cuts'][number]['rows'][number]['ranker'], recall: number) => ({
  ranker,
  recall_at_10: recall,
  recall_at_5: recall,
  hit_at_1: recall,
  mrr: recall,
  ndcg_at_10: recall,
});

const report = (id: string, origin: EvalReport['dataset']['origin']): EvalReport => ({
  id,
  created_at: '2026-12-25T10:00:00Z',
  dataset: {
    name: id,
    title: `Tickets of ${id}`,
    origin,
    ticket_source: 'issues',
    split: 'all',
    cases: 2,
    corpus_files_mean: 100,
    expected_files_mean: 1.5,
    not_indexed: 1,
    localized_cases: 1,
    sites_resolved_share: 0.7,
    excluded: { 'a revert': 4 },
    sha256: '0'.repeat(64),
  },
  code_commit: 'a'.repeat(40),
  code_dirty: false,
  config_hash: '0123456789ab',
  embedding_model: 'embedder',
  embedding_digest: 'd'.repeat(64),
  scored_before: 0,
  parameters_changed: false,
  cuts: [
    { name: 'all', cases: 2, rows: [row('hybrid', 0.5), row('hybrid+graph', 0.75), row('random', 0.1)], contrasts: [contrast({})] },
    {
      name: 'not_localized',
      cases: 1,
      rows: [row('hybrid', 0.4), row('hybrid+graph', 0.3), row('random', 0.1)],
      contrasts: [contrast({ mean_difference: -0.1, ci_low: -0.3, ci_high: -0.05, verdict: 'worse' })],
    },
  ],
  diagnostics: { entry_points: { hybrid: 0.8 }, reach_cases: 1, reach: [{ way: 'similar', found: 0.4, files: 9 }] },
  cases: [
    {
      id: '10',
      title: 'The later one',
      commit: null,
      parent: 'b'.repeat(40),
      kind_of_change: null,
      localized: false,
      expected: ['src/right.py', 'src/missed.py'],
      top: { 'hybrid+graph': ['src/other.py', 'src/right.py'] },
      recall_at_10: { hybrid: 0, 'hybrid+graph': 0.5 },
    },
    {
      id: '9',
      title: 'The earlier one',
      commit: null,
      parent: 'b'.repeat(40),
      kind_of_change: null,
      localized: true,
      expected: ['src/right.py'],
      top: { 'hybrid+graph': ['src/other.py'] },
      recall_at_10: { hybrid: 1, 'hybrid+graph': 0 },
    },
  ],
  statement: ['A sentence that was made from the numbers.'],
});

it('shows an interval that only just misses zero as one that misses it', async () => {
  fakeApi({ 'GET /api/evals': [report('requests', 'public')] });
  renderPage(<EvalsScreen />);
  expect(await screen.findByText('+0.030 (+0.004 to +0.060)')).toBeVisible();
  expect(screen.getByText('The graph helps.')).toBeVisible();
  expect(screen.getByText('A sentence that was made from the numbers.')).toBeVisible();
});

it('shows how close to zero an interval ends, and how the reasons for leaving cases out add up', async () => {
  const close = report('requests', 'public');
  close.cuts[0]!.contrasts = [contrast({ ci_low: 0.0001, wins: 1 })];
  fakeApi({ 'GET /api/evals': [close] });
  renderPage(<EvalsScreen />);
  expect(await screen.findByText('+0.030 (+0.0001 to +0.060)')).toBeVisible();
  expect(screen.getByText(/^Better in 1 case, the same in 1, worse in 0\./)).toBeVisible();
  expect(screen.getByText('a revert (4)')).toBeVisible();
});

it('says which results this project has made up itself', async () => {
  fakeApi({ 'GET /api/evals': [report('requests', 'public'), report('ledger', 'demo')] });
  renderPage(<EvalsScreen />);
  expect(await screen.findByText(/^This project wrote the code and the tickets itself/)).toBeVisible();
  const overview = screen.getAllByRole('figure')[0]!;
  expect(within(overview).getByRole('link', { name: 'Tickets of ledger' })).toHaveAttribute('href', '#ledger');
  expect(within(overview).getByText('2 cases, written by this project')).toBeVisible();
  expect(within(overview).getByText('2 cases, issues')).toBeVisible();
});

it('scores only some of the cases when asked to', async () => {
  fakeApi({ 'GET /api/evals': [report('requests', 'public')] });
  renderPage(<EvalsScreen />);
  await userEvent.selectOptions(await screen.findByLabelText('Score'), 'not_localized');
  expect(screen.getByText('The graph hurts.')).toBeVisible();
  expect(screen.getByRole('row', { name: /^Words and meaning, then graph 0\.30/ })).toBeVisible();
});

it('lists every case, and what was found and missed in it', async () => {
  fakeApi({ 'GET /api/evals': [report('requests', 'public')] });
  renderPage(<EvalsScreen />);
  const cases = await screen.findByText('2 cases, one by one');
  expect(screen.queryByText('The earlier one', { exact: false })).not.toBeInTheDocument();
  await userEvent.click(cases);
  await screen.findByText('The earlier one', { exact: false });
  const titles = () => screen.getAllByText(/^The (earlier|later) one$/, { exact: false }).map((found) => found.textContent?.trim());
  expect(titles()).toEqual(['9 The earlier one', '10 The later one']);
  await userEvent.selectOptions(screen.getByLabelText('Order'), 'best');
  expect(titles()).toEqual(['10 The later one', '9 The earlier one']);
  await userEvent.click(screen.getByText('The later one', { exact: false }));
  expect(await screen.findByText('missed.py')).toBeVisible();
});

it('says how to get results when there are none', async () => {
  fakeApi({ 'GET /api/evals': [] });
  renderPage(<EvalsScreen />);
  expect(await screen.findByText('No results yet')).toBeVisible();
});

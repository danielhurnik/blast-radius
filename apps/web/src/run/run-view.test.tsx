import type { AgentGraph } from '@blast-radius/api-client';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fakeApi, problem, type Call } from '../testing/fake-api';
import { renderPage } from '../testing/render';
import { analysed, approved, begun, brief, decided, finding, log, planned, RUN, searched, submitted, type Payload } from '../testing/run-log';
import { RunView } from './RunScreen';
import { replay } from './state';

const graph: AgentGraph = {
  nodes: [
    { id: 'retrieve', label: 'Search' },
    { id: 'analyse', label: 'Judge the evidence' },
    { id: 'plan', label: 'Plan' },
    { id: 'critic', label: 'Check' },
    { id: 'signoff', label: 'Decision' },
    { id: 'finalize', label: 'Finish' },
  ],
  edges: [
    { source: 'critic', target: 'plan', conditional: true },
    { source: 'signoff', target: 'plan', conditional: true },
  ],
};

const waiting = [...begun, ...searched, ...analysed, ...planned('Round half up'), ...submitted()];
const SIGNOFF = `POST /api/runs/${RUN}/signoff`;

let calls: Call[];
beforeEach(() => {
  calls = fakeApi({ 'GET /api/agent': graph, [SIGNOFF]: {} });
});

function show(payloads: Payload[], address?: string) {
  const events = log(...payloads);
  return renderPage(<RunView runId={RUN} state={replay(events)} events={events} connection="open" live={false} />, address);
}

const decision = () => screen.getByRole('region', { name: 'Decision' });
const button = (name: string) => screen.getByRole('button', { name });
const signoffs = () => calls.filter((call) => call.route === SIGNOFF).map((call) => call.body);

describe('what the model says about a piece', () => {
  const under = (heading: string) => within(screen.getByRole('heading', { name: heading }).parentElement!);

  it('can be read before the pieces are sorted', () => {
    show([...begun, ...searched, ...analysed.slice(0, 4)]);
    expect(under('May have to change').getByText('Rounds')).toBeVisible();
    expect(screen.queryByRole('heading', { name: 'Most likely to change' })).toBeNull();
  });

  it('is sorted at the end', () => {
    show([...begun, ...searched, ...analysed]);
    expect(under('Most likely to change').getByText('Why E01')).toBeVisible();
    expect(screen.queryByRole('heading', { name: 'May have to change' })).toBeNull();
  });
});

describe('deciding about a brief', () => {
  it('approves exactly the brief that is on the screen', async () => {
    show(waiting);
    await userEvent.type(screen.getByLabelText('Your name (not verified)'), ' Dana ');
    await userEvent.click(button('Approve'));
    expect(signoffs()).toEqual([
      {
        decision: 'approve',
        feedback: '',
        reviewer: 'Dana',
        acknowledge_unresolved: false,
        interrupt_id: 'ask-1',
        brief_sha256: brief().sha256,
      },
    ]);
  });

  it('sends a brief back only with a reason', async () => {
    show(waiting);
    await userEvent.click(button('Send back…'));
    expect(button('Send back')).toBeDisabled();
    await userEvent.type(screen.getByLabelText('What should be different?'), 'Name the test.');
    await userEvent.click(button('Send back'));
    expect(signoffs()).toEqual([expect.objectContaining({ decision: 'bounce', feedback: 'Name the test.' })]);
  });

  it('asks for an extra tick when the check still objects', async () => {
    const unresolved = brief({ check_status: 'unresolved' });
    show(waiting.map((event) => (event.type === 'brief.ready' ? { ...event, brief: unresolved } : event)));
    expect(button('Approve')).toBeDisabled();
    await userEvent.click(screen.getByLabelText('I approve although the check objects.'));
    await userEvent.click(button('Approve'));
    expect(signoffs()).toEqual([expect.objectContaining({ decision: 'approve', acknowledge_unresolved: true })]);
  });

  it('says why a decision was refused', async () => {
    fakeApi({ 'GET /api/agent': graph, [SIGNOFF]: problem(409, 'stale_signoff', 'This brief has been replaced. Read the new one.') });
    show(waiting);
    await userEvent.click(button('Approve'));
    expect(await within(decision()).findByRole('alert')).toHaveTextContent('This brief has been replaced.');
  });

  it.each([
    ['before there is a brief', waiting.slice(0, -2)],
    ['after the decision', [...waiting, ...decided('approve')]],
  ])('is not possible %s', (_, payloads) => {
    show(payloads);
    expect(screen.queryByRole('region', { name: 'Decision' })).toBeNull();
  });
});

describe('the title block', () => {
  const by = (actor_kind: 'human' | 'autopilot', claimed_name = '') =>
    [...waiting, ...decided('approve').map((event) => (event.type === 'signoff.decided' ? { ...event, actor_kind, claimed_name } : event)), ...approved] as Payload[];

  it('never lets the autopilot pass for a person', () => {
    show(by('autopilot', 'Dana'));
    expect(screen.getByText('Autopilot, not a person')).toBeVisible();
    expect(screen.queryByText(/Dana/)).toBeNull();
  });

  it('says that a name is only claimed', () => {
    show(by('human', 'Dana'));
    expect(screen.getByText('Dana (name not verified)')).toBeVisible();
  });
});

it('marks scripted answers so that nobody can take them for a model', () => {
  const scripted = brief();
  scripted.provenance = { ...scripted.provenance, provider: 'scripted', model_digest: null };
  show(
    waiting.map((event) => {
      if (event.type === 'run.started') return { ...event, provider: 'scripted' as const };
      return event.type === 'brief.ready' ? { ...event, brief: scripted } : event;
    }),
  );
  expect(screen.getByText(/^SCRIPTED\. No model was used\./)).toBeVisible();
  expect(screen.getByText('Scripted answers. No model was used.')).toBeVisible();
  expect(screen.queryByText('LIVE')).toBeNull();
});

it('says that a planted mistake was planted', async () => {
  const fault = planned('Edit `nowhere.py`', { passed: false, action: 'revise', findings: [finding({ injected: true })] });
  show([...begun, ...searched, ...analysed, ...fault, ...planned('Round half up', { attempt: 2 }), ...submitted()]);
  expect(screen.getByText('The check sent plan 1 back')).toBeVisible();
  expect(screen.getByText('This mistake was planted by the demo.')).toBeVisible();
  expect(await screen.findByText('Sent the plan back once')).toBeVisible();
});

describe('evidence', () => {
  it('lights up its file on the map while it is pointed at', async () => {
    show(waiting);
    const readout = screen.getByRole('region', { name: 'Map' });
    await userEvent.hover(screen.getAllByRole('button', { name: 'E01' })[0]!);
    expect(readout).toHaveTextContent('server/money.py most likely to change');
  });

  it('opens its code, and Escape closes it again', async () => {
    show(waiting);
    await userEvent.click(screen.getAllByRole('button', { name: 'E01' })[0]!);
    expect(screen.getByRole('tab', { name: 'Code' })).toHaveAttribute('aria-selected', 'true');
    expect(calls.map((call) => call.route)).toContain('GET /api/source');
    screen.getByRole('tab', { name: 'Code' }).focus();
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('tabpanel')).toBeNull();
  });

  it('shows its first line and can be closed in a browser whose scrollIntoView returns a promise', async () => {
    const scroll = vi.spyOn(Element.prototype, 'scrollIntoView').mockImplementation(() => Promise.resolve() as unknown as void);
    fakeApi({ 'GET /api/agent': graph, 'GET /api/source': { file: 'a.py', start_line: 1, end_line: 40, language: 'text', text: 'total = 1\n'.repeat(40) } });
    show(waiting);
    await userEvent.click(screen.getAllByRole('button', { name: 'E01' })[0]!);
    expect(await screen.findAllByText('total = 1')).not.toHaveLength(0);
    expect(scroll).toHaveBeenCalled();
    screen.getByRole('tab', { name: 'Code' }).focus();
    await userEvent.keyboard('{Escape}');
    expect(screen.getByRole('region', { name: 'Map' })).toBeVisible();
  });

  it('can be opened with a link', () => {
    show(waiting, '/?tab=events');
    expect(screen.getByRole('tabpanel')).toHaveTextContent('signoff.requested');
  });
});

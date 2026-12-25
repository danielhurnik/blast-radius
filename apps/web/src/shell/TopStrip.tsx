import type { SystemStatus } from '@blast-radius/api-client';
import { Rings, Sign, type Condition } from '@blast-radius/ui';
import { NavLink } from 'react-router';
import { loadEvals, useSystem } from '../api/queries';
import { RECORDED } from '../replay/recorded';
import { RecordingNote } from '../replay/RecordingNote';

const PAGES = [
  ['/', 'Analyse'],
  ['/evals', 'Evals'],
  ['/audit', 'Audit'],
] as const;

export function TopStrip() {
  return (
    <header className="flex flex-wrap items-center gap-x-8 gap-y-1 border-b border-ink bg-panel px-5 py-2.5 print:hidden">
      <NavLink to="/" className="flex items-center gap-2 font-semibold">
        <Rings />
        Blast Radius
      </NavLink>
      <nav aria-label="Pages" className="flex gap-5">
        {PAGES.map(([to, name]) => (
          <NavLink
            key={to}
            to={to}
            end
            onPointerEnter={to === '/evals' ? loadEvals : undefined}
            className={({ isActive }) => `border-b-2 py-0.5 ${isActive ? 'border-ink font-medium' : 'border-transparent text-ink-soft hover:text-ink'}`}
          >
            {name}
          </NavLink>
        ))}
      </nav>
      {RECORDED ? <RecordingNote /> : <SystemMarks />}
    </header>
  );
}

function SystemMarks() {
  const { data: system, error } = useSystem();
  return (
    <ul aria-label="System" className="ml-auto flex flex-wrap gap-x-5 text-ink-soft">
      {marksOf(system, error !== null).map(({ name, condition, detail }) => (
        <li key={name} title={detail} className="flex items-center gap-1.5">
          <Sign condition={condition} />
          {name}
          <span className="sr-only">: {detail}</span>
        </li>
      ))}
    </ul>
  );
}

interface MarkText {
  name: string;
  condition: Condition;
  detail: string;
}

const STATES: Record<SystemStatus['components'][number]['state'], Condition> = { ready: 'good', starting: 'busy', down: 'bad' };

function marksOf(system: SystemStatus | undefined, unreachable: boolean): MarkText[] {
  if (unreachable || !system) {
    return [{ name: unreachable ? 'No connection' : 'Connecting', condition: unreachable ? 'bad' : 'busy', detail: 'The page asks again every two seconds.' }];
  }
  const part = (name: string, component: SystemStatus['components'][number]['name']): MarkText[] =>
    system.components
      .filter((found) => found.name === component)
      .map(({ state, detail }) => ({ name, condition: STATES[state], detail: detail || state }));
  return [
    ...part('Graph', 'neo4j'),
    ...part('Model', 'chat_model'),
    ...part('Embeddings', 'embedding_model'),
    ...part('Demo index', 'demo_index'),
    {
      name: 'Offline',
      condition: system.offline_guard ? 'good' : 'bad',
      detail: system.offline_guard ? 'Every connection to another computer is refused.' : 'The guard against outside connections is off.',
    },
  ];
}

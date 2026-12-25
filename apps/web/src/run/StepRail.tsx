import type { AgentGraph } from '@blast-radius/api-client';
import { count, duration } from '@blast-radius/ui';
import { useEffect, useState } from 'react';
import { timesSentBack, type RunState, type Step, type StepName } from './state';

const ROW = 58;
const LINE = 34;

/**
 * The agent's steps, drawn from the graph that LangGraph has compiled. The two ways back, from the check and from the
 * reviewer, are arcs on the left; the one from the check lights up when it was used.
 */
export function StepRail({ graph, state }: { graph: AgentGraph; state: RunState }) {
  const position = new Map(graph.nodes.map((node, index) => [node.id as string, index]));
  const y = (name: string) => position.get(name)! * ROW + 12;
  const back = graph.edges.filter(({ source, target }) => (position.get(source) ?? -1) > (position.get(target) ?? Infinity));
  const revision = Math.max(1, state.steps.plan.revision);
  const sentBack = timesSentBack(state, revision);
  const bounces = state.decisions.filter((decision) => decision.decision === 'bounce').length;

  return (
    <div className="relative" style={{ minHeight: graph.nodes.length * ROW }}>
      <svg width={LINE + 8} height={graph.nodes.length * ROW} aria-hidden="true" className="absolute top-0 left-0 fill-none">
        <path d={`M ${LINE} 12 V ${(graph.nodes.length - 1) * ROW + 12}`} className="stroke-line" />
        {back.map(({ source, target }, index) => {
          const used = source === 'critic' ? sentBack > 0 : bounces > 0;
          const reach = 20 + index * 22;
          const end = y(target) + 4 - index * 8; // one arrow above the other
          return (
            <g key={source} className={used ? (source === 'critic' ? 'stroke-hazard' : 'stroke-ink') : 'stroke-line'} strokeWidth={used ? 2 : 1}>
              <path d={`M ${LINE - 7} ${y(source)} C ${LINE - reach} ${y(source)} ${LINE - reach} ${end} ${LINE - 9} ${end}`} />
              <path d={`M ${LINE - 13} ${end - 3} L ${LINE - 8} ${end} L ${LINE - 13} ${end + 3}`} />
            </g>
          );
        })}
        {graph.nodes.map(({ id }) => (
          <StepSign key={id} status={state.steps[id].status} y={y(id)} />
        ))}
      </svg>
      <ol>
        {graph.nodes.map(({ id, label }) => (
          <li key={id} style={{ height: ROW, paddingLeft: LINE + 16 }} aria-current={state.steps[id].status === 'working' ? 'step' : undefined}>
            <div className="flex items-baseline justify-between gap-2">
              <span className={`whitespace-nowrap ${state.steps[id].status === 'waiting' ? 'text-ink-soft' : 'font-medium'}`}>{label}</span>
              <StepTime step={state.steps[id]} />
            </div>
            <p className="line-clamp-2 text-[13px] leading-tight text-ink-soft" title={state.steps[id].summary}>
              {noteOf(id, state, sentBack, bounces)}
            </p>
          </li>
        ))}
      </ol>
    </div>
  );
}

function noteOf(name: StepName, state: RunState, sentBack: number, bounces: number) {
  const step = state.steps[name];
  if (name === 'critic' && sentBack > 0) {
    return <span className="text-hazard-ink">Sent the plan back {times(sentBack)}</span>;
  }
  if (name === 'signoff' && bounces > 0 && step.status !== 'done') {
    return <span className="text-ink">Sent back {times(bounces)} by the reviewer</span>;
  }
  if (name === 'signoff' && step.status === 'working') return 'Waiting for a person to decide';
  if (step.status === 'stopped') return 'Stopped here';
  return step.summary;
}

const times = (amount: number) => (amount === 1 ? 'once' : count(amount, 'time'));

function StepSign({ status, y }: { status: Step['status']; y: number }) {
  return (
    <g transform={`translate(${LINE} ${y})`} strokeWidth={1.5}>
      {status === 'waiting' && <circle r={4.5} className="fill-sheet stroke-ink-soft" />}
      {status === 'working' && (
        <>
          <circle r={7} strokeDasharray="8 3" className="turning fill-sheet stroke-ink" />
          <circle r={2.5} className="fill-ink" />
        </>
      )}
      {status === 'done' && <circle r={5} className="fill-ink stroke-ink" />}
      {status === 'stopped' && <path d="M -4 -4 L 4 4 M 4 -4 L -4 4" strokeWidth={2.5} className="stroke-hazard" />}
    </g>
  );
}

function StepTime({ step }: { step: Step }) {
  return (
    <span className={`font-mono text-[13px] whitespace-nowrap ${step.ms === null ? '' : 'text-ink-soft'}`}>
      {step.ms !== null && duration(step.ms)}
      {step.status === 'working' && step.startedAt && <Elapsed key={step.startedAt} since={step.startedAt} />}
    </span>
  );
}

/** Counts the seconds while a step is at work. */
function Elapsed({ since }: { since: string }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const seconds = Math.max(0, Math.round((now - Date.parse(since)) / 1000));
  return seconds < 100 ? `${seconds} s` : `${Math.floor(seconds / 60)} min`;
}

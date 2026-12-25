/** The mark of Blast Radius: two rings around ground zero. */
export function Rings({ size = 20 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="-10 -10 20 20" aria-hidden="true" className="fill-none stroke-current">
      <circle r={9} strokeWidth={1.2} />
      <circle r={5.6} strokeWidth={1.2} />
      <circle r={2.4} className="fill-hazard stroke-none" />
    </svg>
  );
}

export type Condition = 'good' | 'busy' | 'bad' | 'none';

/** A state as a shape, so that it can be told without colour: tick, open ring, cross, dash. */
export function Sign({ condition }: { condition: Condition }) {
  return (
    <svg width={14} height={14} viewBox="-7 -7 14 14" aria-hidden="true" strokeWidth={2} className="shrink-0 fill-none">
      {condition === 'good' && <path d="M -4.5 0.5 L -1.5 3.5 L 4.5 -3.5" className="stroke-clear" />}
      {condition === 'busy' && <circle r={4} strokeDasharray="6 3" className="turning stroke-ink-soft" />}
      {condition === 'bad' && <path d="M -3.5 -3.5 L 3.5 3.5 M 3.5 -3.5 L -3.5 3.5" className="stroke-hazard" />}
      {condition === 'none' && <path d="M -3 0 H 3" className="stroke-ink-soft" />}
    </svg>
  );
}

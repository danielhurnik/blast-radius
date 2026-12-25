import { useId } from 'react';
import { point, USED, type Ring, type Sector } from './layout';

const RIM = 26;
const CHARACTER = 6.7;

/** The empty chart: rings, bearings and what the directions mean. Decoration for the eye; the table says it in words. */
export function Grid({ rings, sectors }: { rings: Ring[]; sectors: Sector[] }) {
  const outer = rings.at(-1)!.radius;
  const inner = rings[0]!.radius;
  return (
    <g aria-hidden="true" className="fill-none">
      {Array.from({ length: 72 }, (_, index) => {
        const [from, to] = [point(index / 72, outer + 4), point(index / 72, outer + (index % 6 === 0 ? 12 : 8))];
        return <line key={index} x1={from.x} y1={from.y} x2={to.x} y2={to.y} className="stroke-line" />;
      })}
      {[USED.from, USED.to].map((angle) => {
        const [from, to] = [point(angle, inner), point(angle, outer + 12)];
        return <line key={angle} x1={from.x} y1={from.y} x2={to.x} y2={to.y} strokeDasharray="2 4" className="stroke-ink-soft" />;
      })}
      <circle r={inner} className="fill-panel" />
      {rings.map(({ hops, radius }) => (
        <g key={hops}>
          <circle r={radius} className={hops === 0 ? 'stroke-ink' : 'stroke-line'} />
          {hops > 0 && <Distance hops={hops} radius={radius} />}
        </g>
      ))}
      {sectors.map((sector) => (
        <Bearing key={`${sector.folder} ${sector.from}`} sector={sector} radius={outer + RIM - 6} />
      ))}
    </g>
  );
}

/** Written into the line of its ring, on the border between the two directions. */
function Distance({ hops, radius }: { hops: number; radius: number }) {
  const { x, y } = point(USED.from, radius);
  return (
    <g transform={`translate(${x} ${y})`}>
      <rect x={-23} y={-8} width={46} height={16} className="fill-sheet" />
      <text textAnchor="middle" dy={4} className="label-caps fill-ink-soft">
        {hops === 1 ? '1 step' : `${hops} steps`}
      </text>
    </g>
  );
}

/** The name of a folder along the rim, turned so that it can be read at the bottom as well. */
function Bearing({ sector: { folder, from, to }, radius }: { sector: Sector; radius: number }) {
  const id = useId();
  const middle = (from + to) / 2;
  const below = middle % 1 > 0 && middle % 1 < 0.5;
  const line = below ? radius + 8 : radius;
  const [start, end] = (below ? [to, from] : [from, to]).map((angle) => point(angle, line)) as [Pointed, Pointed];
  const text = shorten(folder, Math.floor(((to - from) * 2 * Math.PI * radius) / CHARACTER));
  const large = to - from > 0.5 ? 1 : 0;
  return (
    <>
      <path id={id} d={`M ${start.x} ${start.y} A ${line} ${line} 0 ${large} ${below ? 0 : 1} ${end.x} ${end.y}`} />
      <text className="fill-ink-soft font-mono text-[11px]">
        <textPath href={`#${id}`} startOffset="50%" textAnchor="middle">
          {text}
        </textPath>
      </text>
    </>
  );
}

type Pointed = ReturnType<typeof point>;

/** Keeps the end of a path, which says more than its beginning. */
function shorten(folder: string, room: number): string {
  if (folder.length <= room) return folder;
  const parts = folder.split('/');
  for (let from = 1; from < parts.length; from += 1) {
    const rest = `…/${parts.slice(from).join('/')}`;
    if (rest.length <= room) return rest;
  }
  return room > 4 ? `…${folder.slice(1 - room)}` : '';
}

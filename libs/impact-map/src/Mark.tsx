import type { MapFile, Role } from './map-file';
import { shapeOf } from './map-file';

const OUTLINE = {
  code: <circle r={6} />,
  test: <path d="M 0 -7 L 6.5 5 L -6.5 5 Z" />,
  other: <rect x={-5.5} y={-5.5} width={11} height={11} />,
};

const FILL: Record<Role, string> = {
  edit: 'fill-hazard stroke-hazard',
  check: 'fill-panel stroke-hazard',
  unaffected: 'fill-sheet stroke-ink-soft',
};

/**
 * The sign for one file. The form says what it is, the filling what the model said about it:
 * solid = most likely to change, dot inside = worth checking, empty = not affected, small = found, but not judged.
 */
export function Mark({ file }: { file: Pick<MapFile, 'role' | 'evidence' | 'relation' | 'is_test' | 'language'> }) {
  if (!file.role && file.evidence.length === 0) {
    return <g className="fill-ink-soft [transform:scale(0.55)]">{OUTLINE[shapeOf(file as MapFile)]}</g>;
  }
  return (
    <g strokeWidth={1.5} className={file.role ? FILL[file.role] : 'fill-panel stroke-ink'}>
      {OUTLINE[shapeOf(file as MapFile)]}
      {file.role === 'check' && <circle r={2} className="fill-hazard stroke-none" />}
    </g>
  );
}

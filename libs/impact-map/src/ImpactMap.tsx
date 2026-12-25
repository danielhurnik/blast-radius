import { useMemo, useRef, type KeyboardEvent } from 'react';
import { Grid } from './Grid';
import { placeLabels, LABEL_SIZE } from './labels';
import { layout, neighbour, type Place, type Point } from './layout';
import { chainOf, type MapFile } from './map-file';
import { Mark } from './Mark';
import { describe } from './words';
import { useSize } from './use-size';

const MARGIN = 38;

const ARROWS: Record<string, Point> = {
  ArrowRight: { x: 1, y: 0 },
  ArrowLeft: { x: -1, y: 0 },
  ArrowDown: { x: 0, y: 1 },
  ArrowUp: { x: 0, y: -1 },
};

export interface ImpactMapProps {
  files: readonly MapFile[];
  /** Path of the file that is pointed at, here or anywhere else on the page. */
  focus: string | null;
  onFocus: (file: string | null) => void;
  onOpen: (file: string) => void;
  /** Lets new files grow out of the centre. Off when an old run is shown, which did not just happen. */
  animate?: boolean;
}

/**
 * The blast radius as a range chart: what the ticket is about in the middle, everything that depends on it around it.
 *
 * For the keyboard the whole map is one stop: Tab enters it, the arrow keys go to the nearest file in that direction.
 */
export function ImpactMap({ files, focus, onFocus, onOpen, animate = false }: ImpactMapProps) {
  const [box, size] = useSize<HTMLDivElement>({ width: 660, height: 560 });
  const marks = useRef(new Map<string, SVGGElement>());

  const radius = Math.max(120, Math.min(size.width, size.height) / 2 - MARGIN);
  const chart = useMemo(() => layout(files, radius), [files, radius]);
  const labels = useMemo(() => new Map(placeLabels(chart.places, radius).map((label) => [label.file, label])), [chart, radius]);

  const focused = chart.places.find((place) => place.file.file === focus);
  const entrance = focused ?? chart.places[0];

  function move(event: KeyboardEvent, from: Place) {
    const direction = ARROWS[event.key];
    if (event.key === 'Enter' || event.key === ' ') onOpen(from.file.file);
    else if (direction) marks.current.get(neighbour(chart.places, from, direction)?.file.file ?? '')?.focus();
    else return;
    event.preventDefault();
  }

  return (
    <div ref={box} className="relative h-full min-h-80 w-full overflow-hidden">
      <svg
        width={size.width}
        height={size.height}
        viewBox={`${-size.width / 2} ${-size.height / 2} ${size.width} ${size.height}`}
        role="group"
        aria-label="Map of the affected files"
        className="absolute inset-0"
      >
        <Grid rings={chart.rings} sectors={chart.sectors} />
        <Links places={chart.places} focused={focused} />
        {chart.places.map((place) => {
          const { file, x, y } = place;
          const label = labels.get(file.file);
          return (
            <g
              key={file.file}
              ref={(element) => {
                if (element) marks.current.set(file.file, element);
                else marks.current.delete(file.file);
              }}
              role="button"
              tabIndex={place === entrance ? 0 : -1}
              aria-label={describe(file)}
              style={{ transform: `translate(${x}px, ${y}px)` }}
              className={`group cursor-pointer outline-none transition-transform duration-500 ${animate ? 'animate-from-centre' : ''}`}
              onClick={() => onOpen(file.file)}
              onKeyDown={(event) => move(event, place)}
              onFocus={() => onFocus(file.file)}
              onPointerEnter={() => onFocus(file.file)}
              onPointerLeave={() => onFocus(null)}
            >
              <circle r={14} className="fill-transparent" />
              {file.relation === 'entry' && <circle r={10} className="fill-none stroke-ink" />}
              <Mark file={file} />
              <circle
                r={14}
                strokeWidth={2}
                className={`fill-none stroke-ink group-focus-visible:opacity-100 ${focused === place ? 'opacity-100' : 'opacity-0'}`}
              />
              {label && (
                <text
                  x={label.x - x}
                  y={label.y - y - 1}
                  fontSize={LABEL_SIZE}
                  className={`stroke-sheet font-mono [paint-order:stroke] [stroke-width:3px] ${file.evidence.length > 0 ? 'fill-ink' : 'fill-ink-soft'} ${file.role === 'edit' ? 'font-semibold' : ''}`}
                >
                  {label.text}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

/** Which file led to which. Pale for the files the model judged, strong for the one that is pointed at. */
function Links({ places, focused }: { places: readonly Place[]; focused: Place | undefined }) {
  const at = new Map(places.map((place) => [place.file.file, place]));
  const line = (place: Place) =>
    chainOf(place.file)
      .map((file) => at.get(file))
      .filter((stop) => stop !== undefined)
      .map(({ x, y }, index) => `${index === 0 ? 'M' : 'L'} ${x} ${y}`)
      .join(' ');
  return (
    <g aria-hidden="true" className="fill-none">
      {places
        .filter((place) => place.file.evidence.length > 0 && place.file.path.length > 0)
        .map((place) => (
          <path key={place.file.file} d={line(place)} className="stroke-line" />
        ))}
      {focused && <path d={line(focused)} strokeWidth={2} className="stroke-ink" />}
    </g>
  );
}

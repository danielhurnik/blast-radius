import { folderOf, type MapFile } from './map-file';

/*
 * Where each file stands. Both directions of the chart mean something:
 *
 * - Distance: the number of steps from the nearest entry point, so a file on the second ring is two steps away.
 * - Angle: files that use the entry points spread over the upper three quarters, files that are used by them stand in
 *   the lower quarter. Within that, files of one folder stand together, in alphabetical order.
 *
 * The same files always give the same picture. When another ring arrives, files may move aside, but never swap places.
 */

export interface Point {
  x: number;
  y: number;
}

export interface Place extends Point {
  file: MapFile;
}

export interface Ring {
  hops: number;
  radius: number;
}

/** The part of the rim that belongs to one folder. Angles as in `point`. */
export interface Sector {
  folder: string;
  from: number;
  to: number;
}

export interface Chart {
  rings: Ring[];
  sectors: Sector[];
  places: Place[];
}

/** Angles are shares of a full turn, clockwise from the right: 0.25 points down, 0.75 points up. */
export const USED = { from: 0.125, to: 0.375 };
export const USERS = { from: 0.375, to: 1.125 };

const UP = 0.75;
const ENTRY_RADIUS = 0.3;
const GAP = 0.012;

export function point(angle: number, radius: number): Point {
  return { x: radius * Math.cos(2 * Math.PI * angle), y: radius * Math.sin(2 * Math.PI * angle) };
}

export function layout(files: readonly MapFile[], radius: number): Chart {
  const furthest = Math.max(2, ...files.map((file) => file.hops));
  const rings = Array.from({ length: furthest + 1 }, (_, hops) => ({
    hops,
    radius: radius * (ENTRY_RADIUS + ((1 - ENTRY_RADIUS) * hops) / furthest),
  }));
  const entries = files.filter((file) => file.relation === 'entry').sort(byPath);
  const users = files.filter((file) => file.relation === 'dependent');
  const used = files.filter((file) => file.relation === 'dependency');
  const sectors = [...sectorsOf(users, USERS), ...sectorsOf(used, USED)];

  return {
    rings,
    sectors: sectors.map(({ folder, from, to }) => ({ folder, from, to })),
    places: [
      ...entries.map((file, index) => ({
        file,
        // One entry point alone is the centre of everything.
        ...point(UP + index / entries.length, entries.length === 1 ? 0 : rings[0]!.radius),
      })),
      ...sectors.flatMap((sector) => placesIn(sector, rings)),
    ].sort((a, b) => a.file.rank - b.file.rank),
  };
}

interface FilledSector extends Sector {
  files: MapFile[];
}

/** Divides an angle between folders. A folder gets as much room as its fullest ring needs. */
function sectorsOf(files: readonly MapFile[], { from, to }: { from: number; to: number }): FilledSector[] {
  const folders = [...Map.groupBy([...files].sort(byPath), (file) => folderOf(file.file))];
  const needs = folders.map(([, inside]) => Math.max(...ringsOf(inside).map(([, ring]) => ring.length)));
  const share = (to - from - GAP * folders.length) / needs.reduce((sum, need) => sum + need, 0);

  let start = from + GAP / 2;
  return folders.map(([folder, inside], index) => {
    const end = start + needs[index]! * share;
    const sector = { folder, files: inside, from: start, to: end };
    start = end + GAP;
    return sector;
  });
}

function placesIn({ files, from, to }: FilledSector, rings: Ring[]): Place[] {
  return ringsOf(files).flatMap(([hops, ring]) =>
    ring.map((file, index) => ({
      file,
      ...point(from + ((index + 0.5) / ring.length) * (to - from), rings[hops]!.radius),
    })),
  );
}

function ringsOf(files: readonly MapFile[]): [hops: number, files: MapFile[]][] {
  return [...Map.groupBy(files, (file) => file.hops)];
}

function byPath(a: MapFile, b: MapFile): number {
  return a.file < b.file ? -1 : a.file > b.file ? 1 : 0;
}

/** The nearest file in the direction of an arrow key: ahead counts more than aside. */
export function neighbour(places: readonly Place[], from: Place, direction: Point): Place | null {
  let best: Place | null = null;
  let least = Infinity;
  for (const place of places) {
    const [dx, dy] = [place.x - from.x, place.y - from.y];
    const ahead = dx * direction.x + dy * direction.y;
    const aside = Math.abs(dx * direction.y - dy * direction.x);
    if (ahead <= 1 || ahead + 2 * aside >= least) continue;
    least = ahead + 2 * aside;
    best = place;
  }
  return best;
}

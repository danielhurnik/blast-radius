import type { Place, Point } from './layout';
import { shortNames } from './map-file';

/** Every character of the monospaced face is this wide, so the size of a label is known without measuring it. */
export const LABEL_SIZE = 11;
const CHARACTER = LABEL_SIZE * 0.6;
const HEIGHT = LABEL_SIZE + 3;
const MARK = 9;

export interface Label extends Point {
  file: string;
  text: string;
  width: number;
}

interface Box extends Point {
  width: number;
  height: number;
}

/** On a smaller map than this, more than a few labels would hide what they name. */
const ROOMY = 200;

/**
 * Puts names next to their marks so that they cover neither each other nor another mark. The most important files choose
 * first. A file that may have to change always gets a label, if need be in the least crowded place: across the rim
 * rather than across other marks. Any other file gets one only where there is room.
 */
export function placeLabels(places: readonly Place[], radius: number): Label[] {
  const names = shortNames(places.map((place) => place.file.file));
  const taken: Box[] = places.map(({ x, y }) => ({ x: x - MARK, y: y - MARK, width: 2 * MARK, height: 2 * MARK }));
  const labels: Label[] = [];

  for (const place of [...places].sort(byImportance)) {
    const text = names.get(place.file.file)!;
    const width = text.length * CHARACTER;
    const own = taken[places.indexOf(place)]!;
    const spots = around(place, width).map((box) => ({
      box,
      covered: taken.reduce((sum, other) => (other === own ? sum : sum + overlap(box, other)), crossesRim(box, radius) ? (width * HEIGHT) / 8 : 0),
    }));
    const needed = place.file.role === 'edit' || place.file.role === 'check';
    const free = needed || radius >= ROOMY ? spots.find((spot) => spot.covered === 0) : undefined;
    const chosen = free ?? (needed ? spots.toSorted((a, b) => a.covered - b.covered)[0] : undefined);
    if (!chosen) continue;
    taken.push(chosen.box);
    labels.push({ file: place.file.file, text, width, x: chosen.box.x, y: chosen.box.y + LABEL_SIZE });
  }
  return labels;
}

const WEIGHT = { edit: 0, check: 1, unaffected: 2 };

function byImportance(a: Place, b: Place): number {
  const weight = ({ file }: Place) => (file.role ? WEIGHT[file.role] : file.evidence.length > 0 ? 3 : 4);
  return weight(a) - weight(b) || a.file.rank - b.file.rank;
}

/** Places to try, best first: beside the mark on the outer side, on the inner side, then above and below. */
function around({ x, y }: Point, width: number): Box[] {
  const right = x + MARK + 3;
  const left = x - MARK - 3 - width;
  const [near, far] = x >= 0 ? [right, left] : [left, right];
  const middle = y - HEIGHT / 2;
  return [
    { x: near, y: middle },
    { x: far, y: middle },
    ...[10, -10].flatMap((shift) => [near, far].map((side) => ({ x: side, y: middle + shift }))),
    ...[MARK + 2, -MARK - 2 - HEIGHT].map((shift) => ({ x: x - width / 2, y: y + shift })),
    ...[20, -20].flatMap((shift) => [near, far].map((side) => ({ x: side, y: middle + shift }))),
  ].map((corner) => ({ ...corner, width, height: HEIGHT }));
}

export function overlap(a: Box, b: Box): number {
  const width = Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x);
  const height = Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y);
  return Math.max(0, width) * Math.max(0, height);
}

/** The names of the folders are written along the rim, so labels stay inside it. */
function crossesRim(box: Box, radius: number): boolean {
  const x = Math.max(-box.x, box.x + box.width);
  const y = Math.max(-box.y, box.y + box.height);
  return Math.hypot(x, y) > radius + 4;
}

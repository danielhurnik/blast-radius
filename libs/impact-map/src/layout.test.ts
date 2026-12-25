import type { RankedFile } from '@blast-radius/api-client';
import { describe, expect, it } from 'vitest';
import { overlap, placeLabels, type Label } from './labels';
import { layout, neighbour, USED, USERS, type Place } from './layout';
import { chainOf, shortNames } from './map-file';
import { ledgerFiles } from './sample';

const RADIUS = 240;
const files = ledgerFiles();
const chart = layout(files, RADIUS);

const angle = ({ x, y }: Place) => (Math.atan2(y, x) / (2 * Math.PI) + 1) % 1;
const distance = ({ x, y }: Place) => Math.hypot(x, y);
const at = (path: string) => chart.places.find((place) => place.file.file === path)!;

describe('layout', () => {
  it('gives every file a place of its own', () => {
    expect(chart.places).toHaveLength(files.length);
    for (const a of chart.places) {
      for (const b of chart.places) {
        if (a !== b) expect(Math.hypot(a.x - b.x, a.y - b.y)).toBeGreaterThan(18);
      }
    }
  });

  it('puts a file as far out as it is steps away', () => {
    for (const place of chart.places) expect(distance(place)).toBeCloseTo(chart.rings[place.file.hops]!.radius);
  });

  it('separates what uses the entry points from what they use', () => {
    for (const place of chart.places.filter((place) => place.file.relation !== 'entry')) {
      const below = angle(place) > USED.from && angle(place) < USED.to;
      expect(below).toBe(place.file.relation === 'dependency');
    }
  });

  it('keeps the files of a folder inside its sector, and sectors apart', () => {
    const ordered = chart.sectors.toSorted((a, b) => a.from - b.from);
    for (const [index, sector] of ordered.entries()) {
      expect(sector.to).toBeGreaterThan(sector.from);
      expect(sector.from).toBeGreaterThan(ordered[index - 1]?.to ?? 0);
    }
    expect(ordered.at(-1)!.to).toBeLessThan(USERS.to);
  });

  it('does not depend on the order in which files arrive', () => {
    expect(layout(files.toReversed(), RADIUS)).toEqual(chart);
  });

  it('never lets files swap places when a ring arrives', () => {
    const before = layout(files.filter((file) => file.hops < 2), RADIUS);
    const order = (places: Place[]) =>
      places
        .filter((place) => place.file.hops === 1)
        .sort((a, b) => ((angle(a) - USERS.from + 1) % 1) - ((angle(b) - USERS.from + 1) % 1))
        .map((place) => place.file.file);
    expect(order(chart.places)).toEqual(order(before.places));
  });

  it('puts a single entry point into the centre, and copes with none', () => {
    const [only] = files.filter((file) => file.relation === 'entry');
    expect(distance(layout([only!], RADIUS).places[0]!)).toBe(0);
    expect(layout([], RADIUS)).toMatchObject({ places: [], sectors: [] });
  });
});

describe('labels', () => {
  const labels = placeLabels(chart.places, RADIUS);
  const box = ({ x, y, width }: Label) => ({ x, y: y - 11, width, height: 14 });

  it('do not cover each other', () => {
    for (const a of labels) {
      for (const b of labels) if (a !== b) expect(overlap(box(a), box(b)), `${a.text} and ${b.text}`).toBe(0);
    }
  });

  it.each([RADIUS, 120])('name every file that may have to change, even on a map with a radius of %d', (radius) => {
    const named = new Set(placeLabels(layout(files, radius).places, radius).map((label) => label.file));
    for (const file of files) if (file.role === 'edit' || file.role === 'check') expect(named).toContain(file.file);
  });

  it('leave the rim to the names of the folders', () => {
    for (const label of labels) {
      for (const x of [label.x, label.x + label.width]) expect(Math.hypot(x, label.y), label.text).toBeLessThan(RADIUS + 12);
    }
  });
});

describe('names', () => {
  it('are as short as they can be without being ambiguous', () => {
    const names = shortNames(['server/payouts/service.py', 'server/fees/service.py', 'server/money.py', 'money.py']);
    expect([...names.values()]).toEqual(['payouts/service.py', 'fees/service.py', 'server/money.py', 'money.py']);
  });

  it('count a file once per visit on the way to another', () => {
    const step = (file: string): RankedFile['path'][number] => ({ file, symbol: 'f', kind: 'function', line: 1, via: 'CALLS' });
    const file = { ...files[0]!, path: [step('a.py'), step('a.py'), step('b.py')] };
    expect(chainOf(file)).toEqual(['a.py', 'b.py']);
  });
});

describe('arrow keys', () => {
  const RIGHT = { x: 1, y: 0 };
  const LEFT = { x: -1, y: 0 };

  it('reach every file from every other one', () => {
    const reached = new Set<Place>([chart.places[0]!]);
    for (const place of reached) {
      for (const direction of [RIGHT, LEFT, { x: 0, y: 1 }, { x: 0, y: -1 }]) {
        const next = neighbour(chart.places, place, direction);
        if (next) reached.add(next);
      }
    }
    expect(reached.size).toBe(files.length);
  });

  it('stop at the edge', () => {
    const rightmost = chart.places.reduce((a, b) => (b.x > a.x ? b : a));
    expect(neighbour(chart.places, rightmost, RIGHT)).toBeNull();
    expect(neighbour(chart.places, at('server/larkspur/money.py'), LEFT)).not.toBeNull();
  });
});

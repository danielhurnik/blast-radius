import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { contrast } from './contrast';

const css = readFileSync(join(import.meta.dirname, 'theme.css'), 'utf8');
const colours = Object.fromEntries([...css.matchAll(/--color-([a-z-]+): (#[0-9a-f]{6});/g)].map(([, name, hex]) => [name, hex]));

const text: [text: string, behind: string][] = [
  ['ink', 'sheet'],
  ['ink', 'panel'],
  ['ink', 'hazard-wash'],
  ['ink', 'clear-wash'],
  ['ink-soft', 'sheet'],
  ['ink-soft', 'panel'],
  ['hazard-ink', 'sheet'],
  ['hazard-ink', 'panel'],
  ['hazard-ink', 'hazard-wash'],
  ['clear', 'sheet'],
  ['clear', 'panel'],
  ['clear', 'clear-wash'],
  ['panel', 'ink'],
  ['panel', 'hazard-ink'],
  ['panel', 'clear'],
];

describe('the palette', () => {
  it.each(text)('%s on %s is readable', (foreground, background) => {
    expect(contrast(colours[foreground]!, colours[background]!)).toBeGreaterThanOrEqual(4.5);
  });

  it.each(['sheet', 'panel'])('hazard marks stand out on %s', (background) => {
    expect(contrast(colours.hazard!, colours[background]!)).toBeGreaterThanOrEqual(3);
  });
});

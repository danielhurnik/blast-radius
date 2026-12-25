import { describe, expect, it } from 'vitest';
import { readPartialJson } from './partial-json';

const answer = {
  E01: { why: 'Rounds the amount down, "always" \\ see\nline 14 \u010d', role: 'edit' },
  E02: { why: '', role: 'check' },
  steps: [{ n: 1, targets: ['E01', 'E02'], done: false, share: -1.5e3, next: null }, {}],
  last: true,
};

describe('readPartialJson', () => {
  it('reads a complete answer like JSON.parse', () => {
    for (const text of [JSON.stringify(answer), JSON.stringify(answer, null, 2)]) {
      expect(readPartialJson(text)).toEqual(answer);
    }
  });

  it('never fails and never invents anything, wherever the text stops', () => {
    const text = JSON.stringify(answer);
    for (let length = 0; length < text.length; length += 1) {
      const found = readPartialJson(text.slice(0, length));
      if (found !== undefined) expectPartOf(found, answer);
    }
  });

  it.each([
    ['', undefined],
    ['{"a', {}],
    ['{"a": ', {}],
    ['{"a": tr', {}],
    ['{"a": 1', {}],
    ['{"a": 12, "b": "x', { a: 12, b: 'x' }],
    ['{"a": "x\\', { a: 'x' }],
    ['{"a": "x\\u01', { a: 'x' }],
    ['["a", "b', ['a', 'b']],
  ])('%s', (text, expected) => {
    expect(readPartialJson(text)).toEqual(expected);
  });

  it('stops at text that is not JSON', () => {
    expect(readPartialJson('Sure! Here is')).toBeUndefined();
    expect(readPartialJson('{"a": 1, oops')).toEqual({ a: 1 });
  });
});

function expectPartOf(found: unknown, whole: unknown): void {
  if (typeof found === 'string') {
    expect(whole).toSatisfy((text: string) => text.startsWith(found));
  } else if (typeof found === 'object' && found !== null) {
    for (const [key, value] of Object.entries(found)) expectPartOf(value, (whole as Record<string, unknown>)[key]);
  } else {
    expect(found).toBe(whole);
  }
}

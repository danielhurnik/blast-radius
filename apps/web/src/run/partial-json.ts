/**
 * Reads JSON that is still being written: `{"E01": {"why": "Rounds the am` gives `{ E01: { why: 'Rounds the am' } }`.
 *
 * The model streams its answer as JSON. Showing the part that is already there beats a spinner. Whatever cannot be
 * interpreted yet (half a key, half an escape, half a `true`) is left out until it is complete.
 */
export function readPartialJson(text: string): unknown {
  const reader = new Reader(text);
  return reader.value();
}

/** Marks "nothing usable here yet", because `null` and `undefined` could be real results. */
const NOTHING = Symbol('nothing yet');

const ESCAPES: Record<string, string> = { b: '\b', f: '\f', n: '\n', r: '\r', t: '\t' };

class Reader {
  private at = 0;

  constructor(private readonly text: string) {}

  value(): unknown {
    const found = this.any();
    return found === NOTHING ? undefined : found;
  }

  private any(): unknown {
    this.space();
    const next = this.text[this.at];
    if (next === '{') return this.object();
    if (next === '[') return this.array();
    if (next === '"') return this.string().text;
    return this.word();
  }

  private object(): Record<string, unknown> {
    const result: Record<string, unknown> = {};
    this.at += 1;
    while (this.more('}')) {
      const key = this.string();
      this.space();
      if (!key.complete || this.text[this.at] !== ':') break;
      this.at += 1;
      const value = this.any();
      if (value !== NOTHING) result[key.text] = value;
    }
    return result;
  }

  private array(): unknown[] {
    const result: unknown[] = [];
    this.at += 1;
    while (this.more(']')) {
      const value = this.any();
      if (value !== NOTHING) result.push(value);
    }
    return result;
  }

  /** Moves to the next member. False at the closing bracket, at the end, and at anything that is not JSON. */
  private more(close: string): boolean {
    this.space();
    if (this.text[this.at] === ',') {
      this.at += 1;
      this.space();
    }
    const next = this.text[this.at];
    if (next === close) this.at += 1;
    return next !== undefined && next !== close && (close === ']' ? /[[{"\w-]/ : /"/).test(next);
  }

  private string(): { text: string; complete: boolean } {
    let text = '';
    this.at += 1;
    while (this.at < this.text.length) {
      const next = this.text[this.at]!;
      if (next === '"') {
        this.at += 1;
        return { text, complete: true };
      }
      if (next !== '\\') {
        text += next;
        this.at += 1;
        continue;
      }
      const length = this.text[this.at + 1] === 'u' ? 6 : 2;
      const escape = this.text.slice(this.at + 1, this.at + length);
      this.at += length;
      if (escape.length < length - 1) break;
      text += length === 6 ? String.fromCharCode(parseInt(escape.slice(1), 16)) : (ESCAPES[escape] ?? escape);
    }
    this.at = this.text.length;
    return { text, complete: false };
  }

  /** Numbers, `true`, `false` and `null`. They count only once something follows them: `1` could become `12`. */
  private word(): unknown {
    const word = /^[\w+.-]*/.exec(this.text.slice(this.at))![0];
    this.at += word.length;
    if (word === '' || this.at === this.text.length) {
      this.at = this.text.length;
      return NOTHING;
    }
    try {
      return JSON.parse(word) as unknown;
    } catch {
      this.at = this.text.length;
      return NOTHING;
    }
  }

  private space(): void {
    while (/\s/.test(this.text[this.at] ?? '')) this.at += 1;
  }
}

import type { SourceSlice } from '@blast-radius/api-client';
import { useEffect, useRef, useState } from 'react';
import { highlight } from './highlight';

interface CodeLinesProps {
  source: SourceSlice;
  /** The lines this is about. They are marked and scrolled into view. */
  from: number;
  to: number;
}

type Tokens = Awaited<ReturnType<typeof highlight>>;

const BOLD = 2;

/** Readable at once as plain text; the highlighting follows when its code has been loaded. */
export function CodeLines({ source, from, to }: CodeLinesProps) {
  const [painted, setPainted] = useState<{ source: SourceSlice; tokens: Tokens }>();
  const first = useRef<HTMLTableRowElement>(null);

  useEffect(() => {
    let current = true;
    highlight(source.text, source.language)
      .then((tokens) => current && setPainted({ source, tokens }))
      .catch(() => undefined); // the plain text is already on the screen
    return () => {
      current = false;
    };
  }, [source]);

  useEffect(() => {
    // `void`, because newer browsers return a promise here, and React would take it for a function that cleans up.
    void first.current?.scrollIntoView({ block: 'center' });
  }, [source, from]);

  const tokens = painted?.source === source ? painted.tokens : null;
  return (
    <table className="w-full border-collapse font-mono text-[13px] leading-5">
      <tbody>
        {source.text.split('\n').map((line, index) => {
          const number = source.start_line + index;
          const marked = number >= from && number <= to;
          return (
            <tr key={number} ref={number === from ? first : undefined} className={marked ? 'bg-sheet' : ''}>
              <td className={`w-14 border-r-2 pr-3 text-right text-ink-soft select-none ${marked ? 'border-ink' : 'border-line'}`}>{number}</td>
              <td className="pl-3 whitespace-pre">
                {tokens?.[index]
                  ? tokens[index].map((token) => (
                      <span key={token.offset} style={{ color: token.color, fontWeight: (token.fontStyle ?? 0) & BOLD ? 600 : undefined }}>
                        {token.content}
                      </span>
                    ))
                  : line}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

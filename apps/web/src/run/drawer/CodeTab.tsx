import type { Neighbour, PathStep, RankedFile } from '@blast-radius/api-client';
import { nameOf } from '@blast-radius/impact-map';
import { Notice, Path } from '@blast-radius/ui';
import { messageOf, useNeighbours, useSource } from '../../api/queries';
import { useDesk, type DrawerPlace } from '../desk';
import { CodeLines } from './CodeLines';

const CONTEXT = 12;

interface CodeTabProps {
  snapshot: string;
  files: readonly RankedFile[];
}

/** One place in the indexed commit, how the search got there, and what is next to it in the code graph. */
export function CodeTab({ snapshot, files }: CodeTabProps) {
  const { drawer, evidence } = useDesk();
  const place = drawer && locate(drawer, evidence, files);
  if (!place) {
    return (
      <div className="p-5">
        <Notice title="Nothing is open">Choose a file on the map, or a piece of evidence such as E01 in the brief.</Notice>
      </div>
    );
  }
  return <Code key={`${place.file} ${place.from}`} snapshot={snapshot} place={place} />;
}

interface Place {
  file: string;
  symbol: string | null;
  from: number;
  to: number;
  path: PathStep[];
}

function locate(drawer: DrawerPlace, evidence: ReturnType<typeof useDesk>['evidence'], files: readonly RankedFile[]): Place | null {
  const item = evidence.get(drawer.evidence ?? '');
  if (item) return { file: item.file, symbol: item.symbol, from: item.start_line, to: item.end_line, path: item.path };
  if (!drawer.file) return null;
  const path = files.find((file) => file.file === drawer.file)?.path ?? [];
  const end = path.at(-1);
  const line = drawer.line ?? end?.line ?? 1;
  return { file: drawer.file, symbol: drawer.line ? null : (end?.symbol ?? null), from: line, to: line, path: drawer.line ? [] : path };
}

function Code({ snapshot, place }: { snapshot: string; place: Place }) {
  const { file, symbol, from, to, path } = place;
  const source = useSource({ snapshot, file, start: Math.max(1, from - CONTEXT), end: to + CONTEXT });
  return (
    <div className="grid h-full min-h-0 mid:grid-cols-[20rem_1fr]">
      <div className="overflow-auto border-line px-5 py-3 mid:border-r">
        <p className="leading-snug">
          <Path path={file} />
        </p>
        {symbol && <p className="font-mono text-[13px] text-ink-soft">{symbol}</p>}
        {path.length > 1 && <Way path={path} />}
        <Neighbours snapshot={snapshot} file={file} symbol={symbol} />
      </div>
      <div className="min-h-0 overflow-auto bg-panel py-2">
        {source.data && <CodeLines source={source.data} from={from} to={to} />}
        {source.error && (
          <div className="p-4">
            <Notice tone="problem" title={messageOf(source.error)} />
          </div>
        )}
      </div>
    </div>
  );
}

const VIA: Record<string, string> = { CALLS: 'called by', REFERENCES: 'named in', IMPORTS: 'imported by', HAS_MEMBER: 'part of' };

/** The chain of the graph from the entry point to this place, each stop a link. */
function Way({ path }: { path: PathStep[] }) {
  const { open } = useDesk();
  return (
    <section className="mt-3 text-[13px]">
      <h3 className="label-caps text-ink-soft">Found over</h3>
      <ol>
        {path.map((step, index) => (
          <li key={index} className="mt-1">
            {step.via && <span className="text-ink-soft">{VIA[step.via] ?? step.via} </span>}
            <button
              type="button"
              className="cursor-pointer text-left font-mono underline decoration-line underline-offset-3 hover:decoration-ink"
              onClick={() => open({ tab: 'code', file: step.file, line: step.line })}
            >
              {step.symbol ?? nameOf(step.file)}
            </button>
            {step.symbol && <span className="text-ink-soft"> {nameOf(step.file)}</span>}
          </li>
        ))}
      </ol>
    </section>
  );
}

function Neighbours({ snapshot, file, symbol }: { snapshot: string; file: string; symbol: string | null }) {
  const { data = [] } = useNeighbours(snapshot, file, symbol);
  const users = data.filter(({ direction }) => direction === 'dependent');
  const used = data.filter(({ direction }) => direction === 'dependency');
  return (
    <>
      <NeighbourList title="Used by" items={users} />
      <NeighbourList title="Uses" items={used} />
    </>
  );
}

function NeighbourList({ title, items }: { title: string; items: Neighbour[] }) {
  const { open } = useDesk();
  if (items.length === 0) return null;
  return (
    <section className="mt-3 text-[13px]">
      <h3 className="label-caps text-ink-soft">{title}</h3>
      <ul>
        {items.map(({ file, symbol, line }, index) => (
          <li key={index} className="mt-1">
            <button
              type="button"
              title={`${file}:${line}`}
              className="cursor-pointer text-left font-mono underline decoration-line underline-offset-3 hover:decoration-ink"
              onClick={() => open({ tab: 'code', file, line })}
            >
              {symbol ?? nameOf(file)}
            </button>
            {symbol && <span className="text-ink-soft"> {nameOf(file)}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

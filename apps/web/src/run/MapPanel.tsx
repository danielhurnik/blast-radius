import type { RetrieveRequest } from '@blast-radius/api-client';
import { connection, ImpactMap, ImpactTable, ROLES, way, type MapFile } from '@blast-radius/impact-map';
import { Path } from '@blast-radius/ui';
import { useState } from 'react';
import { messageOf, useSearch } from '../api/queries';
import { filesOf } from './draft';

type Channel = RetrieveRequest['channels'] extends (infer C)[] | undefined ? C : never;

const CHANNELS: [name: Channel, label: string][] = [
  ['lexical', 'Words'],
  ['vector', 'Meaning'],
  ['graph', 'Graph'],
];

interface MapPanelProps {
  files: MapFile[];
  focus: string | null;
  onFocus: (file: string | null) => void;
  onOpen: (file: string) => void;
  animate: boolean;
  /** What to search for again when a channel is switched off. `null` while that is not possible. */
  request: Pick<RetrieveRequest, 'snapshot' | 'ticket'> | null;
}

/** The map or the same files as a table, and three switches that show what each kind of search contributes. */
export function MapPanel({ files, focus, onFocus, onOpen, animate, request }: MapPanelProps) {
  const [asTable, setAsTable] = useState(false);
  const [channels, setChannels] = useState<Channel[]>(CHANNELS.map(([name]) => name));
  const preview = request && channels.length < CHANNELS.length ? { ...request, channels } : null;
  const search = useSearch(preview);

  const shown = preview && search.data ? filesOf(search.data, files) : files;
  const focused = shown.find((file) => file.file === focus);

  function toggle(channel: Channel) {
    const next = CHANNELS.map(([name]) => name).filter((name) => (name === channel) !== channels.includes(name));
    // The graph walk starts from what the text search has found, so it cannot run alone.
    if (next.some((name) => name !== 'graph')) setChannels(next);
  }

  return (
    <section aria-label="Map" className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1 px-4 pt-3">
        <div role="group" aria-label="View" className="flex">
          <Switch on={!asTable} onClick={() => setAsTable(false)}>
            Map
          </Switch>
          <Switch on={asTable} onClick={() => setAsTable(true)}>
            Table
          </Switch>
        </div>
        {request && (
          <fieldset className="ml-auto flex items-center gap-3">
            <legend className="float-left mr-3 text-ink-soft">Search by</legend>
            {CHANNELS.map(([name, label]) => (
              <label key={name} className="flex cursor-pointer items-center gap-1.5">
                <input type="checkbox" className="accent-ink" checked={channels.includes(name)} onChange={() => toggle(name)} />
                {label}
              </label>
            ))}
          </fieldset>
        )}
      </div>
      {preview && (
        <p role="status" className="px-4 pt-1 text-[13px] text-ink-soft">
          {search.error ? messageOf(search.error) : 'Preview without the switched-off search. The brief was made with all three.'}
        </p>
      )}
      <div className={`min-h-96 flex-1 wide:min-h-0 ${asTable ? 'overflow-auto px-4 py-2' : ''}`}>
        {asTable ? (
          <ImpactTable files={shown} focus={focus} onFocus={onFocus} onOpen={onOpen} />
        ) : (
          <ImpactMap files={shown} focus={focus} onFocus={onFocus} onOpen={onOpen} animate={animate} />
        )}
      </div>
      <Readout file={focused} empty={shown.length === 0} />
    </section>
  );
}

function Switch({ on, ...rest }: { on: boolean; onClick: () => void; children: string }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      className={`cursor-pointer border border-ink px-2.5 py-0.5 not-first:-ml-px ${on ? 'bg-ink text-panel' : 'hover:bg-grid'}`}
      {...rest}
    />
  );
}

/** Two lines about the file that is pointed at. A fixed place is easier to read than a box that follows the pointer. */
function Readout({ file, empty }: { file: MapFile | undefined; empty: boolean }) {
  return (
    <div className="h-14 shrink-0 overflow-hidden border-t border-line px-4 py-2 leading-snug">
      {file ? (
        <>
          <p className="truncate">
            <Path path={file.file} />
            {file.role && <span className={file.role === 'unaffected' ? 'text-ink-soft' : 'text-hazard-ink'}> {ROLES[file.role]}</span>}
          </p>
          <p className="truncate text-[13px] text-ink-soft">
            {connection(file)}
            {file.path.length > 0 && <span className="font-mono">: {way(file)}</span>}
          </p>
        </>
      ) : (
        <p className="text-[13px] text-ink-soft">
          {empty
            ? 'The map fills up when the search is done.'
            : 'Middle: files that match the ticket. Above: files that use them and may break. Below: files they use.'}
        </p>
      )}
    </div>
  );
}

import type { SnapshotSummary } from '@blast-radius/api-client';
import { Button, count, Notice } from '@blast-radius/ui';
import { useId, useState, type FormEvent } from 'react';
import { messageOf, useChooseFolder, useIndexRepository } from '../api/queries';

interface RepositoryFormProps {
  snapshots: SnapshotSummary[];
  current: SnapshotSummary | undefined;
  onChoose: (id: string) => void;
}

export function RepositoryForm({ snapshots, current, onChoose }: RepositoryFormProps) {
  const index = useIndexRepository();
  const folder = useChooseFolder();
  const [path, setPath] = useState('');
  const [ref, setRef] = useState('HEAD');
  const ids = { repository: useId(), path: useId(), ref: useId() };

  function submit(event: FormEvent) {
    event.preventDefault();
    index.mutate({ path: path.trim(), ref: ref.trim() || 'HEAD' });
  }

  return (
    <section aria-label="Repository" className="flex flex-col gap-2">
      <h2 className="text-lg font-semibold">Repository</h2>
      {current && (
        <>
          <label htmlFor={ids.repository} className="sr-only">
            Indexed commit
          </label>
          <select
            id={ids.repository}
            value={current.id}
            onChange={(event) => onChoose(event.target.value)}
            className="border border-line bg-panel p-1.5 font-mono text-[13px]"
          >
            {snapshots.map(({ id }) => (
              <option key={id}>{id}</option>
            ))}
          </select>
          <p className="text-[13px] text-ink-soft">
            {count(current.files, 'file')}, {count(current.symbols, 'symbol')}.{' '}
            {Math.round((100 * current.sites_resolved) / Math.max(1, current.sites_total))}% of all calls and references could be tied to
            their target.
          </p>
        </>
      )}
      <details>
        <summary className="cursor-pointer">Index another repository</summary>
        <form onSubmit={submit} className="mt-2 flex flex-col gap-2">
          <label htmlFor={ids.path}>Folder of a git repository on this computer</label>
          <div className="flex gap-2">
            <input
              id={ids.path}
              required
              value={path}
              placeholder="C:\code\my-project"
              onChange={(event) => setPath(event.target.value)}
              className="min-w-0 flex-1 border border-ink bg-panel px-2 py-1 font-mono text-[13px] placeholder:text-ink-soft"
            />
            <Button disabled={folder.isPending} onClick={() => folder.mutate(undefined, { onSuccess: ({ path }) => path && setPath(path) })}>
              Browse…
            </Button>
          </div>
          {folder.isPending && (
            <p role="status" className="text-[13px] text-ink-soft">
              Choose the folder in the window that has just opened.
            </p>
          )}
          {folder.error && <Notice tone="problem" title={messageOf(folder.error)} />}
          <label htmlFor={ids.ref}>Branch, tag or commit</label>
          <input
            id={ids.ref}
            value={ref}
            onChange={(event) => setRef(event.target.value)}
            className="border border-ink bg-panel px-2 py-1 font-mono text-[13px]"
          />
          <p className="text-[13px] text-ink-soft">Only committed files are read. Nothing in the folder is changed.</p>
          {index.error && <Notice tone="problem" title={messageOf(index.error)} />}
          <Button type="submit" disabled={index.isPending || !path.trim()} className="self-start">
            Index
          </Button>
        </form>
      </details>
    </section>
  );
}

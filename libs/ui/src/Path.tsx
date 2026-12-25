import { Fragment } from 'react';

/** A file path that may wrap after its slashes. The name stands out from the folders. */
export function Path({ path }: { path: string }) {
  const folders = path.split('/');
  const name = folders.pop();
  return (
    <span className="font-mono">
      {folders.map((folder, index) => (
        <Fragment key={index}>
          <span className="text-ink-soft">{folder}/</span>
          <wbr />
        </Fragment>
      ))}
      {name}
    </span>
  );
}

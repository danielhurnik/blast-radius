import type { ImpactMapProps } from './ImpactMap';
import { Mark } from './Mark';
import { connection, ROLES } from './words';

/** The same files as a table, for reading in order, for a screen reader and for copying. */
export function ImpactTable({ files, focus, onFocus, onOpen }: Omit<ImpactMapProps, 'animate'>) {
  return (
    <table className="w-full border-collapse text-left">
      <caption className="sr-only">Files found for this ticket, best match first</caption>
      <thead className="label-caps sticky top-0 bg-sheet text-ink-soft">
        <tr>
          <th scope="col" className="py-1 pr-3 text-right font-medium">
            Rank
          </th>
          <th scope="col" className="py-1 pr-3 font-medium">
            File
          </th>
          <th scope="col" className="py-1 pr-3 font-medium">
            Judged
          </th>
          <th scope="col" className="py-1 font-medium">
            Connection
          </th>
        </tr>
      </thead>
      <tbody>
        {files.map((file) => (
          <tr
            key={file.file}
            className={`border-t border-line align-baseline ${focus === file.file ? 'bg-panel' : ''}`}
            onPointerEnter={() => onFocus(file.file)}
            onPointerLeave={() => onFocus(null)}
          >
            <td className="py-1.5 pr-3 text-right font-mono text-ink-soft">{file.rank}</td>
            <td className="py-1.5 pr-3">
              <button
                type="button"
                className="cursor-pointer text-left font-mono text-[13px] break-all hover:underline"
                onClick={() => onOpen(file.file)}
                onFocus={() => onFocus(file.file)}
              >
                {file.file}
              </button>
            </td>
            <td className="py-1.5 pr-3 whitespace-nowrap">
              <svg width={16} height={16} viewBox="-8 -8 16 16" aria-hidden="true" className="mr-1.5 inline align-[-3px]">
                <Mark file={file} />
              </svg>
              {file.role ? ROLES[file.role] : file.evidence.length > 0 ? 'not yet' : 'not shown to the model'}
            </td>
            <td className="py-1.5 text-ink-soft">{connection(file)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

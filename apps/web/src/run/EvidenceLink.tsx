import { useDesk } from './desk';

/** `E03`: points at its file on the map, and opens the code when it is pressed. */
export function EvidenceLink({ id }: { id: string }) {
  const { evidence, point, open } = useDesk();
  const item = evidence.get(id);
  if (!item) return <span className="font-mono text-[13px] text-ink-soft">{id}</span>;
  return (
    <button
      type="button"
      title={`${item.file}, lines ${item.start_line} to ${item.end_line}`}
      className="cursor-pointer border-b border-ink font-mono text-[13px] hover:bg-ink hover:text-panel"
      onClick={() => open({ tab: 'code', evidence: id })}
      onPointerEnter={() => point(item.file)}
      onPointerLeave={() => point(null)}
      onFocus={() => point(item.file)}
      onBlur={() => point(null)}
    >
      {id}
    </button>
  );
}

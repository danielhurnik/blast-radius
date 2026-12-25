import type { Evidence } from '@blast-radius/api-client';
import { createContext, useCallback, useContext, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router';

/** What the columns of the run screen share: the file that is pointed at, and what lies open in the drawer. */
export interface Desk {
  evidence: ReadonlyMap<string, Evidence>;
  /** Path of a file. Pointing at `E03` in the brief lights it up on the map, and the other way round. */
  focus: string | null;
  point: (file: string | null) => void;
  drawer: DrawerPlace | null;
  open: (place: DrawerPlace) => void;
  close: () => void;
}

export const TABS = ['code', 'queries', 'trace', 'events', 'audit'] as const;
export type Tab = (typeof TABS)[number];

/** Kept in the address, so a link to a piece of evidence can be sent to somebody and the back button works. */
export interface DrawerPlace {
  tab: Tab;
  /** Either a piece of evidence, */
  evidence?: string;
  /** or any file, at a line. */
  file?: string;
  line?: number;
}

const DeskContext = createContext<Desk | null>(null);
export const DeskProvider = DeskContext.Provider;

export function useDesk(): Desk {
  const desk = useContext(DeskContext);
  if (!desk) throw new Error('useDesk works only inside the run screen.');
  return desk;
}

export function useNewDesk(evidence: readonly Evidence[]): Desk {
  const [focus, point] = useState<string | null>(null);
  const [address, setAddress] = useSearchParams();
  const byId = useMemo(() => new Map(evidence.map((item) => [item.id, item])), [evidence]);

  const drawer = useMemo(() => {
    const tab = TABS.find((name) => name === address.get('tab'));
    if (!tab) return null;
    return {
      tab,
      evidence: address.get('evidence') ?? undefined,
      file: address.get('file') ?? undefined,
      line: Number(address.get('line')) || undefined,
    };
  }, [address]);

  const open = useCallback(
    ({ tab, evidence, file, line }: DrawerPlace) =>
      setAddress({ tab, ...(evidence && { evidence }), ...(file && { file }), ...(line && { line: String(line) }) }),
    [setAddress],
  );
  const close = useCallback(() => setAddress({}), [setAddress]);

  return useMemo(() => ({ evidence: byId, focus, point, drawer, open, close }), [byId, focus, drawer, open, close]);
}

import { useRef, type KeyboardEvent, type ReactNode } from 'react';
import { TABS, useDesk, type Tab } from '../desk';

const TITLES: Record<Tab, string> = { code: 'Code', queries: 'Queries', trace: 'Trace', events: 'Events', audit: 'Audit' };

/** The evidence behind the brief. Closed it is a row of tabs, open it takes the lower part of the screen. */
export function Drawer({ children }: { children: Partial<Record<Tab, () => ReactNode>> }) {
  const { drawer, open, close } = useDesk();
  const shown = TABS.filter((tab) => tab in children);
  const tabs = useRef<HTMLDivElement>(null);

  function move(event: KeyboardEvent) {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (event.key === 'Escape' && drawer) close();
    if (!step) return;
    const buttons = [...tabs.current!.querySelectorAll('button')];
    const at = buttons.indexOf(document.activeElement as HTMLButtonElement);
    buttons[(at + step + buttons.length) % buttons.length]?.focus();
  }

  return (
    <section aria-label="Details" className={`flex flex-col border-t border-ink print:hidden ${drawer ? 'h-[42dvh] min-h-72' : ''}`}>
      <div className="flex items-center bg-sheet px-3">
        <div ref={tabs} role="tablist" aria-label="Details" className="flex" onKeyDown={move}>
          {shown.map((tab) => (
            <button
              key={tab}
              id={`tab-${tab}`}
              type="button"
              role="tab"
              aria-selected={drawer?.tab === tab}
              aria-controls="details"
              tabIndex={(drawer?.tab ?? 'code') === tab ? 0 : -1}
              onClick={() => (drawer?.tab === tab ? close() : open({ tab }))}
              className={`-mt-px cursor-pointer border-t-2 px-3 py-2 ${drawer?.tab === tab ? 'border-hazard bg-panel font-medium' : 'border-transparent text-ink-soft hover:text-ink'}`}
            >
              {TITLES[tab]}
            </button>
          ))}
        </div>
        {drawer && (
          <button type="button" onClick={close} className="ml-auto cursor-pointer px-3 py-2 text-ink-soft hover:text-ink">
            Close
          </button>
        )}
      </div>
      {drawer && (
        <div id="details" role="tabpanel" aria-labelledby={`tab-${drawer.tab}`} className="min-h-0 flex-1 overflow-auto border-t border-line">
          {children[drawer.tab]?.()}
        </div>
      )}
    </section>
  );
}

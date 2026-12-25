import type { DemoState } from '@blast-radius/api-client';
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router';
import { useDemoState, useSystem, useTakeOver } from '../api/queries';

interface Autopilot {
  /** The newest message of the demo runner. `null` until it has said something. */
  news: DemoState | null;
  takeOver: () => void;
}

/** Keys that someone may press without wanting to do anything to the page. */
const HARMLESS = /^(Shift|Control|Alt|AltGraph|Meta|Fn|CapsLock|NumLock|ScrollLock|PrintScreen|F\d+|(Audio|Media|Brightness|Launch).*)$/;

/**
 * Follows the demo runner: shows what it says, goes where it goes, and stops it as soon as a key is pressed.
 * `null` unless this instance was started as a demo.
 */
export function useAutopilot(): Autopilot | null {
  const { data: system } = useSystem();
  const { data } = useDemoState(system?.demo === true);
  const { mutate } = useTakeOver();
  const navigate = useNavigate();
  const [news, setNews] = useState<DemoState | null>(null);

  // The API forgets the runner's last message when it is restarted, which is part of the demo. The page does not.
  if (data && data !== news && (data.beat !== '' || data.taken_over)) setNews(data);

  const active = news?.active === true;
  const target = news?.show === 'evals' ? '/evals' : news?.run_id ? `/runs/${news.run_id}` : null;
  useEffect(() => {
    if (active && target) void navigate(target);
  }, [active, target, navigate]);

  useEffect(() => {
    if (!active) return;
    const onKey = (event: KeyboardEvent) => {
      if (!event.ctrlKey && !event.metaKey && !event.altKey && !HARMLESS.test(event.key)) mutate(undefined);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [active, mutate]);

  return system?.demo ? { news, takeOver: () => mutate(undefined) } : null;
}

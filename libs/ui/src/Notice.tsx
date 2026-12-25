import type { ReactNode } from 'react';

interface NoticeProps {
  title: string;
  children?: ReactNode;
  /** `problem` is announced by a screen reader as soon as it appears. */
  tone?: 'plain' | 'problem';
}

/** What a panel says when it has nothing to show: why, and what to do about it. */
export function Notice({ title, children, tone = 'plain' }: NoticeProps) {
  const problem = tone === 'problem';
  return (
    <div role={problem ? 'alert' : undefined} className={`max-w-prose border-l-2 py-1 pl-4 ${problem ? 'border-hazard' : 'border-line'}`}>
      <p className={`font-semibold ${problem ? 'text-hazard-ink' : ''}`}>{title}</p>
      {children && <div className="mt-1 text-ink-soft">{children}</div>}
    </div>
  );
}

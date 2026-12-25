import type { ComponentProps } from 'react';

const LOOKS = {
  primary: 'border-ink bg-ink text-panel hover:bg-ink-soft',
  approve: 'border-clear bg-clear text-panel hover:bg-ink hover:border-ink',
  quiet: 'border-ink bg-transparent text-ink hover:bg-grid',
  danger: 'border-hazard-ink bg-transparent text-hazard-ink hover:bg-hazard-wash',
};

interface ButtonProps extends ComponentProps<'button'> {
  look?: keyof typeof LOOKS;
}

export function Button({ look = 'quiet', className = '', type = 'button', ...rest }: ButtonProps) {
  return (
    <button
      type={type}
      className={`cursor-pointer border px-3 py-1.5 font-medium whitespace-nowrap disabled:cursor-not-allowed disabled:border-line disabled:bg-grid disabled:text-ink-soft ${LOOKS[look]} ${className}`}
      {...rest}
    />
  );
}

import { useId } from 'react';

interface ChoiceProps<T extends string> {
  label: string;
  value: T;
  options: [value: string, title: string][];
  onChange: (value: T) => void;
}

export function Choice<T extends string>({ label, value, options, onChange }: ChoiceProps<T>) {
  const id = useId();
  return (
    <span className="flex min-w-0 items-center gap-2 text-[13px]">
      <label htmlFor={id} className="shrink-0 text-ink-soft">
        {label}
      </label>
      <select id={id} value={value} onChange={(event) => onChange(event.target.value as T)} className="min-w-0 border border-line bg-panel px-1.5 py-1">
        {options.map(([key, title]) => (
          <option key={key} value={key}>
            {title}
          </option>
        ))}
      </select>
    </span>
  );
}

import type { ReactNode } from "react";
import { cls } from "../utils";

type Props = {
  label: string;
  name: string;
  value: string;
  onChange: (value: string) => void;
  type?: string;
  error?: string;
  hint?: string;
  children?: ReactNode;
};

export function Field({ label, name, value, onChange, type, error, hint, children }: Props) {
  return (
    <div className={cls("field", error && "field-invalid")}>
      <label htmlFor={name}>{label}</label>
      {children ?? (
        <input
          id={name}
          name={name}
          type={type ?? "text"}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
      {hint && !error && <span className="field-hint">{hint}</span>}
      {error && <span className="field-error">{error}</span>}
    </div>
  );
}

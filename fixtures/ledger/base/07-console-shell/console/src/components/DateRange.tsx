import { useI18n } from "../i18n";

type Props = { from: string; to: string; onChange: (from: string, to: string) => void };

export function DateRange({ from, to, onChange }: Props) {
  const { t } = useI18n();
  return (
    <div className="date-range">
      <label>
        {t("common.from")}
        <input
          type="date"
          value={from}
          max={to || undefined}
          onChange={(event) => onChange(event.target.value, to)}
        />
      </label>
      <label>
        {t("common.to")}
        <input
          type="date"
          value={to}
          min={from || undefined}
          onChange={(event) => onChange(from, event.target.value)}
        />
      </label>
    </div>
  );
}

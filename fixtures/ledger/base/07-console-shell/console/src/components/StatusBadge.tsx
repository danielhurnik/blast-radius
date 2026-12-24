import { useI18n } from "../i18n";
import { cls } from "../utils";

export function StatusBadge({ group, status }: { group: string; status: string }) {
  const { t } = useI18n();
  return (
    <span className={cls("badge", `badge-${status}`)}>{t(`status.${group}.${status}`)}</span>
  );
}

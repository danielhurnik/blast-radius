import type { ApiError } from "../api/client";
import { useI18n } from "../i18n";

export function ErrorNotice({ error }: { error: ApiError | null }) {
  const { t } = useI18n();
  if (!error) return null;

  const key = `error.${error.code}`;
  const text = t(key);
  return (
    <div className="notice notice-error" role="alert">
      {text === key ? t("error.unknown") : text}
      {error.code === "invalid" && error.message && <small> {error.message}</small>}
    </div>
  );
}

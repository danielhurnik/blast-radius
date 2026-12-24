import { useEffect } from "react";
import type { ReactNode } from "react";
import { useI18n } from "../i18n";

type Props = {
  title: string;
  children: ReactNode;
  confirmLabel?: string;
  busy?: boolean;
  onConfirm?: () => void;
  onClose: () => void;
};

export function Dialog({ title, children, confirmLabel, busy, onConfirm, onClose }: Props) {
  const { t } = useI18n();

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="dialog-backdrop">
      <div className="dialog" role="dialog" aria-modal="true" aria-label={title}>
        <h2>{title}</h2>
        {children}
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={onClose}>
            {onConfirm ? t("common.cancel") : t("common.close")}
          </button>
          {onConfirm && (
            <button type="button" className="btn btn-primary" disabled={busy} onClick={onConfirm}>
              {confirmLabel ?? t("common.confirm")}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

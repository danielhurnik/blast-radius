import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { listNotifications, markRead, updateMe } from "../api/admin";
import type { Locale, Role } from "../api/types";
import { useAction, useApi } from "../hooks/useApi";
import { useSession } from "../hooks/useSession";
import { useI18n } from "../i18n";

const LINKS: { to: string; label: string; role: Role }[] = [
  { to: "/accounts", label: "nav.accounts", role: "viewer" },
  { to: "/journal", label: "nav.journal", role: "viewer" },
  { to: "/transfers", label: "nav.transfers", role: "viewer" },
  { to: "/payouts", label: "nav.payouts", role: "viewer" },
  { to: "/batches", label: "nav.batches", role: "viewer" },
  { to: "/statements", label: "nav.statements", role: "viewer" },
  { to: "/reconciliation", label: "nav.reconciliation", role: "viewer" },
  { to: "/fees", label: "nav.fees", role: "viewer" },
  { to: "/activity", label: "nav.activity", role: "approver" },
  { to: "/webhooks", label: "nav.webhooks", role: "admin" },
  { to: "/users", label: "nav.users", role: "admin" },
];

export function Layout() {
  const { t, locale, setLocale } = useI18n();
  const { user, can, signOut } = useSession();
  const [open, setOpen] = useState(false);
  const inbox = useApi(listNotifications, []);
  const read = useAction(markRead);
  const profile = useAction(updateMe);
  const unread = inbox.data?.items ?? [];

  const switchTo = (next: Locale) => {
    setLocale(next);
    void profile.run({ locale: next });
  };

  const dismiss = async (id: string) => {
    if (await read.run(id)) inbox.reload();
  };

  return (
    <div className="shell">
      <nav className="nav">
        <strong className="nav-brand">Larkspur Ledger</strong>
        {LINKS.filter((link) => can(link.role)).map((link) => (
          <NavLink key={link.to} to={link.to} className="nav-link">
            {t(link.label)}
          </NavLink>
        ))}
      </nav>
      <div>
        <header className="topbar">
          <button className="btn" aria-expanded={open} onClick={() => setOpen(!open)}>
            {t("common.notifications", { count: unread.length })}
          </button>
          <select
            aria-label={t("common.language")}
            value={locale}
            onChange={(event) => switchTo(event.target.value as Locale)}
          >
            <option value="en">English</option>
            <option value="cs">Čeština</option>
          </select>
          <span>{user?.name}</span>
          <button className="btn" onClick={() => void signOut()}>
            {t("common.sign_out")}
          </button>
        </header>
        {open && (
          <ul className="inbox">
            {unread.length === 0 && <li>{t("common.no_notifications")}</li>}
            {unread.map((item) => (
              <li key={item.id}>
                <strong>{item.subject}</strong>
                <p>{item.body}</p>
                <button className="btn" disabled={read.busy} onClick={() => void dismiss(item.id)}>
                  {t("common.mark_read")}
                </button>
              </li>
            ))}
          </ul>
        )}
        <main className="page">
          <Outlet />
        </main>
      </div>
    </div>
  );
}

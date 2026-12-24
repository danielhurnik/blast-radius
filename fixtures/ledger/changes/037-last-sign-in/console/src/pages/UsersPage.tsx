import { useState } from "react";
import { createUser, listUsers, updateUser } from "../api/admin";
import type { NewUser } from "../api/admin";
import { ROLES } from "../api/types";
import type { Locale, Role, User } from "../api/types";
import { DataTable, Dialog, ErrorNotice, Field } from "../components";
import type { Column } from "../components";
import { formatDateTime } from "../format/dates";
import { useAction, useApi } from "../hooks/useApi";
import { useSession } from "../hooks/useSession";
import { useI18n } from "../i18n";

const BLANK: NewUser = { email: "", name: "", role: "viewer", password: "", locale: "en" };

export function UsersPage() {
  const { t, locale } = useI18n();
  const { user: self } = useSession();
  const [draft, setDraft] = useState<NewUser | null>(null);
  const users = useApi(listUsers, []);
  const create = useAction(createUser);
  const update = useAction(updateUser);

  const save = async () => {
    if (draft && (await create.run(draft))) {
      setDraft(null);
      users.reload();
    }
  };

  const change = async (user: User, values: { role?: Role; active?: boolean }) => {
    if (await update.run(user.id, values)) users.reload();
  };

  const roleOptions = ROLES.map((role) => (
    <option key={role} value={role}>
      {t(`role.${role}`)}
    </option>
  ));

  const columns: Column<User>[] = [
    { key: "name", title: t("common.name"), render: (u) => u.name },
    { key: "email", title: t("common.email"), render: (u) => u.email },
    {
      key: "role",
      title: t("users.role"),
      render: (u) => (
        <select aria-label={t("users.role")} value={u.role}
          disabled={update.busy || u.id === self?.id}
          onChange={(e) => void change(u, { role: e.target.value as Role })}>
          {roleOptions}
        </select>
      ),
    },
    { key: "active", title: t("common.active"),
      render: (u) => (u.active ? t("common.yes") : t("common.no")) },
    { key: "last_sign_in", title: t("users.last_sign_in"),
      render: (u) =>
        u.last_sign_in_at ? formatDateTime(u.last_sign_in_at, locale) : t("users.never") },
    {
      key: "actions",
      title: "",
      render: (u) =>
        u.id !== self?.id && (
          <button className="btn" disabled={update.busy}
            onClick={() => void change(u, { active: !u.active })}>
            {u.active ? t("users.deactivate") : t("users.activate")}
          </button>
        ),
    },
  ];

  return (
    <>
      <div className="page-head">
        <h1>{t("users.title")}</h1>
        <button className="btn btn-primary" onClick={() => setDraft(BLANK)}>
          {t("users.new")}
        </button>
      </div>
      <ErrorNotice error={users.error ?? update.error} />
      <DataTable columns={columns} rows={users.data?.items ?? []} rowKey={(u) => u.id} />
      {draft && (
        <Dialog title={t("users.new")} confirmLabel={t("common.save")} busy={create.busy}
          onConfirm={() => void save()} onClose={() => setDraft(null)}>
          <ErrorNotice error={create.error} />
          <Field label={t("common.name")} name="name" value={draft.name}
            onChange={(name) => setDraft({ ...draft, name })} />
          <Field label={t("common.email")} name="email" type="email" value={draft.email}
            onChange={(email) => setDraft({ ...draft, email })} />
          <Field label={t("common.password")} name="password" type="password" value={draft.password}
            onChange={(password) => setDraft({ ...draft, password })}
            hint={t("users.password_hint")} />
          <div className="toolbar">
            <select aria-label={t("users.role")} value={draft.role}
              onChange={(e) => setDraft({ ...draft, role: e.target.value as Role })}>
              {roleOptions}
            </select>
            <select aria-label={t("common.language")} value={draft.locale}
              onChange={(e) => setDraft({ ...draft, locale: e.target.value as Locale })}>
              <option value="en">English</option>
              <option value="cs">Čeština</option>
            </select>
          </div>
        </Dialog>
      )}
    </>
  );
}

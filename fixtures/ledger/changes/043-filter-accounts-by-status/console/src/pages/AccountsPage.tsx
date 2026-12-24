import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { listAccounts, openAccount } from "../api/accounts";
import type { Account } from "../api/types";
import { Amount, DataTable, Dialog, ErrorNotice, Field, StatusBadge } from "../components";
import type { Column } from "../components";
import { CURRENCIES } from "../format/money";
import { useAction, useApi } from "../hooks/useApi";
import { useSession } from "../hooks/useSession";
import { useI18n } from "../i18n";
import { debounce } from "../utils";

const LIMIT = 50;
const KINDS = ["seller", "buyer", "cash", "fees", "clearing", "fx"];
const STATUSES = ["open", "frozen", "closed"];
const OPENABLE = ["seller", "buyer", "cash"];
const BLANK = { name: "", kind: "seller", currency: "EUR", owner_email: "", merchant_ref: "" };

export function AccountsPage() {
  const { t } = useI18n();
  const { can } = useSession();
  const navigate = useNavigate();
  const [filter, setFilter] = useState({ kind: "", status: "", q: "", offset: 0 });
  const [draft, setDraft] = useState<typeof BLANK | null>(null);
  const accounts = useApi(() => listAccounts({ ...filter, limit: LIMIT }), [filter]);
  const open = useAction(openAccount);
  const search = useMemo(
    () => debounce((q: string) => setFilter((old) => ({ ...old, q, offset: 0 })), 300),
    [],
  );

  const columns: Column<Account>[] = [
    { key: "name", title: t("common.name"), render: (a) => a.name },
    { key: "kind", title: t("common.kind"), render: (a) => t(`kind.${a.kind}`) },
    { key: "ref", title: t("accounts.merchant_ref"), render: (a) => a.merchant_ref },
    {
      key: "status",
      title: t("common.status"),
      render: (a) => <StatusBadge group="account" status={a.status} />,
    },
    {
      key: "ledger",
      title: t("accounts.ledger"),
      align: "right",
      render: (a) => <Amount amount={a.balances.ledger} currency={a.currency} signed />,
    },
    {
      key: "available",
      title: t("accounts.available"),
      align: "right",
      render: (a) => <Amount amount={a.balances.available} currency={a.currency} />,
    },
  ];

  const save = async () => {
    if (!draft) return;
    const { owner_email, merchant_ref, ...rest } = draft;
    const done = await open.run({
      ...rest,
      owner_email: owner_email || undefined,
      merchant_ref: merchant_ref || undefined,
    });
    if (done) {
      setDraft(null);
      accounts.reload();
    }
  };

  const bind = (name: keyof typeof BLANK) => ({
    name,
    value: draft?.[name] ?? "",
    onChange: (value: string) => setDraft((old) => old && { ...old, [name]: value }),
  });
  const picker = (name: "kind" | "currency", options: string[], label: (o: string) => string) => (
    <select id={name} value={draft?.[name]} onChange={(e) => bind(name).onChange(e.target.value)}>
      {options.map((option) => (
        <option key={option} value={option}>
          {label(option)}
        </option>
      ))}
    </select>
  );

  return (
    <>
      <div className="page-head">
        <h1>{t("accounts.title")}</h1>
        {can("clerk") && (
          <button className="btn btn-primary" onClick={() => setDraft(BLANK)}>
            {t("accounts.open")}
          </button>
        )}
      </div>
      <div className="toolbar">
        <select
          aria-label={t("common.kind")}
          value={filter.kind}
          onChange={(e) => setFilter({ ...filter, kind: e.target.value, offset: 0 })}
        >
          <option value="">{t("common.all")}</option>
          {KINDS.map((kind) => (
            <option key={kind} value={kind}>
              {t(`kind.${kind}`)}
            </option>
          ))}
        </select>
        <select
          aria-label={t("common.status")}
          value={filter.status}
          onChange={(e) => setFilter({ ...filter, status: e.target.value, offset: 0 })}
        >
          <option value="">{t("common.all")}</option>
          {STATUSES.map((status) => (
            <option key={status} value={status}>
              {t(`status.account.${status}`)}
            </option>
          ))}
        </select>
        <input
          type="search"
          placeholder={t("accounts.search")}
          onChange={(e) => search(e.target.value)}
        />
      </div>
      <ErrorNotice error={accounts.error} />
      {accounts.data && (
        <DataTable
          columns={columns}
          rows={accounts.data.items}
          rowKey={(a) => a.id}
          onRowClick={(a) => navigate(`/accounts/${a.id}`)}
          page={{ ...accounts.data, onChange: (offset) => setFilter({ ...filter, offset }) }}
        />
      )}
      {draft && (
        <Dialog
          title={t("accounts.open")}
          busy={open.busy}
          onConfirm={() => void save()}
          onClose={() => setDraft(null)}
        >
          <ErrorNotice error={open.error} />
          <Field label={t("common.name")} {...bind("name")} />
          <Field label={t("common.kind")} {...bind("kind")}>
            {picker("kind", OPENABLE, (kind) => t(`kind.${kind}`))}
          </Field>
          <Field label={t("common.currency")} {...bind("currency")}>
            {picker("currency", CURRENCIES, (code) => code)}
          </Field>
          <Field label={t("accounts.owner_email")} type="email" {...bind("owner_email")} />
          <Field label={t("accounts.merchant_ref")} {...bind("merchant_ref")} />
        </Dialog>
      )}
    </>
  );
}

import { useState } from "react";
import { useParams } from "react-router-dom";
import { accountLines, getAccount, listHolds, setAccountStatus } from "../api/accounts";
import { extendHold, placeHold, releaseHold } from "../api/accounts";
import type { Account, AccountLine, Hold } from "../api/types";
import { Amount, DataTable, DateRange, Dialog, ErrorNotice, Field } from "../components";
import { StatusBadge } from "../components";
import type { Column } from "../components";
import { currentPeriod, formatDate } from "../format/dates";
import { parseAmount } from "../format/money";
import { useAction, useApi } from "../hooks/useApi";
import { useSession } from "../hooks/useSession";
import { useI18n } from "../i18n";

const NEW_HOLD = { amount: "", reason: "", days: "" };

export function AccountDetailPage() {
  const { id = "" } = useParams();
  const { t, locale } = useI18n();
  const { can } = useSession();
  const [range, setRange] = useState({ from: `${currentPeriod()}-01`, to: "" });
  const [form, setForm] = useState<typeof NEW_HOLD | null>(null);
  const [badAmount, setBadAmount] = useState(false);
  const [extending, setExtending] = useState<{ hold: Hold; days: string } | null>(null);

  const account = useApi(() => getAccount(id), [id]);
  const lines = useApi(() => accountLines(id, range), [id, range]);
  const holds = useApi(() => listHolds({ account_id: id }), [id]);
  const status = useAction(setAccountStatus);
  const place = useAction(placeHold);
  const extend = useAction(extendHold);
  const release = useAction(releaseHold);

  if (!account.data) return <ErrorNotice error={account.error} />;
  const { name, kind, currency, balances, status: state, owner_email } = account.data;

  const change = async (next: Account["status"]) => {
    if (await status.run(id, next)) account.reload();
  };

  const saveHold = async () => {
    if (!form) return;
    const amount = parseAmount(form.amount, currency);
    setBadAmount(!amount);
    if (!amount) return;
    const days = form.days ? Number(form.days) : undefined;
    if (await place.run({ account_id: id, amount, reason: form.reason, days })) {
      setForm(null);
      account.reload();
      holds.reload();
    }
  };

  const saveExtension = async () => {
    if (extending && (await extend.run(extending.hold.id, Number(extending.days)))) {
      setExtending(null);
      holds.reload();
    }
  };

  const letGo = async (hold: Hold) => {
    if (!(await release.run(hold.id))) return;
    account.reload();
    holds.reload();
  };

  const right = { key: "amount", title: t("common.amount"), align: "right" as const };
  const lineColumns: Column<AccountLine>[] = [
    { key: "date", title: t("common.date"), render: (l) => formatDate(l.date, locale) },
    { key: "kind", title: t("common.kind"), render: (l) => t(`entry_kind.${l.kind}`) },
    { key: "memo", title: t("common.memo"), render: (l) => l.memo },
    { ...right, render: (l) => <Amount amount={l.amount} currency={currency} signed /> },
  ];

  const holdColumns: Column<Hold>[] = [
    { key: "reason", title: t("holds.reason"), render: (h) => h.reason },
    { key: "until", title: t("holds.expires_on"), render: (h) => formatDate(h.expires_on, locale) },
    { key: "status", title: t("common.status"),
      render: (h) => <StatusBadge group="hold" status={h.status} /> },
    { ...right, render: (h) => <Amount amount={h.amount} currency={currency} /> },
    {
      key: "actions",
      title: "",
      render: (h) =>
        h.status === "active" &&
        can("clerk") && (
          <div className="actions">
            <button className="btn" onClick={() => setExtending({ hold: h, days: "" })}>
              {t("holds.extend")}
            </button>
            <button className="btn" disabled={release.busy} onClick={() => void letGo(h)}>
              {t("holds.release")}
            </button>
          </div>
        ),
    },
  ];

  return (
    <>
      <div className="page-head">
        <h1>
          {name} <StatusBadge group="account" status={state} />
        </h1>
        {can("approver") && state !== "closed" && (
          <div className="actions">
            <button className="btn" disabled={status.busy}
              onClick={() => void change(state === "open" ? "frozen" : "open")}>
              {state === "open" ? t("accounts.freeze") : t("accounts.unfreeze")}
            </button>
            <button className="btn btn-danger" onClick={() => void change("closed")}>
              {t("accounts.close")}
            </button>
          </div>
        )}
      </div>
      <p>
        {t(`kind.${kind}`)} {owner_email}
      </p>
      <ErrorNotice error={status.error ?? release.error} />
      <dl className="figures">
        <dt>{t("accounts.ledger")}</dt>
        <dd><Amount amount={balances.ledger} currency={currency} signed /></dd>
        <dt>{t("accounts.held")}</dt>
        <dd><Amount amount={balances.held} currency={currency} /></dd>
        <dt>{t("accounts.available")}</dt>
        <dd><Amount amount={balances.available} currency={currency} /></dd>
      </dl>

      <h2>{t("accounts.lines")}</h2>
      <DateRange {...range} onChange={(from, to) => setRange({ from, to })} />
      <ErrorNotice error={lines.error} />
      <DataTable columns={lineColumns} rows={lines.data?.items ?? []}
        rowKey={(l) => `${l.entry_id}:${l.amount}`} />

      <div className="page-head">
        <h2>{t("holds.title")}</h2>
        {can("clerk") && state === "open" && (
          <button className="btn" onClick={() => setForm(NEW_HOLD)}>
            {t("holds.place")}
          </button>
        )}
      </div>
      <ErrorNotice error={holds.error} />
      <DataTable columns={holdColumns} rows={holds.data?.items ?? []} rowKey={(h) => h.id}
        empty={t("holds.none")} />
      {form && (
        <Dialog title={t("holds.place")} busy={place.busy} onConfirm={() => void saveHold()}
          onClose={() => setForm(null)}>
          <ErrorNotice error={place.error} />
          <Field label={t("common.amount")} name="amount" value={form.amount}
            onChange={(amount) => setForm({ ...form, amount })}
            error={badAmount ? t("form.amount") : undefined} hint={currency} />
          <Field label={t("holds.reason")} name="reason" value={form.reason}
            onChange={(reason) => setForm({ ...form, reason })} />
          <Field label={t("holds.days")} name="days" type="number" value={form.days}
            onChange={(days) => setForm({ ...form, days })} />
        </Dialog>
      )}
      {extending && (
        <Dialog title={t("holds.extend_title")} confirmLabel={t("holds.extend")}
          busy={extend.busy || !extending.days} onConfirm={() => void saveExtension()}
          onClose={() => setExtending(null)}>
          <ErrorNotice error={extend.error} />
          <p>{t("holds.extend_note", { date: formatDate(extending.hold.expires_on, locale) })}</p>
          <Field label={t("holds.extra_days")} name="extra_days" type="number"
            value={extending.days} onChange={(days) => setExtending({ ...extending, days })} />
        </Dialog>
      )}
    </>
  );
}

import { useState } from "react";
import { listAccounts } from "../api/accounts";
import { downloadStatement, getStatement } from "../api/reports";
import type { Statement, StatementLine } from "../api/types";
import { Amount, DataTable, ErrorNotice } from "../components";
import type { Column } from "../components";
import { currentPeriod, formatDate, formatPeriod } from "../format/dates";
import { useAction, useApi } from "../hooks/useApi";
import { useI18n } from "../i18n";

export function StatementsPage() {
  const { t, locale } = useI18n();
  const [accountId, setAccountId] = useState("");
  const [period, setPeriod] = useState(currentPeriod());

  const sellers = useApi(() => listAccounts({ kind: "seller", limit: 200 }), []);
  const statement = useApi<Statement | null>(
    () => (accountId && period ? getStatement(accountId, period) : Promise.resolve(null)),
    [accountId, period],
  );
  const save = useAction(downloadStatement);

  return (
    <>
      <div className="page-head">
        <h1>{t("statements.title")}</h1>
        {statement.data && (
          <button
            className="btn"
            disabled={save.busy}
            onClick={() => void save.run(accountId, period)}
          >
            {t("statements.download")}
          </button>
        )}
      </div>
      <div className="toolbar">
        <select
          aria-label={t("statements.seller")}
          value={accountId}
          onChange={(e) => setAccountId(e.target.value)}
        >
          <option value="">{t("statements.choose_seller")}</option>
          {sellers.data?.items.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name} ({a.currency})
            </option>
          ))}
        </select>
        <input
          type="month"
          aria-label={t("statements.period")}
          value={period}
          max={currentPeriod()}
          onChange={(e) => setPeriod(e.target.value)}
        />
      </div>
      <ErrorNotice error={sellers.error ?? statement.error ?? save.error} />
      {statement.data && !statement.error && (
        <>
          <h2>
            {statement.data.account_name}, {formatPeriod(statement.data.period, locale)}
          </h2>
          {!statement.data.closed && <p className="notice">{t("statements.not_closed")}</p>}
          <Totals statement={statement.data} />
          <Lines statement={statement.data} />
        </>
      )}
    </>
  );
}

function Totals({ statement }: { statement: Statement }) {
  const { t } = useI18n();
  const { currency, equivalent } = statement;
  const rows: [string, number][] = [
    [t("statements.opening"), statement.opening],
    [t("statements.credits"), statement.credits],
    [t("statements.debits"), statement.debits],
    [t("statements.closing"), statement.closing],
    [t("statements.fees"), statement.fees],
    [t("statements.average_sale"), statement.average_sale],
  ];
  return (
    <dl className="figures">
      {rows.map(([label, amount]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>
            <Amount amount={amount} currency={currency} />
          </dd>
        </div>
      ))}
      <div>
        <dt>{t("statements.sales_count")}</dt>
        <dd>{statement.sales_count}</dd>
      </div>
      {equivalent && (
        <div>
          <dt>{t("statements.equivalent", { rate: equivalent.rate })}</dt>
          <dd>
            <Amount amount={equivalent.amount} currency={equivalent.currency} />
          </dd>
        </div>
      )}
    </dl>
  );
}

function Lines({ statement }: { statement: Statement }) {
  const { t, locale } = useI18n();
  const { currency } = statement;
  const columns: Column<StatementLine>[] = [
    { key: "date", title: t("common.date"), render: (l) => formatDate(l.date, locale) },
    { key: "kind", title: t("common.kind"), render: (l) => t(`entry_kind.${l.kind}`) },
    { key: "memo", title: t("common.memo"), render: (l) => l.memo },
    {
      key: "amount",
      title: t("common.amount"),
      align: "right",
      render: (l) => <Amount amount={l.amount} currency={currency} signed />,
    },
    {
      key: "balance",
      title: t("statements.balance"),
      align: "right",
      render: (l) => <Amount amount={l.balance} currency={currency} />,
    },
  ];
  return (
    <DataTable
      columns={columns}
      rows={statement.lines}
      rowKey={(l) => `${l.date}:${l.ref}:${l.balance}:${l.amount}`}
      empty={t("statements.no_lines")}
    />
  );
}

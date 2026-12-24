import { useState } from "react";
import { listAccounts, listFeePlans, listTransfers, reverseTransfer } from "../api/accounts";
import type { Transfer } from "../api/types";
import { Amount, DataTable, Dialog, ErrorNotice, StatusBadge, TransferForm } from "../components";
import type { Column } from "../components";
import { formatDateTime } from "../format/dates";
import { useAction, useApi } from "../hooks/useApi";
import { useSession } from "../hooks/useSession";
import { useI18n } from "../i18n";
import { shortId } from "../utils";

export function TransfersPage() {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const [offset, setOffset] = useState(0);
  const [creating, setCreating] = useState(false);
  const [reversing, setReversing] = useState<Transfer | null>(null);

  const transfers = useApi(() => listTransfers({ offset }), [offset]);
  const accounts = useApi(() => listAccounts({ limit: 200 }), []);
  const plans = useApi(listFeePlans, []);
  const reverse = useAction(reverseTransfer);

  const known = accounts.data?.items ?? [];
  const people = known.filter((a) => a.kind === "seller" || a.kind === "buyer");
  const nameOf = (id: string) => known.find((a) => a.id === id)?.name ?? shortId(id);

  const created = () => {
    setCreating(false);
    transfers.reload();
    accounts.reload();
  };

  const confirmReversal = async () => {
    if (reversing && (await reverse.run(reversing.id))) {
      setReversing(null);
      transfers.reload();
    }
  };

  const columns: Column<Transfer>[] = [
    { key: "at", title: t("common.date"), render: (x) => formatDateTime(x.created_at, locale) },
    { key: "from", title: t("transfers.from"), render: (x) => nameOf(x.from_account) },
    { key: "to", title: t("transfers.to"), render: (x) => nameOf(x.to_account) },
    { key: "memo", title: t("common.memo"), render: (x) => x.memo },
    {
      key: "amount",
      title: t("common.amount"),
      align: "right",
      render: (x) => <Amount amount={x.amount} currency={x.currency} />,
    },
    {
      key: "fee",
      title: t("common.fee"),
      align: "right",
      render: (x) => <Amount amount={x.fee} currency={x.currency} />,
    },
    {
      key: "status",
      title: t("common.status"),
      render: (x) => <StatusBadge group="transfer" status={x.status} />,
    },
    {
      key: "actions",
      title: "",
      render: (x) =>
        x.status === "posted" &&
        can("approver") && (
          <button className="btn" onClick={() => setReversing(x)}>
            {t("common.reverse")}
          </button>
        ),
    },
  ];

  return (
    <>
      <div className="page-head">
        <h1>{t("transfers.title")}</h1>
        {can("clerk") && (
          <button className="btn btn-primary" onClick={() => setCreating(true)}>
            {t("transfers.new")}
          </button>
        )}
      </div>
      <ErrorNotice error={transfers.error ?? accounts.error} />
      {transfers.data && (
        <DataTable
          columns={columns}
          rows={transfers.data.items}
          rowKey={(x) => x.id}
          page={{ ...transfers.data, onChange: setOffset }}
        />
      )}
      {creating && (
        <Dialog title={t("transfers.new")} onClose={() => setCreating(false)}>
          <TransferForm accounts={people} plans={plans.data?.items ?? []} onDone={created} />
        </Dialog>
      )}
      {reversing && (
        <Dialog
          title={t("transfers.reverse_title")}
          confirmLabel={t("common.reverse")}
          busy={reverse.busy}
          onConfirm={() => void confirmReversal()}
          onClose={() => setReversing(null)}
        >
          <ErrorNotice error={reverse.error} />
          <p>{t("transfers.reverse_note", { name: nameOf(reversing.to_account) })}</p>
        </Dialog>
      )}
    </>
  );
}

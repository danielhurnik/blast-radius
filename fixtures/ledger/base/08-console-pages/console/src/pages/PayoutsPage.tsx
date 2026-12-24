import { useState } from "react";
import { listAccounts } from "../api/accounts";
import { approvePayout, cancelPayout, failPayout, listPayouts } from "../api/payouts";
import type { Payout } from "../api/types";
import { Amount, DataTable, Dialog, ErrorNotice, Field } from "../components";
import { PayoutForm, StatusBadge } from "../components";
import type { Column } from "../components";
import { formatDateTime } from "../format/dates";
import { useAction, useApi } from "../hooks/useApi";
import { useSession } from "../hooks/useSession";
import { useI18n } from "../i18n";

const STATUSES = ["requested", "approved", "sent", "paid", "failed", "cancelled"];

export function PayoutsPage() {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const [creating, setCreating] = useState(false);
  const [failing, setFailing] = useState<Payout | null>(null);
  const [reason, setReason] = useState("");

  const payouts = useApi(() => listPayouts({ status, offset }), [status, offset]);
  const sellers = useApi(() => listAccounts({ kind: "seller", limit: 200 }), []);
  const approve = useAction(approvePayout);
  const cancel = useAction(cancelPayout);
  const fail = useAction(failPayout);

  const sellerName = (p: Payout) =>
    sellers.data?.items.find((a) => a.id === p.account_id)?.name ?? p.account_id;

  const filterBy = (next: string) => {
    setStatus(next);
    setOffset(0);
  };

  const refresh = () => {
    payouts.reload();
    sellers.reload();
  };

  const created = () => {
    setCreating(false);
    refresh();
  };

  const act = async (action: typeof approve, payout: Payout) => {
    if (await action.run(payout.id)) refresh();
  };

  const confirmFailure = async () => {
    if (failing && (await fail.run(failing.id, reason))) {
      setFailing(null);
      setReason("");
      refresh();
    }
  };

  const actions = (p: Payout) => {
    if (!can("approver")) return null;
    if (p.status === "requested") {
      return (
        <div className="actions">
          <button className="btn" disabled={approve.busy} onClick={() => void act(approve, p)}>
            {t("payouts.approve")}
          </button>
          <button className="btn" disabled={cancel.busy} onClick={() => void act(cancel, p)}>
            {t("payouts.cancel")}
          </button>
        </div>
      );
    }
    if (p.status === "approved" || p.status === "sent") {
      return (
        <button className="btn btn-danger" onClick={() => setFailing(p)}>
          {t("payouts.fail")}
        </button>
      );
    }
    return null;
  };

  const columns: Column<Payout>[] = [
    { key: "reference", title: t("payouts.reference"), render: (p) => <code>{p.reference}</code> },
    { key: "seller", title: t("payouts.seller"), render: sellerName },
    { key: "at", title: t("common.date"), render: (p) => formatDateTime(p.created_at, locale) },
    {
      key: "amount",
      title: t("common.amount"),
      align: "right",
      render: (p) => <Amount amount={p.amount} currency={p.currency} />,
    },
    {
      key: "payout_amount",
      title: t("payouts.receives"),
      align: "right",
      render: (p) => <Amount amount={p.payout_amount} currency={p.target_currency} />,
    },
    {
      key: "status",
      title: t("common.status"),
      render: (p) => (
        <>
          <StatusBadge group="payout" status={p.status} />
          {p.failure_reason && <small> {p.failure_reason}</small>}
        </>
      ),
    },
    { key: "actions", title: "", render: actions },
  ];

  return (
    <>
      <div className="page-head">
        <h1>{t("payouts.title")}</h1>
        {can("clerk") && (
          <button className="btn btn-primary" onClick={() => setCreating(true)}>
            {t("payouts.new")}
          </button>
        )}
      </div>
      <div className="toolbar">
        <select
          aria-label={t("common.status")}
          value={status}
          onChange={(e) => filterBy(e.target.value)}
        >
          <option value="">{t("common.all")}</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {t(`status.payout.${s}`)}
            </option>
          ))}
        </select>
      </div>
      <ErrorNotice error={payouts.error ?? approve.error ?? cancel.error} />
      {payouts.data && (
        <DataTable
          columns={columns}
          rows={payouts.data.items}
          rowKey={(p) => p.id}
          empty={t("payouts.none")}
          page={{ ...payouts.data, onChange: setOffset }}
        />
      )}
      {creating && (
        <Dialog title={t("payouts.new")} onClose={() => setCreating(false)}>
          <PayoutForm
            accounts={(sellers.data?.items ?? []).filter((a) => a.status === "open")}
            onDone={created}
          />
        </Dialog>
      )}
      {failing && (
        <Dialog
          title={t("payouts.fail_title", { reference: failing.reference })}
          confirmLabel={t("payouts.fail")}
          busy={fail.busy || !reason.trim()}
          onConfirm={() => void confirmFailure()}
          onClose={() => setFailing(null)}
        >
          <ErrorNotice error={fail.error} />
          <p>{t("payouts.fail_note")}</p>
          <Field label={t("payouts.reason")} name="reason" value={reason} onChange={setReason} />
        </Dialog>
      )}
    </>
  );
}

import { useState } from "react";
import { createBatch, downloadBatch, getBatch, listBatches, sendBatch } from "../api/payouts";
import type { Payout, PayoutBatch } from "../api/types";
import { Amount, DataTable, Dialog, ErrorNotice, Field, StatusBadge } from "../components";
import type { Column } from "../components";
import { formatDate } from "../format/dates";
import { CURRENCIES } from "../format/money";
import { useAction, useApi } from "../hooks/useApi";
import { useSession } from "../hooks/useSession";
import { useI18n } from "../i18n";
import { fmtAmt } from "../utils";

export function PayoutBatchesPage() {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [draft, setDraft] = useState<{ currency: string; run_date: string } | null>(null);
  const [sending, setSending] = useState(false);

  const batches = useApi(() => listBatches({ offset }), [offset]);
  const detail = useApi<PayoutBatch | null>(
    () => (selected ? getBatch(selected) : Promise.resolve(null)),
    [selected],
  );
  const create = useAction(createBatch);
  const send = useAction(sendBatch);
  const save = useAction(downloadBatch);
  const batch = selected ? detail.data : null;

  const build = async () => {
    if (!draft) return;
    const { currency, run_date } = draft;
    if (await create.run({ currency, run_date: run_date || undefined })) {
      setDraft(null);
      batches.reload();
    }
  };

  const confirmSend = async () => {
    if (batch && (await send.run(batch.id))) {
      setSending(false);
      batches.reload();
      detail.reload();
    }
  };

  const columns: Column<PayoutBatch>[] = [
    { key: "run", title: t("batches.run_date"), render: (b) => formatDate(b.run_date, locale) },
    { key: "count", title: t("batches.count"), align: "right", render: (b) => b.payout_count },
    { key: "total", title: t("common.total"), align: "right",
      render: (b) => `${fmtAmt(b.total)} ${b.currency}` },
    { key: "status", title: t("common.status"),
      render: (b) => <StatusBadge group="batch" status={b.status} /> },
    { key: "by", title: t("common.created_by"), render: (b) => b.created_by },
  ];

  const payoutColumns: Column<Payout>[] = [
    { key: "reference", title: t("payouts.reference"), render: (p) => <code>{p.reference}</code> },
    { key: "beneficiary", title: t("payouts.beneficiary"), render: (p) => p.beneficiary },
    { key: "bank", title: t("payouts.bank_account"), render: (p) => p.bank_account },
    { key: "amount", title: t("common.amount"), align: "right",
      render: (p) => <Amount amount={p.payout_amount} currency={p.target_currency} /> },
    { key: "status", title: t("common.status"),
      render: (p) => <StatusBadge group="payout" status={p.status} /> },
  ];

  return (
    <>
      <div className="page-head">
        <h1>{t("batches.title")}</h1>
        {can("approver") && (
          <button className="btn" onClick={() => setDraft({ currency: "EUR", run_date: "" })}>
            {t("batches.build")}
          </button>
        )}
      </div>
      <ErrorNotice error={batches.error ?? detail.error ?? save.error} />
      {batches.data && (
        <DataTable columns={columns} rows={batches.data.items} rowKey={(b) => b.id}
          onRowClick={(b) => setSelected(b.id)} page={{ ...batches.data, onChange: setOffset }} />
      )}
      {batch && (
        <section>
          <div className="page-head">
            <h2>{t("batches.payouts_on", { date: formatDate(batch.run_date, locale) })}</h2>
            {can("approver") && (
              <div className="actions">
                <button
                  className="btn"
                  onClick={() =>
                    void save.run(batch.id, `payouts-${batch.run_date}-${batch.currency}.csv`)
                  }
                >
                  {t("batches.export")}
                </button>
                {batch.status === "open" && (
                  <button className="btn btn-primary" onClick={() => setSending(true)}>
                    {t("batches.send")}
                  </button>
                )}
              </div>
            )}
          </div>
          <DataTable columns={payoutColumns} rows={batch.payouts ?? []} rowKey={(p) => p.id} />
        </section>
      )}
      {draft && (
        <Dialog title={t("batches.build")} busy={create.busy} onConfirm={() => void build()}
          onClose={() => setDraft(null)}>
          <ErrorNotice error={create.error} />
          <Field label={t("common.currency")} name="currency" value={draft.currency}
            onChange={(currency) => setDraft({ ...draft, currency })}>
            <select id="currency" value={draft.currency}
              onChange={(e) => setDraft({ ...draft, currency: e.target.value })}>
              {CURRENCIES.map((code) => (
                <option key={code}>{code}</option>
              ))}
            </select>
          </Field>
          <Field label={t("batches.run_date")} name="run_date" type="date" value={draft.run_date}
            onChange={(run_date) => setDraft({ ...draft, run_date })}
            hint={t("batches.run_date_hint")} />
        </Dialog>
      )}
      {batch && sending && (
        <Dialog title={t("batches.send")} confirmLabel={t("batches.send")} busy={send.busy}
          onConfirm={() => void confirmSend()} onClose={() => setSending(false)}>
          <ErrorNotice error={send.error} />
          <p>{t("batches.send_note", { count: batch.payout_count })}</p>
        </Dialog>
      )}
    </>
  );
}

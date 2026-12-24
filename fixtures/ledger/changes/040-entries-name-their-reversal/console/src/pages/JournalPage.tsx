import { useState } from "react";
import { listEntries, reverseEntry } from "../api/accounts";
import type { JournalEntry } from "../api/types";
import { Amount, DataTable, DateRange, Dialog, ErrorNotice, Field } from "../components";
import type { Column } from "../components";
import { formatDate } from "../format/dates";
import { useAction, useApi } from "../hooks/useApi";
import { useSession } from "../hooks/useSession";
import { useI18n } from "../i18n";
import { shortId } from "../utils";

const KINDS = ["manual", "transfer", "payout", "reversal"];

export function JournalPage() {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const [f, setF] = useState({ from: "", to: "", kind: "", offset: 0 });
  const [sel, setSel] = useState<JournalEntry | null>(null);
  const [memo, setMemo] = useState("");
  const res = useApi(() => listEntries(f), [f]);
  const rev = useAction(reverseEntry);

  const doReverse = async () => {
    if (!sel || !(await rev.run(sel.id, memo))) return;
    setSel(null);
    res.reload();
  };

  const cols: Column<JournalEntry>[] = [
    { key: "id", title: t("journal.entry"), render: (e) => <code>{shortId(e.id)}</code> },
    { key: "date", title: t("common.date"), render: (e) => formatDate(e.entry_date, locale) },
    { key: "kind", title: t("common.kind"), render: (e) => t(`entry_kind.${e.kind}`) },
    { key: "memo", title: t("common.memo"), render: (e) => e.memo },
    {
      key: "postings",
      title: t("journal.postings"),
      render: (e) => (
        <ul className="postings">
          {e.postings.map((p, i) => (
            <li key={i}>
              {p.account_name} <Amount amount={p.amount} currency={p.currency} signed />
            </li>
          ))}
        </ul>
      ),
    },
    { key: "by", title: t("common.created_by"), render: (e) => e.created_by },
    {
      key: "act",
      title: "",
      render: (e) =>
        e.reversed_by ? (
          t("journal.reversed_by", { id: shortId(e.reversed_by) })
        ) : e.kind === "manual" && can("approver") ? (
          <button className="btn" onClick={() => { setMemo(""); setSel(e); }}>
            {t("common.reverse")}
          </button>
        ) : null,
    },
  ];

  return (
    <>
      <div className="page-head">
        <h1>{t("journal.title")}</h1>
      </div>
      <div className="toolbar">
        <DateRange
          from={f.from}
          to={f.to}
          onChange={(from, to) => setF({ ...f, from, to, offset: 0 })}
        />
        <select
          aria-label={t("common.kind")}
          value={f.kind}
          onChange={(e) => setF({ ...f, kind: e.target.value, offset: 0 })}
        >
          <option value="">{t("common.all")}</option>
          {KINDS.map((k) => (
            <option key={k} value={k}>{t(`entry_kind.${k}`)}</option>
          ))}
        </select>
      </div>
      <ErrorNotice error={res.error} />
      {res.data && (
        <DataTable
          columns={cols}
          rows={res.data.items}
          rowKey={(e) => e.id}
          page={{ ...res.data, onChange: (offset) => setF({ ...f, offset }) }}
        />
      )}
      {sel && (
        <Dialog
          title={t("journal.reverse_title", { id: shortId(sel.id) })}
          confirmLabel={t("common.reverse")}
          busy={rev.busy}
          onConfirm={() => void doReverse()}
          onClose={() => setSel(null)}
        >
          <ErrorNotice error={rev.error} />
          <p>{t("journal.reverse_note")}</p>
          <Field label={t("common.memo")} name="memo" value={memo} onChange={setMemo} />
        </Dialog>
      )}
    </>
  );
}

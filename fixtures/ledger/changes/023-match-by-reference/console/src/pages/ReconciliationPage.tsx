import { useRef, useState } from "react";
import type { ChangeEvent } from "react";
import {
  getBankFile,
  ignoreLine,
  listBankFiles,
  matchLine,
  uploadBankFile,
} from "../api/reports";
import type { BankFile, BankLine } from "../api/types";
import { Amount, DataTable, Dialog, ErrorNotice, Field, StatusBadge } from "../components";
import type { Column } from "../components";
import { formatDate, formatDateTime } from "../format/dates";
import { useAction, useApi } from "../hooks/useApi";
import { useSession } from "../hooks/useSession";
import { useI18n } from "../i18n";

export function ReconciliationPage() {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const input = useRef<HTMLInputElement>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [matching, setMatching] = useState<BankLine | null>(null);
  const [reference, setReference] = useState("");

  const files = useApi(listBankFiles, []);
  const file = useApi<BankFile | null>(
    () => (selected ? getBankFile(selected) : Promise.resolve(null)),
    [selected],
  );
  const upload = useAction(async (picked: File) => {
    const imported = await uploadBankFile(picked.name, await picked.text());
    setSelected(imported.id);
  });
  const match = useAction(matchLine);
  const ignore = useAction(ignoreLine);

  const refresh = () => {
    files.reload();
    file.reload();
  };

  const pick = async (event: ChangeEvent<HTMLInputElement>) => {
    const picked = event.target.files?.[0];
    if (!picked) return;
    if (await upload.run(picked)) files.reload();
    // Lets the same file be chosen again after it was corrected.
    if (input.current) input.current.value = "";
  };

  const startMatch = (line: BankLine) => {
    setReference(line.payout_reference ?? "");
    setMatching(line);
  };

  const confirmMatch = async () => {
    if (matching && (await match.run(matching.id, reference.trim()))) {
      setMatching(null);
      refresh();
    }
  };

  const skip = async (line: BankLine) => {
    if (await ignore.run(line.id)) refresh();
  };

  const fileColumns: Column<BankFile>[] = [
    { key: "name", title: t("recon.filename"), render: (f) => f.filename },
    { key: "at", title: t("recon.uploaded"), render: (f) => formatDateTime(f.created_at, locale) },
    { key: "by", title: t("recon.uploaded_by"), render: (f) => f.uploaded_by },
    { key: "matched", title: t("recon.matched"), align: "right",
      render: (f) => `${f.matched_count} / ${f.line_count}` },
  ];

  const lineColumns: Column<BankLine>[] = [
    { key: "no", title: "#", align: "right", render: (l) => l.line_no },
    { key: "date", title: t("recon.booked_on"), render: (l) => formatDate(l.booked_on, locale) },
    { key: "counterparty", title: t("recon.counterparty"), render: (l) => l.counterparty },
    { key: "reference", title: t("recon.reference"), render: (l) => l.reference },
    { key: "amount", title: t("common.amount"), align: "right",
      render: (l) => <Amount amount={l.amount} currency={l.currency} signed /> },
    { key: "status", title: t("common.status"),
      render: (l) => <StatusBadge group="bank_line" status={l.status} /> },
    {
      key: "actions",
      title: "",
      render: (l) =>
        l.status !== "matched" &&
        l.status !== "ignored" && (
          <div className="actions">
            {can("approver") && (
              <button className="btn" onClick={() => startMatch(l)}>
                {t("recon.match")}
              </button>
            )}
            {can("clerk") && (
              <button className="btn" disabled={ignore.busy} onClick={() => void skip(l)}>
                {t("recon.ignore")}
              </button>
            )}
          </div>
        ),
    },
  ];

  return (
    <>
      <div className="page-head">
        <h1>{t("recon.title")}</h1>
        {can("clerk") && (
          <label className="btn btn-primary">
            {upload.busy ? t("common.loading") : t("recon.upload")}
            <input ref={input} type="file" accept=".csv,text/csv" hidden onChange={pick} />
          </label>
        )}
      </div>
      <ErrorNotice error={upload.error ?? files.error ?? file.error ?? ignore.error} />
      <DataTable columns={fileColumns} rows={files.data?.items ?? []} rowKey={(f) => f.id}
        onRowClick={(f) => setSelected(f.id)} empty={t("recon.no_files")} />
      {file.data && (
        <>
          <h2>{file.data.filename}</h2>
          <DataTable columns={lineColumns} rows={file.data.lines ?? []}
            rowKey={(l) => String(l.id)} />
        </>
      )}
      {matching && (
        <Dialog title={t("recon.match_title", { line: matching.line_no })}
          confirmLabel={t("recon.match")} busy={match.busy || !reference.trim()}
          onConfirm={() => void confirmMatch()} onClose={() => setMatching(null)}>
          <ErrorNotice error={match.error} />
          <p>{t("recon.match_note")}</p>
          <Field label={t("recon.payout_reference")} name="reference" value={reference}
            onChange={setReference} />
        </Dialog>
      )}
    </>
  );
}

import { useState } from "react";
import { listFeePlans, saveFeePlan } from "../api/accounts";
import { listRates, saveRates } from "../api/payouts";
import type { FeePlan, Rate } from "../api/types";
import { DataTable, Dialog, ErrorNotice, Field } from "../components";
import type { Column } from "../components";
import { formatDate, formatDateTime } from "../format/dates";
import { CURRENCIES } from "../format/money";
import { useAction, useApi } from "../hooks/useApi";
import { useSession } from "../hooks/useSession";
import { useI18n } from "../i18n";

const QUOTED = CURRENCIES.filter((code) => code !== "EUR");
const NUMBERS = [
  { name: "flat", label: "fees.flat" },
  { name: "bps", label: "fees.bps" },
  { name: "min_fee", label: "fees.min_fee" },
  { name: "max_fee", label: "fees.max_fee" },
] as const;

type Draft = { code: string; label: string; active: boolean } & Record<
  (typeof NUMBERS)[number]["name"],
  string
>;

function toDraft(plan: FeePlan): Draft {
  return {
    code: plan.code,
    label: plan.label,
    active: plan.active,
    flat: String(plan.flat),
    bps: String(plan.bps),
    min_fee: String(plan.min_fee),
    max_fee: plan.max_fee === null ? "" : String(plan.max_fee),
  };
}

export function FeesPage() {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const [draft, setDraft] = useState<Draft | null>(null);
  const plans = useApi(listFeePlans, []);
  const save = useAction(saveFeePlan);

  const submit = async () => {
    if (!draft) return;
    const done = await save.run(draft.code, {
      label: draft.label,
      flat: Number(draft.flat),
      bps: Number(draft.bps),
      min_fee: Number(draft.min_fee),
      max_fee: draft.max_fee === "" ? null : Number(draft.max_fee),
      active: draft.active,
    });
    if (done) {
      setDraft(null);
      plans.reload();
    }
  };

  const columns: Column<FeePlan>[] = [
    { key: "label", title: t("common.name"), render: (p) => p.label },
    { key: "flat", title: t("fees.flat"), align: "right", render: (p) => p.flat },
    { key: "bps", title: t("fees.percent"), align: "right", render: (p) => `${p.bps / 100} %` },
    { key: "min", title: t("fees.min_fee"), align: "right", render: (p) => p.min_fee },
    { key: "max", title: t("fees.max_fee"), align: "right", render: (p) => p.max_fee ?? "" },
    { key: "active", title: t("common.active"),
      render: (p) => (p.active ? t("common.yes") : t("common.no")) },
    { key: "at", title: t("fees.updated"), render: (p) => formatDateTime(p.updated_at, locale) },
  ];

  return (
    <>
      <div className="page-head">
        <h1>{t("fees.title")}</h1>
      </div>
      <ErrorNotice error={plans.error} />
      <DataTable columns={columns} rows={plans.data?.items ?? []} rowKey={(p) => p.code}
        onRowClick={can("admin") ? (p) => setDraft(toDraft(p)) : undefined} />
      <Rates />
      {draft && (
        <Dialog title={t("fees.edit", { code: draft.code })} confirmLabel={t("common.save")}
          busy={save.busy} onConfirm={() => void submit()} onClose={() => setDraft(null)}>
          <ErrorNotice error={save.error} />
          <Field label={t("common.name")} name="label" value={draft.label}
            onChange={(label) => setDraft({ ...draft, label })} />
          {NUMBERS.map(({ name, label }) => (
            <Field key={name} label={t(label)} name={name} type="number" value={draft[name]}
              onChange={(value) => setDraft({ ...draft, [name]: value })} />
          ))}
          <label className="check">
            <input type="checkbox" checked={draft.active}
              onChange={(e) => setDraft({ ...draft, active: e.target.checked })} />
            {t("common.active")}
          </label>
        </Dialog>
      )}
    </>
  );
}

function Rates() {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const [day, setDay] = useState(new Date().toISOString().slice(0, 10));
  const [typed, setTyped] = useState<Record<string, string>>({});
  const rates = useApi(listRates, []);
  const save = useAction(saveRates);

  const submit = async () => {
    const filled = Object.entries(typed)
      .map(([code, rate]) => [code, rate.trim().replace(",", ".")])
      .filter(([, rate]) => rate !== "");
    if (await save.run(day, Object.fromEntries(filled))) {
      setTyped({});
      rates.reload();
    }
  };

  const columns: Column<Rate>[] = [
    { key: "quote", title: t("common.currency"), render: (r) => r.quote },
    { key: "rate", title: t("rates.per_euro"), align: "right", render: (r) => r.rate },
    { key: "day", title: t("rates.day"), render: (r) => formatDate(r.day, locale) },
  ];

  return (
    <section>
      <h2>{t("rates.title")}</h2>
      <ErrorNotice error={rates.error ?? save.error} />
      <DataTable columns={columns} rows={rates.data?.items ?? []} rowKey={(r) => r.quote} />
      {can("approver") && (
        <div className="toolbar">
          <Field label={t("rates.day")} name="day" type="date" value={day} onChange={setDay} />
          {QUOTED.map((code) => (
            <Field key={code} label={code} name={`rate-${code}`} value={typed[code] ?? ""}
              onChange={(rate) => setTyped({ ...typed, [code]: rate })} />
          ))}
          <button className="btn" disabled={save.busy} onClick={() => void submit()}>
            {t("rates.save")}
          </button>
        </div>
      )}
    </section>
  );
}

import { useState } from "react";
import { listActivity } from "../api/reports";
import type { Activity } from "../api/types";
import { DataTable, ErrorNotice } from "../components";
import type { Column } from "../components";
import { formatDateTime } from "../format/dates";
import { useApi } from "../hooks/useApi";
import { useI18n } from "../i18n";

const SUBJECTS = [
  "account",
  "entry",
  "transfer",
  "hold",
  "fee_plan",
  "rates",
  "payout",
  "batch",
  "statement",
  "bank_file",
  "bank_line",
  "webhook",
  "user",
];

export function ActivityPage() {
  const { t, locale } = useI18n();
  const [filter, setFilter] = useState({ subject_type: "", actor: "", offset: 0 });
  const [actor, setActor] = useState("");
  const activity = useApi(() => listActivity(filter), [filter]);

  const applyActor = () => {
    if (actor !== filter.actor) setFilter({ ...filter, actor, offset: 0 });
  };

  const columns: Column<Activity>[] = [
    { key: "at", title: t("activity.at"), render: (a) => formatDateTime(a.at, locale) },
    { key: "actor", title: t("activity.actor"), render: (a) => a.actor },
    { key: "action", title: t("activity.action"), render: (a) => <code>{a.action}</code> },
    { key: "subject", title: t("activity.subject"), render: (a) => a.subject_id },
    {
      key: "detail",
      title: t("activity.detail"),
      render: (a) =>
        Object.entries(a.detail)
          .map(([name, value]) => `${name}: ${String(value)}`)
          .join(", "),
    },
  ];

  return (
    <>
      <div className="page-head">
        <h1>{t("activity.title")}</h1>
      </div>
      <div className="toolbar">
        <select
          aria-label={t("activity.subject")}
          value={filter.subject_type}
          onChange={(e) => setFilter({ ...filter, subject_type: e.target.value, offset: 0 })}
        >
          <option value="">{t("common.all")}</option>
          {SUBJECTS.map((subject) => (
            <option key={subject}>{subject}</option>
          ))}
        </select>
        <input
          type="search"
          placeholder={t("activity.actor")}
          value={actor}
          onChange={(e) => setActor(e.target.value)}
          onBlur={applyActor}
          onKeyDown={(e) => e.key === "Enter" && applyActor()}
        />
      </div>
      <ErrorNotice error={activity.error} />
      {activity.data && (
        <DataTable
          columns={columns}
          rows={activity.data.items}
          rowKey={(a) => String(a.id)}
          page={{ ...activity.data, onChange: (offset) => setFilter({ ...filter, offset }) }}
        />
      )}
    </>
  );
}

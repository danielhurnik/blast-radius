import { useState } from "react";
import { addWebhook, listWebhooks, removeWebhook } from "../api/admin";
import { listDeliveries, retryDelivery } from "../api/admin";
import type { Page, WebhookDelivery, WebhookEndpoint } from "../api/types";
import { DataTable, Dialog, ErrorNotice, Field, StatusBadge } from "../components";
import type { Column } from "../components";
import { formatDateTime } from "../format/dates";
import { useAction, useApi } from "../hooks/useApi";
import { useI18n } from "../i18n";

const EVENTS = [
  "transfer.created",
  "transfer.reversed",
  "payout.approved",
  "payout.sent",
  "payout.paid",
  "payout.failed",
  "payout.cancelled",
  "statement.ready",
];

const BLANK = { url: "", account_id: "", events: [] as string[] };

export function WebhooksPage() {
  const { t, locale } = useI18n();
  const [draft, setDraft] = useState<typeof BLANK | null>(null);
  const [secret, setSecret] = useState<string | null>(null);
  const [selected, setSelected] = useState<WebhookEndpoint | null>(null);
  const [offset, setOffset] = useState(0);

  const endpoints = useApi(listWebhooks, []);
  const deliveries = useApi<Page<WebhookDelivery> | null>(
    () => (selected ? listDeliveries(selected.id, { offset }) : Promise.resolve(null)),
    [selected, offset],
  );
  const add = useAction(async (body: typeof BLANK) => {
    const created = await addWebhook({ ...body, account_id: body.account_id || undefined });
    setSecret(created.secret ?? null);
  });
  const remove = useAction(removeWebhook);
  const retry = useAction(retryDelivery);

  const save = async () => {
    if (draft && (await add.run(draft))) {
      setDraft(null);
      endpoints.reload();
    }
  };

  const drop = async (endpoint: WebhookEndpoint) => {
    if (!window.confirm(t("webhooks.remove_confirm", { url: endpoint.url }))) return;
    if (await remove.run(endpoint.id)) {
      setSelected(null);
      endpoints.reload();
    }
  };

  const again = async (delivery: WebhookDelivery) => {
    if (await retry.run(delivery.id)) deliveries.reload();
  };

  const toggle = (event: string) =>
    setDraft((old) => {
      if (!old) return old;
      const events = old.events.includes(event)
        ? old.events.filter((e) => e !== event)
        : [...old.events, event];
      return { ...old, events };
    });

  const show = (endpoint: WebhookEndpoint) => {
    setOffset(0);
    setSelected(endpoint);
  };

  const columns: Column<WebhookEndpoint>[] = [
    { key: "url", title: t("webhooks.url"), render: (w) => w.url },
    { key: "events", title: t("webhooks.events"), render: (w) => w.events.join(", ") },
    { key: "account", title: t("webhooks.account"),
      render: (w) => w.account_id ?? t("common.all") },
    {
      key: "actions",
      title: "",
      render: (w) => (
        <div className="actions">
          <button className="btn" onClick={() => show(w)}>
            {t("webhooks.deliveries")}
          </button>
          <button className="btn btn-danger" onClick={() => void drop(w)}>
            {t("webhooks.remove")}
          </button>
        </div>
      ),
    },
  ];

  const deliveryColumns: Column<WebhookDelivery>[] = [
    { key: "at", title: t("common.date"), render: (d) => formatDateTime(d.created_at, locale) },
    { key: "event", title: t("webhooks.event"), render: (d) => d.event },
    { key: "status", title: t("common.status"),
      render: (d) => <StatusBadge group="delivery" status={d.status} /> },
    { key: "tries", title: t("webhooks.attempts"), align: "right", render: (d) => d.attempts },
    { key: "code", title: t("webhooks.response"), align: "right", render: (d) => d.response_code },
    {
      key: "actions",
      title: "",
      render: (d) =>
        d.status === "failed" && (
          <button className="btn" disabled={retry.busy} onClick={() => void again(d)}>
            {t("webhooks.retry")}
          </button>
        ),
    },
  ];

  return (
    <>
      <div className="page-head">
        <h1>{t("webhooks.title")}</h1>
        <button className="btn btn-primary" onClick={() => setDraft(BLANK)}>
          {t("webhooks.add")}
        </button>
      </div>
      {secret && (
        <p className="notice">
          {t("webhooks.secret_note")} <code>{secret}</code>
        </p>
      )}
      <ErrorNotice error={endpoints.error ?? remove.error ?? deliveries.error ?? retry.error} />
      <DataTable columns={columns} rows={endpoints.data?.items ?? []} rowKey={(w) => w.id} />
      {selected && deliveries.data && (
        <>
          <h2>{selected.url}</h2>
          <DataTable columns={deliveryColumns} rows={deliveries.data.items} rowKey={(d) => d.id}
            page={{ ...deliveries.data, onChange: setOffset }} />
        </>
      )}
      {draft && (
        <Dialog title={t("webhooks.add")} confirmLabel={t("common.save")} busy={add.busy}
          onConfirm={() => void save()} onClose={() => setDraft(null)}>
          <ErrorNotice error={add.error} />
          <Field label={t("webhooks.url")} name="url" type="url" value={draft.url}
            onChange={(url) => setDraft({ ...draft, url })} />
          <Field label={t("webhooks.account")} name="account_id" value={draft.account_id}
            onChange={(account_id) => setDraft({ ...draft, account_id })}
            hint={t("webhooks.account_hint")} />
          <fieldset>
            <legend>{t("webhooks.events")}</legend>
            {EVENTS.map((event) => (
              <label key={event} className="check">
                <input type="checkbox" checked={draft.events.includes(event)}
                  onChange={() => toggle(event)} />
                {event}
              </label>
            ))}
          </fieldset>
        </Dialog>
      )}
    </>
  );
}

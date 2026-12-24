import { useState } from "react";
import type { FormEvent } from "react";
import { createTransfer } from "../api/accounts";
import type { Account, FeePlan } from "../api/types";
import { parseAmount, previewFee } from "../format/money";
import { useAction } from "../hooks/useApi";
import { useI18n } from "../i18n";
import { Amount } from "./Amount";
import { ErrorNotice } from "./ErrorNotice";
import { Field } from "./Field";

type Values = { from: string; to: string; amount: string; memo: string; plan: string };
type Props = { accounts: Account[]; plans: FeePlan[]; onDone: () => void };

const SELLER_PLAN = "standard";
const EMPTY: Values = { from: "", to: "", amount: "", memo: "", plan: "" };

export function TransferForm({ accounts, plans, onDone }: Props) {
  const { t } = useI18n();
  const [values, setValues] = useState(EMPTY);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const create = useAction(createTransfer);

  const find = (id: string) => accounts.find((account) => account.id === id);
  const currency = find(values.from)?.currency ?? "EUR";
  const amount = parseAmount(values.amount, currency);
  const plan = plans.find((p) => p.code === values.plan);
  const fee = plan && amount ? previewFee(plan, amount) : 0;

  const set = (field: keyof Values) => (value: string) =>
    setValues((old) => ({ ...old, [field]: value }));

  const chooseReceiver = (id: string) => {
    const usual = find(id)?.kind === "seller" ? SELLER_PLAN : "";
    setValues((old) => ({ ...old, to: id, plan: usual }));
  };

  const validate = (v: Values) => {
    const found: Record<string, string> = {};
    if (!v.from) found.from = "form.required";
    if (!v.to) found.to = "form.required";
    else if (v.from === v.to) found.to = "form.same_account";
    else if (v.from && find(v.from)?.currency !== find(v.to)?.currency) found.to = "form.currency";
    if (!parseAmount(v.amount, currency)) found.amount = "form.amount";
    return found;
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const found = validate(values);
    setErrors(found);
    if (Object.keys(found).length > 0 || !amount) return;
    const done = await create.run({
      from_account: values.from,
      to_account: values.to,
      amount,
      memo: values.memo,
      fee_plan: values.plan,
    });
    if (done) onDone();
  };

  const message = (field: string) => (errors[field] ? t(errors[field]) : undefined);
  const options = accounts
    .filter((account) => account.status !== "closed")
    .map((account) => (
      <option key={account.id} value={account.id}>
        {account.name} ({account.currency})
      </option>
    ));

  return (
    <form onSubmit={(event) => void submit(event)}>
      <ErrorNotice error={create.error} />
      <Field
        label={t("transfers.from")}
        name="from"
        value={values.from}
        onChange={set("from")}
        error={message("from")}
      >
        <select id="from" value={values.from} onChange={(e) => set("from")(e.target.value)}>
          <option value="">{t("common.choose")}</option>
          {options}
        </select>
      </Field>
      <Field
        label={t("transfers.to")}
        name="to"
        value={values.to}
        onChange={chooseReceiver}
        error={message("to")}
      >
        <select id="to" value={values.to} onChange={(e) => chooseReceiver(e.target.value)}>
          <option value="">{t("common.choose")}</option>
          {options}
        </select>
      </Field>
      <Field
        label={t("common.amount")}
        name="amount"
        value={values.amount}
        onChange={set("amount")}
        error={message("amount")}
        hint={currency}
      />
      <Field label={t("transfers.fee_plan")} name="plan" value={values.plan} onChange={set("plan")}>
        <select id="plan" value={values.plan} onChange={(e) => set("plan")(e.target.value)}>
          <option value="">{t("transfers.no_fee")}</option>
          {plans.filter((p) => p.active).map((p) => (
            <option key={p.code} value={p.code}>
              {p.label}
            </option>
          ))}
        </select>
      </Field>
      <Field label={t("common.memo")} name="memo" value={values.memo} onChange={set("memo")} />
      {amount !== null && amount > 0 && (
        <dl className="figures">
          <dt>{t("common.fee")}</dt>
          <dd><Amount amount={fee} currency={currency} /></dd>
          <dt>{t("transfers.net")}</dt>
          <dd><Amount amount={amount - fee} currency={currency} /></dd>
        </dl>
      )}
      <button className="btn btn-primary" disabled={create.busy}>
        {t("transfers.submit")}
      </button>
    </form>
  );
}

import { useMemo, useState } from "react";
import type { FormEvent } from "react";
import { quotePayout, requestPayout } from "../api/payouts";
import type { QuoteInput } from "../api/payouts";
import type { Account, PayoutQuote } from "../api/types";
import { CURRENCIES, parseAmount } from "../format/money";
import { useAction, useApi } from "../hooks/useApi";
import { useI18n } from "../i18n";
import { cls, debounce } from "../utils";
import { Amount } from "./Amount";
import { ErrorNotice } from "./ErrorNotice";
import { Field } from "./Field";

type Values = {
  account: string;
  amount: string;
  target: string;
  beneficiary: string;
  bankAccount: string;
};

const EMPTY = { account: "", amount: "", target: "EUR", beneficiary: "", bankAccount: "" };

export function PayoutForm({ accounts, onDone }: { accounts: Account[]; onDone: () => void }) {
  const { t } = useI18n();
  const [values, setValues] = useState<Values>(EMPTY);
  const [errors, setErrors] = useState<Partial<Values>>({});
  const [asked, setAsked] = useState<QuoteInput | null>(null);
  const askLater = useMemo(() => debounce((input: QuoteInput | null) => setAsked(input), 400), []);
  const quote = useApi<PayoutQuote | null>(
    () => (asked ? quotePayout(asked) : Promise.resolve(null)),
    [asked],
  );
  const request = useAction(requestPayout);

  const currencyOf = (id: string) => accounts.find((a) => a.id === id)?.currency ?? "EUR";
  const account = accounts.find((a) => a.id === values.account);
  const currency = currencyOf(values.account);

  const validate = (values: Values): Partial<Values> => {
    const missing: Partial<Values> = {};
    if (!values.account) missing.account = "form.required";
    if (!values.beneficiary.trim()) missing.beneficiary = "form.required";
    if (!values.bankAccount.trim()) missing.bankAccount = "form.required";
    if (!parseAmount(values.amount, currency)) missing.amount = "form.amount";
    return missing;
  };

  const change = (patch: Partial<Values>) => {
    const next = { ...values, ...patch };
    setValues(next);
    const amount = parseAmount(next.amount, currencyOf(next.account));
    askLater(
      next.account && amount
        ? { account_id: next.account, amount, target_currency: next.target }
        : null,
    );
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const found = validate(values);
    setErrors(found);
    const amount = parseAmount(values.amount, currency);
    if (Object.keys(found).length > 0 || amount === null) return;
    const done = await request.run({
      account_id: values.account,
      amount,
      target_currency: values.target,
      beneficiary: values.beneficiary.trim(),
      bank_account: values.bankAccount.trim(),
    });
    if (done) onDone();
  };

  const field = (name: keyof Values, label: string) => ({
    label,
    name,
    value: values[name],
    onChange: (value: string) => change({ [name]: value }),
    error: errors[name] && t(errors[name]),
  });

  return (
    <form onSubmit={(event) => void submit(event)}>
      <ErrorNotice error={request.error ?? quote.error} />
      <Field {...field("account", t("payouts.seller"))}>
        <select
          id="account"
          value={values.account}
          onChange={(e) => change({ account: e.target.value, target: currencyOf(e.target.value) })}
        >
          <option value="">{t("common.choose")}</option>
          {accounts.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name} ({a.currency})
            </option>
          ))}
        </select>
      </Field>
      {account && (
        <p className="field-hint">
          {t("accounts.available")}{" "}
          <Amount amount={account.balances.available} currency={account.currency} />
        </p>
      )}
      <Field {...field("amount", t("common.amount"))} hint={currency} />
      <Field {...field("target", t("payouts.target_currency"))}>
        <select
          id="target"
          value={values.target}
          onChange={(e) => change({ target: e.target.value })}
        >
          {CURRENCIES.map((code) => (
            <option key={code}>{code}</option>
          ))}
        </select>
      </Field>
      <Field {...field("beneficiary", t("payouts.beneficiary"))} />
      <Field {...field("bankAccount", t("payouts.bank_account"))} />
      {asked && quote.data && !quote.error && (
        <dl className={cls("figures", quote.loading && "figures-stale")}>
          <dt>{t("common.fee")}</dt>
          <dd><Amount amount={quote.data.fee} currency={quote.data.currency} /></dd>
          {quote.data.rate !== null && (
            <>
              <dt>{t("payouts.rate")}</dt>
              <dd>{quote.data.rate}</dd>
              <dt>{t("payouts.margin")}</dt>
              <dd><Amount amount={quote.data.margin} currency={quote.data.target_currency} /></dd>
            </>
          )}
          <dt>{t("payouts.receives")}</dt>
          <dd>
            <Amount amount={quote.data.payout_amount} currency={quote.data.target_currency} />
          </dd>
        </dl>
      )}
      <button className="btn btn-primary" disabled={request.busy}>
        {t("payouts.submit")}
      </button>
    </form>
  );
}

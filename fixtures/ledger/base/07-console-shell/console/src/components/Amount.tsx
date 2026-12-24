import { formatAmount } from "../format/money";
import { useI18n } from "../i18n";

type Props = { amount: number; currency: string; signed?: boolean };

export function Amount({ amount, currency, signed = false }: Props) {
  const { locale } = useI18n();
  const text = formatAmount(amount, currency, locale);
  return (
    <span className={signed && amount < 0 ? "amount amount-neg" : "amount"}>
      {signed && amount > 0 ? `+${text}` : text}
    </span>
  );
}

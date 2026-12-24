import type { FeePlan, Locale } from "../api/types";

const EXPONENTS: Record<string, number> = { EUR: 2, CZK: 2, GBP: 2, USD: 2, JPY: 0 };
const LANGUAGE_TAGS: Record<Locale, string> = { en: "en-GB", cs: "cs-CZ" };

export const CURRENCIES = Object.keys(EXPONENTS);

/** Number of decimal places the currency is written with. */
export function decimals(currency: string): number {
  return EXPONENTS[currency] ?? 2;
}

/** Rounds a computed amount to whole minor units. */
export function roundMinor(value: number): number {
  return Math.round(value);
}

/** Formats minor units for people: 123450 EUR is "€1,234.50" or "1 234,50 €". */
export function formatAmount(amount: number, currency: string, locale: Locale = "en"): string {
  const digits = decimals(currency);
  return new Intl.NumberFormat(LANGUAGE_TAGS[locale], {
    style: "currency",
    currency,
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(amount / 10 ** digits);
}

/**
 * Reads what a person typed into minor units. Takes a comma or a point as the decimal mark and
 * spaces between thousands; returns null for anything else.
 */
export function parseAmount(text: string, currency: string): number | null {
  const compact = text.replace(/\s/g, "").replace(",", ".");
  const parts = /^(\d+)(?:\.(\d+))?$/.exec(compact);
  if (!parts) return null;
  const digits = decimals(currency);
  const fraction = parts[2] ?? "";
  if (fraction.length > digits) return null;
  const amount = Number(parts[1] + fraction.padEnd(digits, "0"));
  return Number.isSafeInteger(amount) ? amount : null;
}

/** The fee a plan takes from an amount, shown while a transfer is being typed. */
export function previewFee(plan: FeePlan, amount: number): number {
  let fee = plan.flat + roundMinor((amount * plan.bps) / 10_000);
  fee = Math.max(fee, plan.min_fee);
  if (plan.max_fee !== null) fee = Math.min(fee, plan.max_fee);
  return Math.min(fee, amount);
}

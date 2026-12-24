import type { Locale } from "../api/types";

const TAGS: Record<Locale, string> = { en: "en-GB", cs: "cs-CZ" };

export function formatDate(day: string, locale: Locale = "en"): string {
  return new Intl.DateTimeFormat(TAGS[locale], {
    day: "numeric",
    month: locale === "cs" ? "numeric" : "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(`${day}T00:00:00Z`));
}

export function formatDateTime(ts: string, locale: Locale = "en"): string {
  return new Intl.DateTimeFormat(TAGS[locale], {
    day: "numeric",
    month: locale === "cs" ? "numeric" : "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(ts));
}

export function currentPeriod(): string {
  return new Date().toISOString().slice(0, 7);
}

export function formatPeriod(period: string, locale: Locale = "en"): string {
  return new Intl.DateTimeFormat(TAGS[locale], {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(`${period}-01T00:00:00Z`));
}

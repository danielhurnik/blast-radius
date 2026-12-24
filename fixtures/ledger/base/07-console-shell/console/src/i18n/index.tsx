import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import type { Locale } from "../api/types";
import cs from "./cs.json";
import en from "./en.json";

const STORAGE_KEY = "larkspur.locale";
const MESSAGES: Record<Locale, Record<string, string>> = { en, cs };

type Vars = Record<string, string | number>;
type I18n = {
  t: (key: string, vars?: Vars) => string;
  locale: Locale;
  setLocale: (locale: Locale) => void;
};

export function translate(locale: Locale, key: string, vars: Vars = {}): string {
  const message = MESSAGES[locale][key] ?? MESSAGES.en[key] ?? key;
  return message.replace(/\{(\w+)\}/g, (whole, name: string) =>
    name in vars ? String(vars[name]) : whole,
  );
}

function initialLocale(): Locale {
  const stored = localStorage.getItem(STORAGE_KEY);
  if (stored === "en" || stored === "cs") return stored;
  return navigator.language.startsWith("cs") ? "cs" : "en";
}

const I18nContext = createContext<I18n | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>(initialLocale);

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  const setLocale = useCallback((next: Locale) => {
    localStorage.setItem(STORAGE_KEY, next);
    setLocaleState(next);
  }, []);

  const value = useMemo<I18n>(
    () => ({ t: (key, vars) => translate(locale, key, vars), locale, setLocale }),
    [locale, setLocale],
  );
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18n {
  const value = useContext(I18nContext);
  if (!value) throw new Error("useI18n needs an I18nProvider above it");
  return value;
}

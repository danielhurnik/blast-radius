import type { HighlighterCore, ThemedToken, ThemeRegistration } from 'shiki/core';

/** Code in ink on paper. The two signal colours of the page mean something, so they are not spent on syntax. */
const INK_ON_PAPER: ThemeRegistration = {
  name: 'ink-on-paper',
  type: 'light',
  fg: '#101820',
  bg: '#ffffff',
  settings: [
    { settings: { foreground: '#101820' } },
    { scope: ['comment', 'string.quoted.docstring', 'punctuation.definition.comment'], settings: { foreground: '#4a5963' } },
    { scope: ['keyword', 'storage', 'entity.name.function', 'entity.name.type.class', 'entity.name.tag'], settings: { fontStyle: 'bold' } },
    { scope: ['keyword.operator'], settings: { fontStyle: '' } },
  ],
};

const LANGUAGES = {
  css: () => import('@shikijs/langs/css'),
  html: () => import('@shikijs/langs/html'),
  javascript: () => import('@shikijs/langs/javascript'),
  json: () => import('@shikijs/langs/json'),
  jsx: () => import('@shikijs/langs/jsx'),
  markdown: () => import('@shikijs/langs/markdown'),
  python: () => import('@shikijs/langs/python'),
  sql: () => import('@shikijs/langs/sql'),
  tsx: () => import('@shikijs/langs/tsx'),
  typescript: () => import('@shikijs/langs/typescript'),
  yaml: () => import('@shikijs/langs/yaml'),
};

let highlighter: Promise<HighlighterCore> | undefined;

/** Loaded with the first piece of code that somebody opens. */
async function start(): Promise<HighlighterCore> {
  const [{ createHighlighterCore }, { createJavaScriptRegexEngine }] = await Promise.all([
    import('shiki/core'),
    import('shiki/engine/javascript'),
  ]);
  return createHighlighterCore({ themes: [INK_ON_PAPER], langs: [], engine: createJavaScriptRegexEngine({ forgiving: true }) });
}

/** The tokens of each line, or `null` for a language that is not in the list. */
export async function highlight(code: string, language: string): Promise<ThemedToken[][] | null> {
  if (!(language in LANGUAGES)) return null;
  const name = language as keyof typeof LANGUAGES;
  const shiki = await (highlighter ??= start());
  await shiki.loadLanguage(LANGUAGES[name]);
  return shiki.codeToTokens(code, { lang: name, theme: 'ink-on-paper' }).tokens;
}

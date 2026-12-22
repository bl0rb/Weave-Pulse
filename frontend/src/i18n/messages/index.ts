import type { Locale } from '../config';
import { answers as deAnswers } from './de/answers';
import { benchmarks as deBenchmarks } from './de/benchmarks';
import { chrome as deChrome } from './de/chrome';
import { common as deCommon } from './de/common';
import { gaps as deGaps } from './de/gaps';
import { overview as deOverview } from './de/overview';
import { answers as enAnswers } from './en/answers';
import { benchmarks as enBenchmarks } from './en/benchmarks';
import { chrome as enChrome } from './en/chrome';
import { common as enCommon } from './en/common';
import { gaps as enGaps } from './en/gaps';
import { overview as enOverview } from './en/overview';

const catalogs = {
  de: {
    common: deCommon,
    chrome: deChrome,
    overview: deOverview,
    answers: deAnswers,
    benchmarks: deBenchmarks,
    gaps: deGaps,
  },
  en: {
    common: enCommon,
    chrome: enChrome,
    overview: enOverview,
    answers: enAnswers,
    benchmarks: enBenchmarks,
    gaps: enGaps,
  },
} satisfies Record<Locale, unknown>;

type Catalog = (typeof catalogs)['de'];
export type Namespace = keyof Catalog;
export type MessageKey = { [N in Namespace]: `${N}.${keyof Catalog[N] & string}` }[Namespace];
export type MessageVars = Record<string, string | number>;

function lookup(locale: Locale, key: string): string | undefined {
  const dot = key.indexOf('.');
  const table = (catalogs[locale] as Record<string, Record<string, string>>)[key.slice(0, dot)];
  const id = key.slice(dot + 1);
  return table && Object.hasOwn(table, id) ? table[id] : undefined;
}

export function hasMessage(key: string): key is MessageKey {
  return lookup('de', key) !== undefined;
}

export function translate(locale: Locale, key: MessageKey, vars?: MessageVars): string {
  let message = lookup(locale, key) ?? lookup('de', key) ?? key;
  if (message.includes('|') && typeof vars?.count === 'number') {
    const [one, other] = message.split('|');
    message = vars.count === 1 ? one : other;
  }
  return vars
    ? message.replace(/\{(\w+)\}/g, (match, name: string) => (name in vars ? String(vars[name]) : match))
    : message;
}

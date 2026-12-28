import type { Locale } from '@/i18n/config';
import type { GoldenSet, RunDetail } from '@/lib/pulse-types';
import { rankMetricKeys } from './model';

type Cell = string | number | boolean | null | undefined;

const BYTE_ORDER_MARK = '\uFEFF';
const FORMULA_START = /^[=+\-@\t\r]/;

export function goldenSetFile({ name, version, k_values, cases }: GoldenSet) {
  return {
    name,
    version,
    k_values,
    cases: cases.map(({ query_id, question, expected_outcome, expected_lineage_ids, required_facts, labels }) => ({
      query_id,
      question,
      expected_outcome,
      expected_lineage_ids,
      required_facts,
      labels,
    })),
  };
}

export function goldenSetFileName({ name, version }: Pick<GoldenSet, 'name' | 'version'>): string {
  return `${name}-v${version}.json`;
}

export function runFileName(run: Pick<RunDetail, 'golden_set' | 'version' | 'created_at'>, extension: string): string {
  const time = run.created_at.slice(0, 16).replace(/[:T]/g, '-');
  return `${run.golden_set}-v${run.version}-${time}.${extension}`;
}

export function toCsv(rows: Cell[][], locale: Locale): string {
  const [separator, decimal] = locale === 'de' ? [';', ','] : [',', '.'];
  const cell = (value: Cell): string => {
    if (value === null || value === undefined) return '';
    if (typeof value === 'number') return quoted(String(value).replace('.', decimal));
    const text = String(value);
    return quoted(FORMULA_START.test(text) ? `'${text}` : text);
  };
  const quoted = (text: string) =>
    text.includes(separator) || /["\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
  return `${BYTE_ORDER_MARK}${rows.map((row) => row.map(cell).join(separator)).join('\r\n')}\r\n`;
}

export function runCsv(run: Pick<RunDetail, 'results'>, locale: Locale): string {
  const measured = (name: 'chat' | 'search') =>
    rankMetricKeys(...run.results.map((result) => result.metrics?.[name])).map((key) => ({ name, key }));
  const scores = [...measured('chat'), ...measured('search')];
  const header = [
    'query_id',
    'status',
    'outcome',
    'outcome_matched',
    ...scores.map(({ name, key }) => `${name}_${key}`),
    'chat_latency_ms',
    'search_latency_ms',
    'answer_id',
    'error',
  ];
  const rows = run.results.map((result): Cell[] => [
    result.query_id,
    result.status,
    result.outcome,
    result.outcome_matched,
    ...scores.map(({ name, key }) => {
      const measurement = result.metrics?.[name];
      return measurement?.comparable ? (measurement[key] as number | undefined) : undefined;
    }),
    result.chat_latency_ms,
    result.search_latency_ms,
    result.answer_id,
    result.error,
  ]);
  return toCsv([header, ...rows], locale);
}

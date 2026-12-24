import type { ComparedCase, RunComparison, RunSummary, SourceChange } from '@/lib/pulse-types';

export const BENCHMARKS_PATH = '/benchmarks';
export const RUN_STATUSES = ['queued', 'running', 'completed', 'failed', 'cancelled'] as const;
export const CASE_STATUSES = ['regressed', 'incomplete', 'improved', 'unchanged'] as const;
export const MEASUREMENTS = ['chat', 'search'] as const;

export function runPath(runId: string): string {
  return `${BENCHMARKS_PATH}/laeufe/${encodeURIComponent(runId)}`;
}

export function comparePath(runId: string, baselineId?: string | null): string {
  const path = `${runPath(runId)}/vergleich`;
  return baselineId ? `${path}?baseline_id=${encodeURIComponent(baselineId)}` : path;
}

export function goldenSetPath(name: string, version: number): string {
  return `${BENCHMARKS_PATH}/fragensaetze/${encodeURIComponent(name)}/${version}`;
}

export function isActive(run: Pick<RunSummary, 'status'>): boolean {
  return run.status === 'queued' || run.status === 'running';
}

export function runDuration(run: Pick<RunSummary, 'started_at' | 'finished_at'>): number | null {
  return run.started_at && run.finished_at ? Date.parse(run.finished_at) - Date.parse(run.started_at) : null;
}

function metricOrder(key: string): number {
  const k = /^recall@(\d+)$/.exec(key);
  if (k) return Number(k[1]);
  return key === 'hit@1' ? 1000 : key === 'mrr' ? 1001 : 1002;
}

export function rankMetricKeys(...metrics: (Record<string, unknown> | null | undefined)[]): string[] {
  const keys = new Set(metrics.flatMap((entry) => Object.keys(entry ?? {})));
  return [...keys]
    .filter((key) => /^recall@\d+$/.test(key) || key === 'hit@1' || key === 'mrr')
    .sort((left, right) => metricOrder(left) - metricOrder(right));
}

export function metricLabel(key: string): string {
  return key === 'mrr' ? 'MRR' : key.charAt(0).toUpperCase() + key.slice(1);
}

export type ComparisonReason =
  | { id: 'noPairs' }
  | { id: 'incomplete'; count: number }
  | { id: 'coverage'; value: number; min: number };

export function comparisonReasons({ coverage, summary }: Pick<RunComparison, 'coverage' | 'summary'>): ComparisonReason[] {
  if (coverage.paired === 0) return [{ id: 'noPairs' }];
  const reasons: ComparisonReason[] = [];
  if (summary.incomplete > 0) reasons.push({ id: 'incomplete', count: summary.incomplete });
  if (coverage.value < coverage.min_coverage) {
    reasons.push({ id: 'coverage', value: coverage.value, min: coverage.min_coverage });
  }
  return reasons;
}

export type CaseFilter = (typeof CASE_STATUSES)[number] | 'sources' | 'outcome' | 'version';

export function matchesCaseFilter(entry: ComparedCase, filter: string | null): boolean {
  switch (filter) {
    case null:
      return true;
    case 'sources':
      return Object.keys(entry.sources_changed).length > 0;
    case 'outcome':
      return entry.outcome.baseline !== entry.outcome.candidate;
    case 'version':
      return entry.version_changes.bot_version?.changed === true;
    default:
      return entry.status === filter;
  }
}

export function sortComparedCases(cases: ComparedCase[]): ComparedCase[] {
  const order = (status: string) => {
    const index = (CASE_STATUSES as readonly string[]).indexOf(status);
    return index === -1 ? CASE_STATUSES.length : index;
  };
  return cases.toSorted((left, right) => order(left.status) - order(right.status));
}

export interface SourceRow {
  id: string;
  rank: number;
  state: 'added' | 'removed' | 'moved' | 'same';
  otherRank: number | null;
}

export function sourceRows(change: SourceChange): { baseline: SourceRow[]; candidate: SourceRow[] } {
  const rows = (ids: string[], others: string[], missing: 'added' | 'removed') =>
    ids.map((id, index): SourceRow => {
      const other = others.indexOf(id);
      return {
        id,
        rank: index + 1,
        state: other === -1 ? missing : other === index ? 'same' : 'moved',
        otherRank: other === -1 ? null : other + 1,
      };
    });
  return {
    baseline: rows(change.baseline, change.candidate, 'removed'),
    candidate: rows(change.candidate, change.baseline, 'added'),
  };
}

export interface CaseErrorPart {
  call: 'search' | 'chat' | null;
  code: string;
  status: string | null;
}

export function caseErrorParts(error: string | null): CaseErrorPart[] {
  return (error ?? '')
    .split(',')
    .filter(Boolean)
    .map((part) => {
      const [first, ...rest] = part.split(':');
      const call = first === 'search' || first === 'chat' ? first : null;
      const [code, status] = call ? rest : [first, ...rest];
      return { call, code: code || part, status: status ?? null };
    });
}

export type ParsedGoldenSet =
  | { ok: true; name: string; version: number; cases: number; body: object }
  | { ok: false; reason: 'json' | 'shape' };

export function parseGoldenSet(text: string): ParsedGoldenSet {
  let body: unknown;
  try {
    body = JSON.parse(text);
  } catch {
    return { ok: false, reason: 'json' };
  }
  if (typeof body !== 'object' || body === null) return { ok: false, reason: 'shape' };
  const { name, version, cases } = body as Record<string, unknown>;
  if (typeof name !== 'string' || !name || !Number.isInteger(version) || !Array.isArray(cases) || cases.length === 0) {
    return { ok: false, reason: 'shape' };
  }
  return { ok: true, name, version: version as number, cases: cases.length, body };
}

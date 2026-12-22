import type { AnalyticsSummary, DistributionCell, Granularity, MetricBlock, RateCell, TokenCell } from '@/lib/pulse-types';
import type { ChartPoint } from '@/components/ui/chart';
import type { Filters } from '@/lib/filters';
import { fillBuckets } from '@/lib/time-buckets';

export type Metric = { state: 'value'; value: number } | { state: 'empty' } | { state: 'suppressed' };

const EMPTY: Metric = { state: 'empty' };
const SUPPRESSED: Metric = { state: 'suppressed' };
const DAY_MS = 24 * 60 * 60 * 1000;
const MAX_CHART_DAYS: Record<Granularity, number> = { day: 184, week: 1100, month: Infinity };

export const GRANULARITIES: readonly Granularity[] = ['day', 'week', 'month'];

export function countMetric(value: number | null): Metric {
  return value === null ? SUPPRESSED : { state: 'value', value };
}

function cellMetric(cell: { n: number | null; suppressed?: boolean }, value: number | null): Metric {
  if (cell.suppressed) return SUPPRESSED;
  if (value !== null) return { state: 'value', value };
  return cell.n === 0 ? EMPTY : SUPPRESSED;
}

export const rateMetric = (cell: RateCell) => cellMetric(cell, cell.value);
export const quantileMetric = (cell: DistributionCell, quantile: 'median' | 'p95') => cellMetric(cell, cell[quantile]);
export const tokenMetric = (cell: TokenCell, kind: 'input_tokens' | 'output_tokens') => cellMetric(cell, cell[kind]);

export interface MetricSeries {
  id: string;
  metric: (block: MetricBlock) => Metric;
}

export function chartPoints(
  summary: AnalyticsSummary,
  granularity: Granularity,
  series: readonly MetricSeries[],
  valueWithoutAnswers: 0 | null = null,
): ChartPoint[] {
  const range = { from: summary.from ?? summary.as_of, to: summary.to ?? summary.as_of, asOf: summary.as_of };
  return fillBuckets(summary.buckets ?? [], granularity, range).map(({ start, bucket, future, partial }) => {
    const metrics = series.map(({ id, metric }) => ({ id, metric: bucket ? metric(bucket) : EMPTY }));
    const missing = bucket === null && !future ? valueWithoutAnswers : null;
    return {
      start,
      partial,
      values: Object.fromEntries(
        metrics.map(({ id, metric }) => [id, metric.state === 'value' ? metric.value : missing]),
      ),
      suppressed: metrics.filter(({ metric }) => metric.state === 'suppressed').map(({ id }) => id),
    };
  });
}

export function availableGranularities({ from, to }: Pick<Filters, 'from' | 'to'>): Granularity[] {
  const days = (Date.parse(to) - Date.parse(from)) / DAY_MS + 1;
  return GRANULARITIES.filter((granularity) => days <= MAX_CHART_DAYS[granularity]);
}

export function sortGroups<T extends MetricBlock & { value: string }>(groups: readonly T[]): T[] {
  return [...groups].sort(
    (a, b) => (b.requests ?? -1) - (a.requests ?? -1) || a.value.localeCompare(b.value),
  );
}

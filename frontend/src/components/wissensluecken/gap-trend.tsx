'use client';

import { TimeSeriesChart } from '@/components/ui/chart';
import { EmptyState, ErrorState, LoadingState } from '@/components/ui/states';
import { useI18n } from '@/i18n/provider';
import type { AnalyticsSummary, Granularity } from '@/lib/pulse-types';
import { fillBuckets } from '@/lib/time-buckets';
import type { Resource } from '@/lib/use-resource';
import { GAP_KINDS, gapCell } from './gap-data';

export function GapTrend({
  label,
  summary,
  granularity,
  range,
}: {
  label: string;
  summary: Resource<AnalyticsSummary>;
  granularity: Granularity;
  range: { from: string; to: string };
}) {
  const { t, formatNumber } = useI18n();
  if (summary.error) return <ErrorState error={summary.error} onRetry={summary.reload} />;
  if (summary.loading || !summary.data) return <LoadingState />;

  const { buckets, as_of: asOf } = summary.data;
  if (!buckets?.length) return <EmptyState title={t('common.chart.noData')} />;

  const points = fillBuckets(buckets, granularity, { ...range, asOf }).map(({ start, bucket, future, partial }) => {
    const cells = GAP_KINDS.map((kind) => ({ kind, cell: bucket ? gapCell(bucket, kind) : null }));
    return {
      start,
      partial,
      values: Object.fromEntries(cells.map(({ kind, cell }) => [kind, cell ? cell.count : future ? null : 0])),
      suppressed: cells.filter(({ cell }) => cell?.suppressed).map(({ kind }) => kind),
    };
  });
  const [noContext, clarify, negative] = GAP_KINDS.map((id) => ({ id, label: t(`gaps.kind.${id}`) }));
  return (
    <TimeSeriesChart
      label={label}
      kind="bar"
      integer
      series={[noContext, clarify, negative]}
      points={points}
      granularity={granularity}
      formatValue={(value) => formatNumber(value)}
    />
  );
}

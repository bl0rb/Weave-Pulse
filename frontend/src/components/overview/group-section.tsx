'use client';

import { DataTable, type Column } from '@/components/ui/data-table';
import { SelectFilter } from '@/components/ui/filter-bar';
import { Panel } from '@/components/ui/page';
import { EmptyState } from '@/components/ui/states';
import { Term } from '@/components/ui/term';
import { useI18n } from '@/i18n/provider';
import { collectionLabel } from '@/lib/collections';
import type { AnalyticsSummary, GroupBy, MetricGroup, RateCell } from '@/lib/pulse-types';
import { MetricCell, type FormatMetric } from './metric-value';
import { countMetric, quantileMetric, rateMetric, sortGroups, tokenMetric, type Metric } from './metrics';

export function GroupSection({
  summary,
  groupBy,
  options,
  collectionFiltered,
  metadataKey,
  onGroupByChange,
}: {
  summary: AnalyticsSummary;
  groupBy: GroupBy;
  options: readonly GroupBy[];
  collectionFiltered: boolean;
  metadataKey: string | null;
  onGroupByChange: (groupBy: GroupBy) => void;
}) {
  const { t, formatNumber, formatPercent, formatDuration } = useI18n();
  const count: FormatMetric = (value) => formatNumber(value);
  const percent: FormatMetric = (value) => formatPercent(value);
  const groupLabel = (value: GroupBy, key: string | null) =>
    value === 'metadata' ? t('overview.groups.metadata', { key: key ?? '' }) : t(`overview.groups.${value}`);

  const figure = (
    key: string,
    header: string,
    hint: string,
    metric: (row: MetricGroup) => Metric,
    format: FormatMetric,
    sample?: (row: MetricGroup) => number | null,
  ): Column<MetricGroup> => ({
    key,
    header: <Term hint={hint}>{header}</Term>,
    numeric: true,
    render: (row) => <MetricCell metric={metric(row)} format={format} n={sample?.(row)} />,
  });
  const rate = (key: string, header: string, hint: string, cell: (row: MetricGroup) => RateCell) =>
    figure(key, header, hint, (row) => rateMetric(cell(row)), percent, (row) => cell(row).n);

  const columns: Column<MetricGroup>[] = [
    {
      key: 'value',
      header: groupLabel(summary.group_by ?? groupBy, summary.filters.metadata_key),
      className: 'min-w-40 font-semibold',
      render: (row) => (summary.group_by === 'collection' ? collectionLabel(row.value, t) : row.value),
    },
    figure('requests', t('overview.kpi.requests'), t('common.hint.requests'), (row) => countMetric(row.requests), count),
    rate('clarify', t('overview.kpi.clarify'), t('common.hint.clarify'), (row) => row.clarify_rate),
    rate('noContext', t('overview.kpi.noContext'), t('common.hint.noContext'), (row) => row.no_context_rate),
    rate('citation', t('overview.kpi.citation'), t('common.hint.citation'), (row) => row.citation_rate),
    rate('positive', t('overview.kpi.positive'), t('common.hint.positive'), (row) => row.positive_feedback_rate),
    rate('coverage', t('overview.kpi.coverage'), t('common.hint.feedbackCoverage'), (row) => row.feedback_coverage),
    figure('p50', t('overview.latencyP50'), t('common.hint.median'), (row) => quantileMetric(row.latency_ms, 'median'), formatDuration),
    figure('p95', t('overview.latencyP95'), t('common.hint.p95'), (row) => quantileMetric(row.latency_ms, 'p95'), formatDuration),
    figure('ttft', t('overview.ttftP50'), t('common.hint.ttft'), (row) => quantileMetric(row.ttft_ms, 'median'), formatDuration),
    figure('input', t('overview.groups.input'), t('common.hint.inputTokens'), (row) => tokenMetric(row.tokens, 'input_tokens'), count),
    figure('output', t('overview.groups.output'), t('common.hint.outputTokens'), (row) => tokenMetric(row.tokens, 'output_tokens'), count),
  ];

  const hints = [
    summary.group_by !== null && summary.group_by !== 'bot' && t('overview.groups.multiHint'),
    collectionFiltered && t('overview.groups.collectionHint'),
    !metadataKey && t('overview.groups.metadataHint'),
  ].filter(Boolean);

  return (
    <Panel
      title={t('overview.groups')}
      hint={hints.join(' ') || undefined}
      actions={
        <SelectFilter
          label={t('overview.groups.by')}
          value={groupBy}
          anyLabel={null}
          options={options.map((value) => ({ value, label: groupLabel(value, metadataKey) }))}
          onChange={(value) => onGroupByChange(value as GroupBy)}
        />
      }
    >
      <DataTable
        caption={t('overview.groups')}
        columns={columns}
        rows={sortGroups(summary.groups ?? [])}
        rowKey={(row) => row.value}
        empty={<EmptyState title={t('overview.groups.empty')} />}
      />
    </Panel>
  );
}

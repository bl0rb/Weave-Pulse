'use client';

import type { ComponentProps } from 'react';
import { EyeOff } from 'lucide-react';
import { TimeSeriesChart } from '@/components/ui/chart';
import { Panel } from '@/components/ui/page';
import { EmptyState } from '@/components/ui/states';
import { useI18n } from '@/i18n/provider';
import type { AnalyticsSummary, Granularity } from '@/lib/pulse-types';
import {
  chartPoints,
  countMetric,
  quantileMetric,
  rateMetric,
  tokenMetric,
  type MetricSeries,
} from './metrics';

type LabelledSeries = MetricSeries & { label: string };
type TrendSeries =
  | readonly [LabelledSeries]
  | readonly [LabelledSeries, LabelledSeries]
  | readonly [LabelledSeries, LabelledSeries, LabelledSeries];

function TrendPanel({
  title,
  hint,
  summary,
  granularity,
  series,
  valueWithoutAnswers,
  ...chart
}: {
  title: string;
  hint?: string;
  summary: AnalyticsSummary;
  granularity: Granularity;
  series: TrendSeries;
  valueWithoutAnswers?: 0;
} & Pick<ComponentProps<typeof TimeSeriesChart>, 'kind' | 'formatValue' | 'formatAxis' | 'maximum' | 'integer'>) {
  const { t } = useI18n();
  const per = t(`overview.per.${granularity}`);
  const points = chartPoints(summary, granularity, series, valueWithoutAnswers);
  const states = (summary.buckets ?? []).flatMap((bucket) => series.map(({ metric }) => metric(bucket).state));
  return (
    <Panel title={title} hint={hint ? `${hint} ${per}` : per}>
      {states.includes('suppressed') && !states.includes('value') ? (
        <EmptyState icon={EyeOff} title={t('common.suppressed')}>
          {t('overview.suppressed.chart')}
        </EmptyState>
      ) : (
        <TimeSeriesChart label={title} series={series} points={points} granularity={granularity} {...chart} />
      )}
    </Panel>
  );
}

export function TrendSection({ summary, granularity }: { summary: AnalyticsSummary; granularity: Granularity }) {
  const { t, formatNumber, formatPercent, formatDuration } = useI18n();
  const percent = (value: number) => formatPercent(value);
  const shared = { summary, granularity };

  return (
    <div className="grid grid-cols-1 gap-[var(--portal-gap)] xl:grid-cols-2">
      <div className="grid grid-cols-1 xl:col-span-2">
        <TrendPanel
          {...shared}
          title={t('overview.chart.requests')}
          kind="bar"
          integer
          formatValue={(value) => formatNumber(value)}
          valueWithoutAnswers={0}
          series={[
            { id: 'requests', label: t('overview.kpi.requests'), metric: (block) => countMetric(block.requests) },
          ]}
        />
      </div>
      <TrendPanel
        {...shared}
        title={t('overview.chart.behaviour')}
        hint={t('overview.chart.behaviourHint')}
        maximum={1}
        formatValue={percent}
        series={[
          { id: 'clarify', label: t('overview.kpi.clarify'), metric: (block) => rateMetric(block.clarify_rate) },
          { id: 'noContext', label: t('overview.kpi.noContext'), metric: (block) => rateMetric(block.no_context_rate) },
          { id: 'citation', label: t('overview.kpi.citation'), metric: (block) => rateMetric(block.citation_rate) },
        ]}
      />
      <TrendPanel
        {...shared}
        title={t('overview.chart.feedback')}
        hint={t('overview.chart.feedbackHint')}
        maximum={1}
        formatValue={percent}
        series={[
          {
            id: 'positive',
            label: t('overview.kpi.positive'),
            metric: (block) => rateMetric(block.positive_feedback_rate),
          },
          { id: 'coverage', label: t('overview.kpi.coverage'), metric: (block) => rateMetric(block.feedback_coverage) },
        ]}
      />
      <TrendPanel
        {...shared}
        title={t('overview.chart.latency')}
        hint={t('overview.chart.latencyHint')}
        formatValue={formatDuration}
        series={[
          {
            id: 'latencyP50',
            label: t('overview.latencyP50'),
            metric: (block) => quantileMetric(block.latency_ms, 'median'),
          },
          {
            id: 'latencyP95',
            label: t('overview.latencyP95'),
            metric: (block) => quantileMetric(block.latency_ms, 'p95'),
          },
          { id: 'ttftP50', label: t('overview.ttftP50'), metric: (block) => quantileMetric(block.ttft_ms, 'median') },
        ]}
      />
      <TrendPanel
        {...shared}
        title={t('overview.chart.tokens')}
        hint={t('overview.chart.tokensHint')}
        kind="bar"
        integer
        formatValue={(value) => formatNumber(value)}
        formatAxis={(value) => formatNumber(value, { notation: 'compact', maximumFractionDigits: 1 })}
        series={[
          { id: 'input', label: t('overview.kpi.input'), metric: (block) => tokenMetric(block.tokens, 'input_tokens') },
          {
            id: 'output',
            label: t('overview.kpi.output'),
            metric: (block) => tokenMetric(block.tokens, 'output_tokens'),
          },
        ]}
      />
    </div>
  );
}

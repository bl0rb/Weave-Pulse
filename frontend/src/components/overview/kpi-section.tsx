'use client';

import { useI18n } from '@/i18n/provider';
import type { AnalyticsSummary } from '@/lib/pulse-types';
import { MetricCard } from './metric-value';
import { countMetric, quantileMetric, rateMetric, tokenMetric } from './metrics';

export function KpiSection({ summary }: { summary: AnalyticsSummary | undefined }) {
  const { t, formatNumber, formatPercent, formatDuration } = useI18n();
  const count = (value: number | null | undefined) => formatNumber(value);
  const percent = (value: number) => formatPercent(value);

  return (
    <div
      className="grid grid-cols-2 gap-[var(--portal-gap)] lg:grid-cols-3 xl:grid-cols-5"
      role="group"
      aria-label={t('overview.kpis')}
    >
      <MetricCard
        label={t('overview.kpi.requests')}
        hint={t('common.hint.requests')}
        figures={summary ? [{ metric: countMetric(summary.requests) }] : null}
        format={count}
        basis={summary && summary.completed !== null && t('overview.basis.requests', { n: count(summary.completed) })}
      />
      <MetricCard
        label={t('overview.kpi.clarify')}
        hint={t('common.hint.clarify')}
        figures={summary ? [{ metric: rateMetric(summary.clarify_rate) }] : null}
        format={percent}
        basis={t('overview.basis.completed', { n: count(summary?.clarify_rate.n) })}
      />
      <MetricCard
        label={t('overview.kpi.noContext')}
        hint={t('common.hint.noContext')}
        figures={summary ? [{ metric: rateMetric(summary.no_context_rate) }] : null}
        format={percent}
        basis={t('overview.basis.completed', { n: count(summary?.no_context_rate.n) })}
      />
      <MetricCard
        label={t('overview.kpi.citation')}
        hint={t('common.hint.citation')}
        figures={summary ? [{ metric: rateMetric(summary.citation_rate) }] : null}
        format={percent}
        basis={t('overview.basis.citation', { n: count(summary?.citation_rate.n) })}
      />
      <MetricCard
        label={t('overview.kpi.positive')}
        hint={t('common.hint.positive')}
        figures={summary ? [{ metric: rateMetric(summary.positive_feedback_rate) }] : null}
        format={percent}
        basis={t('overview.basis.ratings', { n: count(summary?.positive_feedback_rate.n) })}
      />
      <MetricCard
        label={t('overview.kpi.coverage')}
        hint={t('common.hint.feedbackCoverage')}
        figures={summary ? [{ metric: rateMetric(summary.feedback_coverage) }] : null}
        format={percent}
        basis={t('overview.basis.ratable', { n: count(summary?.feedback_coverage.n) })}
      />
      <MetricCard
        label={t('overview.kpi.latency')}
        hint={`${t('common.hint.latency')} ${t('common.hint.quantiles')}`}
        figures={
          summary
            ? [
                { label: t('overview.kpi.p50'), metric: quantileMetric(summary.latency_ms, 'median') },
                { label: t('overview.kpi.p95'), metric: quantileMetric(summary.latency_ms, 'p95') },
              ]
            : null
        }
        format={formatDuration}
        basis={t('overview.basis.measured', { n: count(summary?.latency_ms.n) })}
      />
      <MetricCard
        label={t('overview.kpi.ttft')}
        hint={`${t('common.hint.ttft')} ${t('common.hint.quantiles')}`}
        figures={
          summary
            ? [
                { label: t('overview.kpi.p50'), metric: quantileMetric(summary.ttft_ms, 'median') },
                { label: t('overview.kpi.p95'), metric: quantileMetric(summary.ttft_ms, 'p95') },
              ]
            : null
        }
        format={formatDuration}
        basis={t('overview.basis.measured', { n: count(summary?.ttft_ms.n) })}
      />
      <MetricCard
        label={t('overview.kpi.tokens')}
        hint={t('common.hint.tokens')}
        className="col-span-2 lg:col-span-1 xl:col-span-2"
        figures={
          summary
            ? [
                { label: t('overview.kpi.input'), metric: tokenMetric(summary.tokens, 'input_tokens') },
                { label: t('overview.kpi.output'), metric: tokenMetric(summary.tokens, 'output_tokens') },
              ]
            : null
        }
        format={count}
        basis={t('overview.basis.usage', { n: count(summary?.tokens.n) })}
      />
    </div>
  );
}

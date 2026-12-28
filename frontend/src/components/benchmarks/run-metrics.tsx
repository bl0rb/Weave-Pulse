'use client';

import type { ReactNode } from 'react';
import { DataTable, type Column } from '@/components/ui/data-table';
import { KpiCard, KpiGrid } from '@/components/ui/kpi-card';
import { Panel } from '@/components/ui/page';
import { Term } from '@/components/ui/term';
import { useI18n } from '@/i18n/provider';
import { NO_VALUE } from '@/lib/format';
import type { MeanCell, RunMetrics } from '@/lib/pulse-types';
import { MEASUREMENTS, rankMetricKeys } from './model';
import { MetricTerm, formatScore, measurementLabel } from './shared';

export function Metrics({ metrics }: { metrics: RunMetrics }) {
  const { t, ...format } = useI18n();
  const { formatDuration, formatNumber, formatPercent } = format;
  const chatLatency = metrics.latency_ms.chat;
  const sample = (n: number | null) => t('common.kpi.sample', { n: formatNumber(n) });
  const measured = (value: string, empty: boolean, hint: string) => ({
    value: empty ? NO_VALUE : value,
    hint: empty ? t('benchmarks.notMeasured') : hint,
  });

  type Row = { key: string; label: ReactNode; cell: (name: (typeof MEASUREMENTS)[number]) => string };
  const rows: Row[] = [
    ...rankMetricKeys(metrics.chat, metrics.search).map((key) => ({
      key,
      label: <MetricTerm metric={key} />,
      cell: (name: (typeof MEASUREMENTS)[number]) => {
        const cell = metrics[name][key] as MeanCell | undefined;
        return cell && cell.value !== null ? `${formatScore(format, key, cell.value)} (${sample(cell.n)})` : NO_VALUE;
      },
    })),
    {
      key: 'comparable',
      label: <Term hint={t('common.hint.comparableCases')}>{t('benchmarks.metrics.comparableCases')}</Term>,
      cell: (name) => formatNumber(metrics[name].comparable_cases),
    },
    {
      key: 'median',
      label: <Term hint={t('common.hint.median')}>{t('benchmarks.metrics.latency.median')}</Term>,
      cell: (name) => formatDuration(metrics.latency_ms[name].median),
    },
    {
      key: 'p95',
      label: <Term hint={t('common.hint.p95')}>{t('benchmarks.metrics.latency.p95')}</Term>,
      cell: (name) => formatDuration(metrics.latency_ms[name].p95),
    },
  ];
  const columns: Column<Row>[] = [
    { key: 'metric', header: t('benchmarks.metrics.metric'), render: (row) => row.label },
    ...MEASUREMENTS.map((name) => ({
      key: name,
      header: measurementLabel(t, name),
      numeric: true,
      render: (row: Row) => row.cell(name),
    })),
  ];

  return (
    <>
      <KpiGrid label={t('benchmarks.metrics.title')}>
        <KpiCard
          label={<Term hint={t('common.hint.measuredCases')}>{t('benchmarks.metrics.cases')}</Term>}
          value={t('benchmarks.compare.pairedValue', {
            paired: formatNumber(metrics.completed),
            cases: formatNumber(metrics.cases),
          })}
          hint={t('benchmarks.metrics.casesHint', { errors: formatNumber(metrics.errors) })}
        />
        <KpiCard label={<Term hint={t('common.hint.runCoverage')}>{t('benchmarks.metrics.coverage')}</Term>} value={formatPercent(metrics.coverage)} />
        <KpiCard
          label={<Term hint={t('common.hint.outcomeAccuracy')}>{t('benchmarks.metrics.outcomeAccuracy')}</Term>}
          {...measured(
            formatPercent(metrics.outcome_accuracy.value),
            metrics.outcome_accuracy.value === null,
            sample(metrics.outcome_accuracy.n),
          )}
        />
        <KpiCard
          label={<Term hint={t('common.hint.median')}>{t('benchmarks.metrics.chatLatency')}</Term>}
          {...measured(
            formatDuration(chatLatency.median),
            chatLatency.median === null,
            t('benchmarks.metrics.p95', { value: formatDuration(chatLatency.p95) }),
          )}
        />
      </KpiGrid>
      <Panel title={t('benchmarks.metrics.rankTitle')} hint={t('benchmarks.metrics.rankHint')}>
        <DataTable
          caption={t('benchmarks.metrics.rankTitle')}
          columns={columns}
          rows={rows}
          rowKey={(row) => row.key}
        />
      </Panel>
    </>
  );
}

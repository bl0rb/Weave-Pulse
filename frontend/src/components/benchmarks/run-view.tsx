'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { Ban, GitCompareArrows } from 'lucide-react';
import { BackLink } from '@/components/back-link';
import { Badge, StateBadge } from '@/components/ui/badge';
import { Button, buttonVariants } from '@/components/ui/button';
import { DataTable, type Column } from '@/components/ui/data-table';
import { ConfirmDialog } from '@/components/ui/dialog';
import { KpiCard, KpiGrid } from '@/components/ui/kpi-card';
import { Facts, Page, Panel } from '@/components/ui/page';
import { EmptyState, ErrorState, LoadingState, Notice } from '@/components/ui/states';
import { useI18n } from '@/i18n/provider';
import { NO_VALUE } from '@/lib/format';
import { pulse } from '@/lib/pulse-browser';
import { PulseApiError } from '@/lib/pulse-error';
import type { MeanCell, RunDetail, RunMetrics } from '@/lib/pulse-types';
import { useSession } from '@/lib/session-context';
import { useResource } from '@/lib/use-resource';
import { ComparisonSummary } from './comparison-summary';
import {
  BENCHMARKS_PATH,
  comparePath,
  goldenSetPath,
  isActive,
  MEASUREMENTS,
  metricLabel,
  rankMetricKeys,
  runDuration,
  runPath,
} from './model';
import { RunResults } from './run-results';
import { formatScore, measurementLabel, messageOr, versionLabel } from './shared';

const POLL_MS = 3000;
const POLL_MS_PER_CASE = 20;
const POLL_MS_AFTER_ERROR = 15_000;

export function RunView({ runId }: { runId: string }) {
  const { t } = useI18n();
  const [cancelling, setCancelling] = useState(false);
  const { data: run, error, loading, reload } = useResource(runId, (signal) => pulse.getRun(runId, signal));
  const missing = error instanceof PulseApiError && error.status === 404;
  const active = run !== undefined && isActive(run) && !missing;
  const pollDelay = error ? POLL_MS_AFTER_ERROR : Math.max(POLL_MS, (run?.progress.cases ?? 0) * POLL_MS_PER_CASE);

  useEffect(() => {
    if (!active || loading) return;
    const timer = setTimeout(reload, pollDelay);
    return () => clearTimeout(timer);
  }, [active, loading, pollDelay, reload]);

  const metrics = run?.metrics && 'coverage' in run.metrics ? run.metrics : null;

  if (missing || !run) {
    return (
      <Page title={t('benchmarks.runs.title')}>
        <BackLink fallbackHref={BENCHMARKS_PATH} fallbackLabel={t('benchmarks.back')} />
        <Panel>
          {missing ? (
            <EmptyState title={t('common.error.run_not_found')}>{t('benchmarks.run.notFound')}</EmptyState>
          ) : error ? (
            <ErrorState error={error} onRetry={reload} />
          ) : (
            <LoadingState />
          )}
        </Panel>
      </Page>
    );
  }

  return (
    <Page
      title={t('benchmarks.setVersion', { name: run.golden_set, version: run.version })}
      actions={
        <>
          {active && (
            <Button
              type="button"
              variant="outline"
              disabled={run.cancel_requested}
              onClick={() => setCancelling(true)}
            >
              <Ban size={16} aria-hidden="true" />
              {t(run.cancel_requested ? 'benchmarks.run.cancelRequested' : 'benchmarks.run.cancel')}
            </Button>
          )}
          {run.status === 'completed' && (
            <Link className={buttonVariants()} href={comparePath(run.run_id, run.baseline_id)}>
              <GitCompareArrows size={16} aria-hidden="true" />
              {t('benchmarks.run.compare')}
            </Link>
          )}
        </>
      }
    >
      <BackLink fallbackHref={BENCHMARKS_PATH} fallbackLabel={t('benchmarks.back')} />
      {error ? <ErrorState error={error} onRetry={reload} /> : null}
      {run.status === 'failed' && (
        <Notice tone="error">
          {t('benchmarks.run.failed', {
            reason: run.error ? messageOr(t, `benchmarks.runError.${run.error}`, run.error) : t('common.unknown'),
          })}
        </Notice>
      )}
      <RunFacts run={run} />
      {(run.comparison || run.result) && (
        <Panel
          title={t('benchmarks.compare.resultTitle')}
          actions={
            run.comparison &&
            run.baseline_id && (
              <Link className="portal-inline-link" href={comparePath(run.run_id, run.baseline_id)}>
                {t('benchmarks.compare.open')}
              </Link>
            )
          }
        >
          {run.comparison ? (
            <ComparisonSummary comparison={run.comparison} />
          ) : (
            <Notice>{t('benchmarks.compare.reason.baselineGone')}</Notice>
          )}
        </Panel>
      )}
      {metrics ? (
        <Metrics metrics={metrics} />
      ) : (
        <Panel title={t('benchmarks.metrics.title')}>
          <Notice>{t(active ? 'benchmarks.metrics.pending' : 'benchmarks.metrics.none')}</Notice>
        </Panel>
      )}
      {run.versions && Object.keys(run.versions).length > 0 && <Versions versions={run.versions} />}
      <RunResults results={run.results} installationId={run.installation_id} />
      {cancelling && (
        <ConfirmDialog
          danger
          title={t('benchmarks.run.cancelTitle')}
          confirmLabel={t('benchmarks.run.cancel')}
          onClose={() => setCancelling(false)}
          onConfirm={async () => {
            try {
              await pulse.cancelRun(run.run_id);
              setCancelling(false);
            } finally {
              reload();
            }
          }}
        >
          {t('benchmarks.run.cancelText')}
        </ConfirmDialog>
      )}
    </Page>
  );
}

function RunFacts({ run }: { run: RunDetail }) {
  const { t, formatDateTime, formatDuration, formatNumber, formatPercent } = useI18n();
  const { can } = useSession();
  const setLabel = t('benchmarks.setVersion', { name: run.golden_set, version: run.version });
  return (
    <Panel>
      <Facts
        items={[
          {
            key: 'status',
            label: t('benchmarks.run.status'),
            value: <StateBadge kind="runStatus" value={run.status} />,
          },
          {
            key: 'progress',
            label: t('benchmarks.run.progress'),
            value: t('benchmarks.run.progressValue', {
              measured: formatNumber(run.progress.measured),
              cases: formatNumber(run.progress.cases),
            }),
          },
          { key: 'bot', label: t('benchmarks.run.bot'), value: run.bot_id },
          { key: 'installation', label: t('benchmarks.run.installation'), value: run.installation_id },
          {
            key: 'set',
            label: t('benchmarks.run.set'),
            value: can('quality:admin') ? (
              <Link className="pulse-table-link" href={goldenSetPath(run.golden_set, run.version)}>
                {setLabel}
              </Link>
            ) : (
              setLabel
            ),
          },
          {
            key: 'baseline',
            label: t('benchmarks.run.baseline'),
            value: run.baseline_id ? (
              <Link className="pulse-table-link" href={runPath(run.baseline_id)} title={run.baseline_id}>
                {run.baseline_id.slice(0, 8)}
              </Link>
            ) : (
              t(run.comparison ? 'benchmarks.run.baselineDeleted' : 'benchmarks.run.noBaseline')
            ),
          },
          {
            key: 'coverage',
            label: t('benchmarks.run.minCoverage'),
            value: formatPercent(run.config.min_coverage),
          },
          { key: 'created', label: t('benchmarks.run.created'), value: formatDateTime(run.created_at) },
          { key: 'started', label: t('benchmarks.run.started'), value: formatDateTime(run.started_at) },
          { key: 'finished', label: t('benchmarks.run.finished'), value: formatDateTime(run.finished_at) },
          { key: 'duration', label: t('benchmarks.run.duration'), value: formatDuration(runDuration(run)) },
          { key: 'id', label: t('benchmarks.run.id'), value: <code className="text-xs">{run.run_id}</code> },
        ]}
      />
    </Panel>
  );
}

function Metrics({ metrics }: { metrics: RunMetrics }) {
  const { t, ...format } = useI18n();
  const { formatDuration, formatNumber, formatPercent } = format;
  const chatLatency = metrics.latency_ms.chat;
  const sample = (n: number | null) => t('common.kpi.sample', { n: formatNumber(n) });
  const measured = (value: string, empty: boolean, hint: string) => ({
    value: empty ? NO_VALUE : value,
    hint: empty ? t('benchmarks.notMeasured') : hint,
  });

  type Row = { key: string; label: string; cell: (name: (typeof MEASUREMENTS)[number]) => string };
  const rows: Row[] = [
    ...rankMetricKeys(metrics.chat, metrics.search).map((key) => ({
      key,
      label: metricLabel(key),
      cell: (name: (typeof MEASUREMENTS)[number]) => {
        const cell = metrics[name][key] as MeanCell | undefined;
        return cell && cell.value !== null ? `${formatScore(format, key, cell.value)} (${sample(cell.n)})` : NO_VALUE;
      },
    })),
    {
      key: 'comparable',
      label: t('benchmarks.metrics.comparableCases'),
      cell: (name) => formatNumber(metrics[name].comparable_cases),
    },
    {
      key: 'median',
      label: t('benchmarks.metrics.latency.median'),
      cell: (name) => formatDuration(metrics.latency_ms[name].median),
    },
    {
      key: 'p95',
      label: t('benchmarks.metrics.latency.p95'),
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
          label={t('benchmarks.metrics.cases')}
          value={t('benchmarks.compare.pairedValue', {
            paired: formatNumber(metrics.completed),
            cases: formatNumber(metrics.cases),
          })}
          hint={t('benchmarks.metrics.casesHint', { errors: formatNumber(metrics.errors) })}
        />
        <KpiCard label={t('benchmarks.metrics.coverage')} value={formatPercent(metrics.coverage)} />
        <KpiCard
          label={t('benchmarks.metrics.outcomeAccuracy')}
          {...measured(
            formatPercent(metrics.outcome_accuracy.value),
            metrics.outcome_accuracy.value === null,
            sample(metrics.outcome_accuracy.n),
          )}
        />
        <KpiCard
          label={t('benchmarks.metrics.chatLatency')}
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

function Versions({ versions }: { versions: NonNullable<RunDetail['versions']> }) {
  const { t } = useI18n();
  return (
    <Panel title={t('benchmarks.versions.title')} hint={t('benchmarks.versions.hint')}>
      <Facts
        items={Object.entries(versions).map(([key, values]) => ({
          key,
          label: versionLabel(t, key),
          value: (
            <span className="flex flex-wrap items-center gap-2">
              {values.join(', ')}
              {values.length > 1 && <Badge tone="warning">{t('benchmarks.versions.mixed')}</Badge>}
            </span>
          ),
        }))}
      />
    </Panel>
  );
}

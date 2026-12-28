'use client';

import type { ReactNode } from 'react';
import { BackLink } from '@/components/back-link';
import { CursorPagination, DataTable, type Column } from '@/components/ui/data-table';
import { SelectFilter } from '@/components/ui/filter-bar';
import { Page, Panel } from '@/components/ui/page';
import { EmptyState, ErrorState, LoadingState, Notice } from '@/components/ui/states';
import { Term } from '@/components/ui/term';
import { useI18n } from '@/i18n/provider';
import { pulse } from '@/lib/pulse-browser';
import type { MetricDelta, RunComparison, RunDetail } from '@/lib/pulse-types';
import { useResource } from '@/lib/use-resource';
import { useUrlParams } from '@/lib/use-url-params';
import { CompareCases } from './compare-cases';
import { ComparisonSummary } from './comparison-summary';
import { MEASUREMENTS, rankMetricKeys, runPath } from './model';
import { Delta, MetricTerm, formatScore, measurementLabel, messageOr, runLabel } from './shared';
import { useLocalPages } from './use-local-pages';

export function CompareView({ runId }: { runId: string }) {
  const { t } = useI18n();
  const { data: run, error, reload } = useResource(runId, (signal) => pulse.getRun(runId, signal));
  return (
    <Page
      title={
        run
          ? t('benchmarks.compare.title', { name: run.golden_set, version: run.version })
          : t('benchmarks.run.compare')
      }
    >
      <BackLink fallbackHref={runPath(runId)} fallbackLabel={t('benchmarks.backToRun')} />
      {error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : !run ? (
        <Panel>
          <LoadingState />
        </Panel>
      ) : run.status !== 'completed' ? (
        <Notice>{t('benchmarks.compare.notCompleted')}</Notice>
      ) : (
        <Comparison run={run} />
      )}
    </Page>
  );
}

function Comparison({ run }: { run: RunDetail }) {
  const { t, ...format } = useI18n();
  const params = useUrlParams();
  const baselineId = params.get('baseline_id') ?? run.baseline_id;
  const candidates = useResource(run.run_id, (signal) =>
    pulse.listRuns(
      { installation_id: run.installation_id, golden_set: run.golden_set, status: 'completed', limit: 50 },
      signal,
    ),
  );
  const comparison = useResource(baselineId ? `${run.run_id}:${baselineId}` : null, (signal) =>
    pulse.compareRun(run.run_id, baselineId ?? undefined, signal),
  );
  const options = (candidates.data?.items ?? [])
    .filter((candidate) => candidate.run_id !== run.run_id)
    .map((candidate) => ({ value: candidate.run_id, label: runLabel(format, candidate) }));
  const data = comparison.data?.baseline_id === baselineId ? comparison.data : undefined;

  return (
    <>
      <section className="portal-panel px-5 py-4" aria-label={t('common.filters.label')}>
        <div className="max-w-xl">
          <SelectFilter
            label={t('benchmarks.compare.baseline')}
            value={baselineId}
            options={options}
            anyLabel={baselineId ? null : t('benchmarks.compare.choose')}
            onChange={(value) => params.set('baseline_id', value)}
          />
        </div>
      </section>
      {candidates.error ? <ErrorState error={candidates.error} onRetry={candidates.reload} /> : null}
      {!baselineId && !candidates.loading && (
        <Notice>
          {t(options.length > 0 ? 'benchmarks.compare.chooseText' : 'benchmarks.compare.noCandidates')}
        </Notice>
      )}
      {comparison.error ? (
        <ErrorState error={comparison.error} onRetry={comparison.reload} />
      ) : data ? (
        <ComparisonDetails key={data.baseline_id} comparison={data} />
      ) : baselineId ? (
        <Panel>
          <LoadingState />
        </Panel>
      ) : null}
    </>
  );
}

function ComparisonDetails({ comparison }: { comparison: RunComparison }) {
  const { t } = useI18n();
  return (
    <>
      <Panel title={t('benchmarks.compare.resultTitle')}>
        <ComparisonSummary comparison={comparison} />
      </Panel>
      <MetricDeltaTable comparison={comparison} />
      <CompareCases cases={comparison.cases} />
      {comparison.groups.length > 0 && <GroupTable groups={comparison.groups} />}
      {comparison.excluded_cases.length > 0 && <ExcludedCases cases={comparison.excluded_cases} />}
    </>
  );
}

interface DeltaRow {
  key: string;
  measurement: string;
  label: ReactNode;
  metric: string;
  cell: MetricDelta;
}

function MetricDeltaTable({ comparison: { metrics } }: { comparison: RunComparison }) {
  const { t, ...format } = useI18n();
  const rows: DeltaRow[] = [
    {
      key: 'outcome',
      measurement: measurementLabel(t, 'outcome'),
      label: <Term hint={t('common.hint.outcomeAccuracy')}>{t('benchmarks.compare.outcomeAccuracy')}</Term>,
      metric: 'outcome_accuracy',
      cell: metrics.outcome_accuracy,
    },
    ...MEASUREMENTS.flatMap((name) =>
      rankMetricKeys(metrics[name]).map((metric) => ({
        key: `${name}:${metric}`,
        measurement: measurementLabel(t, name),
        label: <MetricTerm metric={metric} />,
        metric,
        cell: metrics[name][metric],
      })),
    ),
  ].filter((row) => row.cell.n > 0);
  const columns: Column<DeltaRow>[] = [
    { key: 'measurement', header: t('benchmarks.compare.measurement'), render: (row) => row.measurement },
    { key: 'metric', header: t('benchmarks.metrics.metric'), render: (row) => row.label },
    {
      key: 'before',
      header: t('benchmarks.compare.before'),
      numeric: true,
      render: (row) => formatScore(format, row.metric, row.cell.baseline),
    },
    {
      key: 'after',
      header: t('benchmarks.compare.after'),
      numeric: true,
      render: (row) => formatScore(format, row.metric, row.cell.candidate),
    },
    {
      key: 'delta',
      header: t('benchmarks.compare.delta'),
      numeric: true,
      render: (row) => <Delta metric={row.metric} value={row.cell.delta} />,
    },
    {
      key: 'n',
      header: <Term hint={t('common.hint.sample')}>{t('benchmarks.compare.sample')}</Term>,
      numeric: true,
      render: (row) => format.formatNumber(row.cell.n),
    },
  ];
  return (
    <Panel title={t('benchmarks.compare.metricsTitle')} hint={t('benchmarks.compare.metricsHint')}>
      <DataTable
        caption={t('benchmarks.compare.metricsTitle')}
        columns={columns}
        rows={rows}
        rowKey={(row) => row.key}
        empty={<EmptyState title={t('benchmarks.notMeasured')} />}
      />
    </Panel>
  );
}

type Group = RunComparison['groups'][number];

function GroupTable({ groups }: { groups: Group[] }) {
  const { t, formatNumber } = useI18n();
  const pages = useLocalPages(groups, 'groups');
  const chatDelta = (metric: string): Column<Group> => ({
    key: metric,
    header: <MetricTerm metric={metric} />,
    numeric: true,
    render: (group) => <Delta metric={metric} value={group.metrics.chat[metric]?.delta ?? null} />,
  });
  const columns: Column<Group>[] = [
    { key: 'group', header: t('benchmarks.compare.group'), render: (group) => `${group.label}: ${group.value}` },
    {
      key: 'cases',
      header: t('benchmarks.compare.groupCases'),
      numeric: true,
      render: (group) => formatNumber(group.cases),
    },
    {
      key: 'regressed',
      header: <Term hint={t('common.hint.regressed')}>{t('common.caseStatus.regressed')}</Term>,
      numeric: true,
      render: (group) => formatNumber(group.regressed),
    },
    {
      key: 'incomplete',
      header: <Term hint={t('common.hint.incomplete')}>{t('common.caseStatus.incomplete')}</Term>,
      numeric: true,
      render: (group) => formatNumber(group.incomplete),
    },
    {
      key: 'outcome',
      header: <Term hint={t('common.hint.outcomeAccuracy')}>{t('benchmarks.compare.outcomeAccuracy')}</Term>,
      numeric: true,
      render: (group) => <Delta metric="outcome_accuracy" value={group.metrics.outcome_accuracy.delta} />,
    },
    chatDelta('hit@1'),
    chatDelta('mrr'),
  ];
  return (
    <Panel title={t('benchmarks.compare.groupsTitle')} hint={t('benchmarks.compare.groupsHint')}>
      <DataTable
        caption={t('benchmarks.compare.groupsTitle')}
        columns={columns}
        rows={pages.rows}
        rowKey={(group) => JSON.stringify([group.label, group.value])}
      />
      <CursorPagination pages={pages} />
    </Panel>
  );
}

type Excluded = RunComparison['excluded_cases'][number];

function ExcludedCases({ cases }: { cases: Excluded[] }) {
  const { t } = useI18n();
  const pages = useLocalPages(cases, 'excluded');
  const columns: Column<Excluded>[] = [
    { key: 'query', header: t('benchmarks.compare.case'), className: 'min-w-40 wrap-anywhere', render: (entry) => entry.query_id },
    {
      key: 'reason',
      header: t('benchmarks.compare.excludedReason'),
      render: (entry) => messageOr(t, `benchmarks.excluded.${entry.reason}`, entry.reason),
    },
  ];
  return (
    <Panel title={t('benchmarks.compare.excludedTitle')} hint={t('benchmarks.compare.excludedHint')}>
      <DataTable
        caption={t('benchmarks.compare.excludedTitle')}
        columns={columns}
        rows={pages.rows}
        rowKey={(entry) => entry.query_id}
      />
      <CursorPagination pages={pages} />
    </Panel>
  );
}

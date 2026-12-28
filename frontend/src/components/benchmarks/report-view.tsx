'use client';

import { useEffect, useState, useSyncExternalStore } from 'react';
import { flushSync } from 'react-dom';
import { PulseLogo } from '@/components/pulse-logo';
import { StateBadge } from '@/components/ui/badge';
import { CursorPagination, DataTable, type Column } from '@/components/ui/data-table';
import { Facts, Page, Panel } from '@/components/ui/page';
import { EmptyState, ErrorState, LoadingState, Notice } from '@/components/ui/states';
import { Term } from '@/components/ui/term';
import { LanguageSwitch } from '@/i18n/language-switch';
import { useI18n } from '@/i18n/provider';
import { PulseApiError, readPulseResponse } from '@/lib/pulse-error';
import type { ReportCase, RunReport } from '@/lib/pulse-types';
import { useResource } from '@/lib/use-resource';
import { ComparisonSummary } from './comparison-summary';
import { Metrics } from './run-metrics';
import { MetricTerm, formatScore, versionLabel } from './shared';
import { useLocalPages } from './use-local-pages';

function subscribe(onChange: () => void): () => void {
  window.addEventListener('hashchange', onChange);
  return () => window.removeEventListener('hashchange', onChange);
}

async function loadReport(token: string, signal: AbortSignal): Promise<RunReport> {
  let response: Response;
  try {
    response = await fetch('/api/report', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token }),
      signal,
      cache: 'no-store',
      credentials: 'omit',
    });
  } catch (error) {
    if (signal.aborted) throw error;
    throw new PulseApiError(0, 'network_error');
  }
  return readPulseResponse<RunReport>(response);
}

export function ReportView() {
  const { t, formatDateTime } = useI18n();
  const token = useSyncExternalStore(
    subscribe,
    () => window.location.hash.slice(1),
    () => null,
  );
  const { data, error, loading, reload } = useResource(token || null, (signal) => loadReport(token ?? '', signal));
  const report = loading ? undefined : data;
  const missing = token === '' || (error instanceof PulseApiError && error.status === 404);

  return (
    <div className="flex-1 bg-[var(--bg)]">
      <div className="mx-auto flex max-w-[1304px] items-center justify-between gap-4 px-8 pt-6">
        <span className="flex items-center gap-2 font-semibold">
          <PulseLogo className="h-8 w-8" />
          {t('common.appTitle')}
        </span>
        <LanguageSwitch className="print:hidden" />
      </div>
      {report && !missing && !error ? (
        <Page
          eyebrow={t('benchmarks.report.eyebrow')}
          title={t('benchmarks.setVersion', { name: report.golden_set, version: report.version })}
          description={t('benchmarks.report.summary', { bot: report.bot_id, date: formatDateTime(report.created_at) })}
        >
          {(report.comparison || report.result) && (
            <Panel title={t('benchmarks.compare.resultTitle')}>
              {report.comparison ? (
                <ComparisonSummary comparison={report.comparison} />
              ) : (
                <Notice>{t('benchmarks.compare.reason.baselineGone')}</Notice>
              )}
            </Panel>
          )}
          <Metrics metrics={report.metrics} />
          <Cases report={report} />
          {Object.keys(report.versions).length > 0 && (
            <Panel title={t('benchmarks.versions.title')}>
              <Facts
                items={Object.entries(report.versions).map(([key, values]) => ({
                  key,
                  label: versionLabel(t, key),
                  value: values.join(', '),
                }))}
              />
            </Panel>
          )}
          <p className="text-[13px] text-[var(--muted)]">
            {t('benchmarks.report.expires', { date: formatDateTime(report.expires_at) })}
          </p>
        </Page>
      ) : (
        <Page title={t('benchmarks.report.eyebrow')}>
          <Panel>
            {missing ? (
              <EmptyState title={t('benchmarks.report.missing')}>{t('benchmarks.report.missingText')}</EmptyState>
            ) : error ? (
              <ErrorState error={error} onRetry={reload} />
            ) : (
              <LoadingState />
            )}
          </Panel>
        </Page>
      )}
    </div>
  );
}

function usePrinting(): boolean {
  const [printing, setPrinting] = useState(false);
  useEffect(() => {
    const before = () => flushSync(() => setPrinting(true));
    const after = () => setPrinting(false);
    window.addEventListener('beforeprint', before);
    window.addEventListener('afterprint', after);
    return () => {
      window.removeEventListener('beforeprint', before);
      window.removeEventListener('afterprint', after);
    };
  }, []);
  return printing;
}

function Cases({ report }: { report: RunReport }) {
  const { t, ...format } = useI18n();
  const pages = useLocalPages(report.cases, 'report');
  const printing = usePrinting();
  const score = (key: string): Column<ReportCase> => ({
    key,
    header: <MetricTerm metric={key} perQuestion />,
    numeric: true,
    render: (entry) => formatScore(format, key, entry.metrics.chat?.[key]),
  });
  const columns: Column<ReportCase>[] = [
    {
      key: 'question',
      header: t('benchmarks.report.question'),
      className: 'min-w-64 wrap-anywhere',
      render: (entry) => (
        <>
          <span className="block">{entry.question}</span>
          <span className="block text-[12px] text-[var(--muted)]">{entry.query_id}</span>
        </>
      ),
    },
    {
      key: 'expected',
      header: t('benchmarks.report.expected'),
      render: (entry) => <StateBadge kind="outcome" value={entry.expected_outcome} />,
    },
    {
      key: 'outcome',
      header: t('benchmarks.results.outcome'),
      render: (entry) => (
        <>
          <StateBadge kind="outcome" value={entry.outcome} />
          {entry.status === 'error' && (
            <small className="block text-[var(--err)]">{t('benchmarks.results.failed')}</small>
          )}
          {entry.outcome_matched === false && (
            <small className="block text-[var(--err)]">{t('benchmarks.results.mismatched')}</small>
          )}
        </>
      ),
    },
    score('hit@1'),
    score('mrr'),
    {
      key: 'latency',
      header: <Term hint={t('common.hint.latency')}>{t('benchmarks.results.latency')}</Term>,
      numeric: true,
      render: (entry) => format.formatDuration(entry.chat_latency_ms),
    },
    ...(report.comparison
      ? [
          {
            key: 'comparison',
            header: t('benchmarks.report.comparison'),
            render: (entry: ReportCase) => <StateBadge kind="caseStatus" value={entry.comparison} />,
          },
        ]
      : []),
  ];
  return (
    <Panel title={t('benchmarks.report.cases')}>
      <DataTable
        caption={t('benchmarks.report.cases')}
        columns={columns}
        rows={printing ? report.cases : pages.rows}
        rowKey={(entry) => entry.query_id}
      />
      <div className="print:hidden">
        <CursorPagination pages={pages} />
      </div>
    </Panel>
  );
}

'use client';

import { useMemo, useState } from 'react';
import { Badge, StateBadge } from '@/components/ui/badge';
import { CursorPagination, DataTable, type Column } from '@/components/ui/data-table';
import { SelectFilter } from '@/components/ui/filter-bar';
import { Panel } from '@/components/ui/page';
import { EmptyState } from '@/components/ui/states';
import { Term } from '@/components/ui/term';
import { useI18n } from '@/i18n/provider';
import { NO_VALUE } from '@/lib/format';
import type { RunCaseResult } from '@/lib/pulse-types';
import { CaseDialog } from './case-dialog';
import { MetricTerm, caseErrorText, formatScore } from './shared';
import { useLocalPages } from './use-local-pages';

const FILTERS = ['error', 'mismatch'] as const;

export function RunResults({ results, installationId }: { results: RunCaseResult[]; installationId: string }) {
  const { t, ...format } = useI18n();
  const [filter, setFilter] = useState<string | null>(null);
  const [openCase, setOpenCase] = useState<string | null>(null);
  const rows = useMemo(
    () =>
      results.filter((result) =>
        filter === 'error' ? result.status === 'error' : filter === 'mismatch' ? result.outcome_matched === false : true,
      ),
    [results, filter],
  );
  const pages = useLocalPages(rows, filter);
  const opened = results.find((result) => result.query_id === openCase);
  const chatScore = (key: string): Column<RunCaseResult> => ({
    key,
    header: <MetricTerm metric={key} perQuestion />,
    numeric: true,
    render: ({ metrics }) =>
      formatScore(format, key, metrics?.chat?.comparable ? (metrics.chat[key] as number | undefined) : undefined),
  });

  const columns: Column<RunCaseResult>[] = [
    {
      key: 'query',
      header: t('benchmarks.results.query'),
      render: (result) => (
        <button type="button" className="pulse-table-link min-w-32 text-left wrap-anywhere" onClick={() => setOpenCase(result.query_id)}>
          {result.query_id}
        </button>
      ),
    },
    {
      key: 'status',
      header: t('benchmarks.results.status'),
      render: (result) => (
        <Badge tone={result.status === 'error' ? 'error' : 'success'}>
          {t(result.status === 'error' ? 'benchmarks.results.failed' : 'benchmarks.results.measured')}
        </Badge>
      ),
    },
    {
      key: 'outcome',
      header: t('benchmarks.results.outcome'),
      render: (result) => (
        <span className="grid justify-items-start gap-1 [&_.portal-badge]:whitespace-nowrap">
          <StateBadge kind="outcome" value={result.outcome} />
          {result.outcome_matched !== null && (
            <small className={result.outcome_matched ? 'text-[var(--muted)]' : 'text-[var(--err)]'}>
              {t(result.outcome_matched ? 'benchmarks.results.matched' : 'benchmarks.results.mismatched')}
            </small>
          )}
        </span>
      ),
    },
    chatScore('hit@1'),
    chatScore('mrr'),
    {
      key: 'latency',
      header: <Term hint={t('common.hint.latency')}>{t('benchmarks.results.latency')}</Term>,
      numeric: true,
      render: (result) => format.formatDuration(result.chat_latency_ms),
    },
    {
      key: 'error',
      header: t('benchmarks.results.error'),
      className: 'min-w-44',
      render: (result) => (result.error ? caseErrorText(t, result.error) : NO_VALUE),
    },
  ];

  return (
    <Panel title={t('benchmarks.results.title')}>
      {results.length > 0 && (
        <div className="pulse-filter-bar">
          <SelectFilter
            label={t('benchmarks.results.filter')}
            value={filter}
            options={FILTERS.map((value) => ({ value, label: t(`benchmarks.results.filter.${value}`) }))}
            onChange={setFilter}
          />
        </div>
      )}
      <DataTable
        caption={t('benchmarks.results.caption')}
        columns={columns}
        rows={pages.rows}
        rowKey={(result) => result.query_id}
        empty={
          <EmptyState title={t(results.length > 0 ? 'benchmarks.results.empty' : 'benchmarks.results.pending')} />
        }
      />
      <CursorPagination pages={pages} />
      {opened && <CaseDialog result={opened} installationId={installationId} onClose={() => setOpenCase(null)} />}
    </Panel>
  );
}

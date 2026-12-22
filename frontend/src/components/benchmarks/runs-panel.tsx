'use client';

import Link from 'next/link';
import { RefreshCw } from 'lucide-react';
import { StateBadge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { PagedTable, type Column } from '@/components/ui/data-table';
import { SelectFilter, TextFilter } from '@/components/ui/filter-bar';
import { Panel } from '@/components/ui/page';
import { EmptyState } from '@/components/ui/states';
import { useI18n } from '@/i18n/provider';
import { pulse } from '@/lib/pulse-browser';
import type { RunStatus, RunSummary } from '@/lib/pulse-types';
import { useSession } from '@/lib/session-context';
import { useCursorPages } from '@/lib/use-cursor-pages';
import { useUrlParams } from '@/lib/use-url-params';
import { comparePath, RUN_STATUSES, runDuration, runPath } from './model';

export function RunsPanel() {
  const { t, formatDateTime, formatDuration } = useI18n();
  const { me } = useSession();
  const params = useUrlParams();
  const status = RUN_STATUSES.find((value) => value === params.get('status')) ?? null;
  const goldenSet = params.get('golden_set');
  const installation = params.get('installation');
  const query = {
    status: (status ?? undefined) as RunStatus | undefined,
    golden_set: goldenSet ?? undefined,
    installation_id: installation ?? undefined,
  };
  const pages = useCursorPages(JSON.stringify(query), (cursor, signal) =>
    pulse.listRuns({ ...query, cursor, limit: 20 }, signal),
  );

  const columns: Column<RunSummary>[] = [
    {
      key: 'set',
      header: t('benchmarks.run.set'),
      render: (run) => (
        <Link className="pulse-table-link" href={runPath(run.run_id)}>
          {t('benchmarks.setVersion', { name: run.golden_set, version: run.version })}
        </Link>
      ),
    },
    { key: 'bot', header: t('benchmarks.run.bot'), render: (run) => run.bot_id },
    ...(me.installations.length > 1
      ? [{ key: 'installation', header: t('benchmarks.run.installation'), render: (run: RunSummary) => run.installation_id }]
      : []),
    {
      key: 'created',
      header: t('benchmarks.run.created'),
      render: (run) => <span className="portal-date">{formatDateTime(run.created_at)}</span>,
    },
    { key: 'duration', header: t('benchmarks.run.duration'), numeric: true, render: (run) => formatDuration(runDuration(run)) },
    { key: 'status', header: t('benchmarks.run.status'), render: (run) => <StateBadge kind="runStatus" value={run.status} /> },
    { key: 'result', header: t('benchmarks.run.result'), render: (run) => <StateBadge kind="runResult" value={run.result} /> },
    {
      key: 'compare',
      header: <span className="sr-only">{t('benchmarks.run.compare')}</span>,
      render: (run) =>
        run.status === 'completed' && run.baseline_id ? (
          <Link className="pulse-table-link" href={comparePath(run.run_id, run.baseline_id)}>
            {t('benchmarks.run.compare')}
          </Link>
        ) : null,
    },
  ];

  return (
    <Panel
      title={t('benchmarks.runs.title')}
      actions={
        <Button type="button" variant="outline" size="sm" onClick={pages.reload} disabled={pages.loading}>
          <RefreshCw size={14} aria-hidden="true" />
          {t('benchmarks.refresh')}
        </Button>
      }
    >
      <div className="pulse-filter-bar">
        <SelectFilter
          label={t('benchmarks.runs.filter.status')}
          value={status}
          options={RUN_STATUSES.map((value) => ({ value, label: t(`common.runStatus.${value}`) }))}
          onChange={(value) => params.set('status', value)}
        />
        <TextFilter
          label={t('benchmarks.runs.filter.set')}
          value={goldenSet}
          placeholder={t('common.all')}
          onCommit={(value) => params.set('golden_set', value)}
        />
        {me.installations.length > 1 && (
          <SelectFilter
            label={t('common.filters.installation')}
            value={installation}
            options={me.installations}
            onChange={(value) => params.set('installation', value)}
          />
        )}
      </div>
      <PagedTable
        caption={t('benchmarks.runs.caption')}
        pages={pages}
        columns={columns}
        rowKey={(run) => run.run_id}
        empty={
          <EmptyState title={t('benchmarks.runs.empty')}>
            {t(me.allowed_collections.length === 0 ? 'benchmarks.runs.noCollections' : 'benchmarks.runs.emptyHint')}
          </EmptyState>
        }
      />
    </Panel>
  );
}

'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { Download, Play, Trash2 } from 'lucide-react';
import { BackLink } from '@/components/back-link';
import { ScopeGate } from '@/components/shell/view-gate';
import { StateBadge } from '@/components/ui/badge';
import { Button, buttonVariants } from '@/components/ui/button';
import { CursorPagination, DataTable, type Column } from '@/components/ui/data-table';
import { ConfirmDialog } from '@/components/ui/dialog';
import { Facts, Page, Panel } from '@/components/ui/page';
import { ErrorState, LoadingState } from '@/components/ui/states';
import { useI18n } from '@/i18n/provider';
import { NO_VALUE } from '@/lib/format';
import { downloadJson } from '@/lib/download';
import { pulse } from '@/lib/pulse-browser';
import type { GoldenCase } from '@/lib/pulse-types';
import { useResource } from '@/lib/use-resource';
import { goldenSetFile, goldenSetFileName } from './export';
import { BENCHMARKS_PATH } from './model';
import { StartRunDialog } from './start-run-dialog';
import { useLocalPages } from './use-local-pages';

function Lines({ values }: { values: string[] }) {
  if (values.length === 0) return <span className="text-[var(--muted)]">{NO_VALUE}</span>;
  return (
    <ul className="grid min-w-28 gap-1">
      {values.map((value, index) => (
        <li key={index} className="wrap-anywhere">
          {value}
        </li>
      ))}
    </ul>
  );
}

export function GoldenSetView({ name, version }: { name: string; version: number }) {
  const { t, formatDateTime, formatNumber } = useI18n();
  const router = useRouter();
  const [starting, setStarting] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const { data: set, error, loading, reload } = useResource(`${name}/${version}`, (signal) =>
    pulse.getGoldenSet(name, version, signal),
  );
  const pages = useLocalPages(set?.cases ?? [], `${name}/${version}`);

  const columns: Column<GoldenCase>[] = [
    { key: 'id', header: t('benchmarks.set.queryId'), className: 'min-w-40 wrap-anywhere', render: (entry) => entry.query_id },
    { key: 'question', header: t('benchmarks.set.question'), className: 'min-w-64', render: (entry) => entry.question },
    {
      key: 'outcome',
      header: t('benchmarks.set.expectedOutcome'),
      render: (entry) => <StateBadge kind="outcome" value={entry.expected_outcome} />,
    },
    {
      key: 'sources',
      header: t('benchmarks.set.expectedSources'),
      render: (entry) => <Lines values={entry.expected_lineage_ids} />,
    },
    {
      key: 'facts',
      header: t('benchmarks.set.requiredFacts'),
      render: (entry) => <Lines values={entry.required_facts} />,
    },
    {
      key: 'labels',
      header: t('benchmarks.set.labels'),
      render: (entry) => <Lines values={Object.entries(entry.labels).map(([key, value]) => `${key}: ${value}`)} />,
    },
  ];

  return (
    <Page
      title={t('benchmarks.setVersion', { name, version })}
      actions={
        <>
          <ScopeGate scope="quality:admin">
            <Button
              type="button"
              variant="outline"
              onClick={() => set && downloadJson(goldenSetFileName(set), goldenSetFile(set))}
              disabled={!set}
            >
              <Download size={16} aria-hidden="true" />
              {t('benchmarks.set.export')}
            </Button>
            <Button type="button" variant="outline" onClick={() => setDeleting(true)} disabled={!set}>
              <Trash2 size={16} aria-hidden="true" />
              {t('benchmarks.set.delete')}
            </Button>
          </ScopeGate>
          <ScopeGate scope="eval:run">
            <Link
              className={buttonVariants({ variant: 'outline' })}
              href={`${BENCHMARKS_PATH}?golden_set=${encodeURIComponent(name)}`}
            >
              {t('benchmarks.set.showRuns')}
            </Link>
            <Button type="button" onClick={() => setStarting(true)} disabled={!set}>
              <Play size={16} aria-hidden="true" />
              {t('benchmarks.startRun')}
            </Button>
          </ScopeGate>
        </>
      }
    >
      <BackLink fallbackHref={BENCHMARKS_PATH} fallbackLabel={t('benchmarks.back')} />
      {error ? <ErrorState error={error} onRetry={reload} /> : null}
      {loading && !set && (
        <Panel>
          <LoadingState />
        </Panel>
      )}
      {set && (
        <>
          <Panel>
            <Facts
              items={[
                { key: 'cases', label: t('benchmarks.sets.cases'), value: formatNumber(set.case_count) },
                { key: 'k', label: t('benchmarks.sets.kValues'), value: set.k_values.join(', ') },
                { key: 'created', label: t('benchmarks.sets.created'), value: formatDateTime(set.created_at) },
                {
                  key: 'hash',
                  label: t('benchmarks.sets.hash'),
                  value: <code title={set.content_hash}>{set.content_hash.slice(0, 12)}</code>,
                },
              ]}
            />
          </Panel>
          <Panel title={t('benchmarks.set.casesTitle')} hint={t('benchmarks.set.casesHint')}>
            <DataTable
              caption={t('benchmarks.set.casesTitle')}
              columns={columns}
              rows={pages.rows}
              rowKey={(entry) => entry.query_id}
            />
            <CursorPagination pages={pages} />
          </Panel>
        </>
      )}
      {starting && <StartRunDialog goldenSet={{ name, version }} onClose={() => setStarting(false)} />}
      {deleting && set && (
        <ConfirmDialog
          danger
          title={t('benchmarks.set.deleteTitle', { name, version })}
          confirmLabel={t('benchmarks.set.deleteConfirm')}
          onClose={() => setDeleting(false)}
          onConfirm={async () => {
            await pulse.deleteGoldenSet(name, version);
            router.replace(BENCHMARKS_PATH);
          }}
        >
          <p>{t('benchmarks.set.deleteText')}</p>
          <ul className="my-2 list-disc pl-5">
            <li>{t('benchmarks.set.deleteCases', { count: set.case_count })}</li>
            <li>{t('benchmarks.set.deleteRuns')}</li>
          </ul>
          <p>{t('benchmarks.set.deleteBaselines')}</p>
        </ConfirmDialog>
      )}
    </Page>
  );
}

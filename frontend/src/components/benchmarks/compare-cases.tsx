'use client';

import { useMemo, useState } from 'react';
import { Badge, StateBadge, type BadgeTone } from '@/components/ui/badge';
import { CursorPagination, DataTable, type Column } from '@/components/ui/data-table';
import { Dialog } from '@/components/ui/dialog';
import { SelectFilter } from '@/components/ui/filter-bar';
import { Panel } from '@/components/ui/page';
import { EmptyState } from '@/components/ui/states';
import { useI18n } from '@/i18n/provider';
import { NO_VALUE } from '@/lib/format';
import type { ComparedCase, SourceChange, VersionChange } from '@/lib/pulse-types';
import {
  CASE_STATUSES,
  matchesCaseFilter,
  MEASUREMENTS,
  metricLabel,
  sortComparedCases,
  sourceRows,
  type SourceRow,
} from './model';
import { Delta, formatScore, measurementLabel, messageOr, OutcomeChange } from './shared';
import { useLocalPages } from './use-local-pages';

export function CompareCases({ cases }: { cases: ComparedCase[] }) {
  const { t } = useI18n();
  const [filter, setFilter] = useState<string | null>(null);
  const [openCase, setOpenCase] = useState<ComparedCase | null>(null);
  const rows = useMemo(
    () => sortComparedCases(cases.filter((entry) => matchesCaseFilter(entry, filter))),
    [cases, filter],
  );
  const pages = useLocalPages(rows, filter);

  const columns: Column<ComparedCase>[] = [
    {
      key: 'query',
      header: t('benchmarks.compare.case'),
      className: '!align-top',
      render: (entry) => (
        <span className="grid gap-1">
          <strong className="block min-w-32 wrap-anywhere">{entry.query_id}</strong>
          {Object.keys(entry.labels).length > 0 && (
            <small className="text-[var(--muted)]">
              {Object.entries(entry.labels)
                .map(([key, value]) => `${key}: ${value}`)
                .join(', ')}
            </small>
          )}
        </span>
      ),
    },
    {
      key: 'status',
      header: t('benchmarks.compare.status'),
      className: '!align-top',
      render: (entry) => <CaseStatusCell entry={entry} />,
    },
    {
      key: 'outcome',
      header: t('benchmarks.compare.outcome'),
      className: '!align-top',
      render: ({ outcome }) => (
        <span className="grid justify-items-start gap-1 [&_.portal-badge]:whitespace-nowrap">
          <OutcomeChange before={outcome.baseline} after={outcome.candidate} />
          {outcome.expected && (
            <small className="text-[var(--muted)]">
              {t('benchmarks.compare.expected', {
                outcome: messageOr(t, `common.outcome.${outcome.expected}`, outcome.expected),
              })}
            </small>
          )}
        </span>
      ),
    },
    {
      key: 'sources',
      header: t('benchmarks.compare.sources'),
      className: '!align-top',
      render: (entry) => <SourceChanges entry={entry} onOpen={() => setOpenCase(entry)} />,
    },
    {
      key: 'version',
      header: t('benchmarks.compare.botVersion'),
      className: '!align-top',
      render: (entry) => <VersionCell change={entry.version_changes.bot_version} />,
    },
    {
      key: 'metrics',
      header: t('benchmarks.compare.metrics'),
      className: '!align-top',
      render: (entry) => <MetricChanges entry={entry} />,
    },
  ];

  return (
    <Panel title={t('benchmarks.compare.casesTitle')}>
      <div className="pulse-filter-bar">
        <SelectFilter
          label={t('benchmarks.results.filter')}
          value={filter}
          options={[
            ...CASE_STATUSES.map((value) => ({ value, label: t(`common.caseStatus.${value}`) })),
            { value: 'outcome', label: t('benchmarks.compare.filter.outcome') },
            { value: 'sources', label: t('benchmarks.compare.filter.sources') },
            { value: 'version', label: t('benchmarks.compare.filter.version') },
          ]}
          onChange={setFilter}
        />
      </div>
      <DataTable
        caption={t('benchmarks.compare.casesTitle')}
        columns={columns}
        rows={pages.rows}
        rowKey={(entry) => entry.query_id}
        empty={<EmptyState title={t('benchmarks.compare.casesEmpty')} />}
      />
      <CursorPagination pages={pages} />
      {openCase && <SourcesDialog entry={openCase} onClose={() => setOpenCase(null)} />}
    </Panel>
  );
}

function CaseStatusCell({ entry }: { entry: ComparedCase }) {
  const { t } = useI18n();
  const items = (names: string[]) => names.map((name) => measurementLabel(t, name)).join(', ');
  return (
    <span className="grid justify-items-start gap-1 [&_.portal-badge]:whitespace-nowrap">
      <StateBadge kind="caseStatus" value={entry.status} />
      {entry.missing.length > 0 && (
        <small className="text-[var(--warn)]">{t('benchmarks.compare.missing', { items: items(entry.missing) })}</small>
      )}
      {entry.not_compared.length > 0 && (
        <small className="text-[var(--muted)]">
          {t('benchmarks.compare.notCompared', { items: items(entry.not_compared) })}
        </small>
      )}
    </span>
  );
}

function MetricChanges({ entry }: { entry: ComparedCase }) {
  const { t, ...format } = useI18n();
  const changes = entry.changes.flatMap(({ measurement, metric, baseline, candidate }) =>
    typeof baseline === 'number' && typeof candidate === 'number' ? [{ measurement, metric, baseline, candidate }] : [],
  );
  if (changes.length === 0) return <span className="text-[var(--muted)]">{NO_VALUE}</span>;
  const measurements = [...new Set(changes.map((change) => change.measurement))];
  return (
    <span className="flex gap-6">
      {measurements.map((measurement) => (
        <span key={measurement} className="grid content-start gap-0.5">
          <small className="text-[var(--muted)]">{measurementLabel(t, measurement)}</small>
          {changes
            .filter((change) => change.measurement === measurement)
            .map(({ metric, baseline, candidate }) => (
              <span key={metric} className="whitespace-nowrap tabular-nums">
                {metricLabel(metric)} {formatScore(format, metric, baseline)} → {formatScore(format, metric, candidate)}{' '}
                <Delta metric={metric} value={candidate - baseline} />
              </span>
            ))}
        </span>
      ))}
    </span>
  );
}

function SourceChanges({ entry, onOpen }: { entry: ComparedCase; onOpen: () => void }) {
  const { t, formatNumber } = useI18n();
  const changes = MEASUREMENTS.flatMap((name) => {
    const change = entry.sources_changed[name];
    return change ? [{ name, change }] : [];
  });
  if (changes.length === 0) return <span className="text-[var(--muted)]">{NO_VALUE}</span>;
  return (
    <button type="button" className="pulse-table-link grid min-w-44 gap-1 text-left" onClick={onOpen}>
      {changes.map(({ name, change }) => (
        <span key={name}>
          {change.added.length + change.removed.length > 0
            ? t('benchmarks.compare.sourcesDelta', {
                measurement: measurementLabel(t, name),
                added: formatNumber(change.added.length),
                removed: formatNumber(change.removed.length),
              })
            : t('benchmarks.compare.sourcesOrder', { measurement: measurementLabel(t, name) })}
        </span>
      ))}
    </button>
  );
}

function VersionCell({ change }: { change: VersionChange | undefined }) {
  const { t } = useI18n();
  if (!change || change.changed === null) return <span className="text-[var(--muted)]">{t('common.unknown')}</span>;
  if (!change.changed) return <span className="text-[var(--muted)]">{t('benchmarks.compare.unchanged')}</span>;
  return (
    <span className="grid justify-items-start gap-1 [&_.portal-badge]:whitespace-nowrap">
      <Badge tone="warning">{t('benchmarks.compare.changed')}</Badge>
      <small className="min-w-28 wrap-anywhere">
        {change.baseline} → {change.candidate}
      </small>
    </span>
  );
}

const SOURCE_TONES: Record<SourceRow['state'], BadgeTone> = {
  added: 'success',
  removed: 'error',
  moved: 'working',
  same: 'neutral',
};

function SourcesDialog({ entry, onClose }: { entry: ComparedCase; onClose: () => void }) {
  const { t } = useI18n();
  return (
    <Dialog size="lg" title={t('benchmarks.compare.sourcesTitle', { query: entry.query_id })} onClose={onClose}>
      <div className="grid gap-6 text-sm">
        {MEASUREMENTS.map((name) => {
          const change = entry.sources_changed[name];
          return change ? <SourceComparison key={name} title={measurementLabel(t, name)} change={change} /> : null;
        })}
      </div>
    </Dialog>
  );
}

function SourceComparison({ title, change }: { title: string; change: SourceChange }) {
  const { t } = useI18n();
  const rows = sourceRows(change);
  const columns = [
    { key: 'baseline', label: t('benchmarks.compare.before'), rows: rows.baseline },
    { key: 'candidate', label: t('benchmarks.compare.after'), rows: rows.candidate },
  ];
  return (
    <section aria-label={title}>
      <h3 className="mb-2 font-semibold">{title}</h3>
      <div className="grid gap-5 sm:grid-cols-2">
        {columns.map((column) => (
          <div key={column.key} className="min-w-0">
            <h4 className="mb-1 text-xs font-semibold text-[var(--muted)]">{column.label}</h4>
            {column.rows.length === 0 && <p>{t('benchmarks.compare.source.none')}</p>}
            <ol className="grid gap-1.5" aria-label={`${title}: ${column.label}`}>
              {column.rows.map((row) => (
                <li key={row.id} className="flex flex-wrap items-center gap-2">
                  <span className="w-6 text-right tabular-nums text-[var(--muted)]">{row.rank}.</span>
                  <span className="min-w-0 break-all">{row.id}</span>
                  <SourceState row={row} side={column.key} />
                </li>
              ))}
            </ol>
          </div>
        ))}
      </div>
    </section>
  );
}

function SourceState({ row, side }: { row: SourceRow; side: string }) {
  const { t } = useI18n();
  if (row.state === 'same' || (row.state === 'moved' && side === 'baseline')) return null;
  return (
    <Badge tone={SOURCE_TONES[row.state]}>
      {row.state === 'moved'
        ? t('benchmarks.compare.source.moved', { rank: row.otherRank ?? NO_VALUE })
        : t(`benchmarks.compare.source.${row.state === 'added' ? 'added' : 'removed'}`)}
    </Badge>
  );
}

'use client';

import Link from 'next/link';
import { TrendingDown, TrendingUp } from 'lucide-react';
import { DataTable, type Column } from '@/components/ui/data-table';
import { SuppressedValue } from '@/components/ui/kpi-card';
import { EmptyState } from '@/components/ui/states';
import { Term } from '@/components/ui/term';
import type { MessageKey } from '@/i18n/messages';
import { useI18n } from '@/i18n/provider';
import { collectionLabel } from '@/lib/collections';
import { GAP_KINDS, type GapChange, type GapKind, type GapRow } from './gap-data';

const VISIBLE_CHANGE = 0.0005;
const GAP_HINTS = {
  no_context: 'common.hint.gapNoContext',
  clarify: 'common.hint.gapClarify',
  negative: 'common.hint.gapNegative',
} as const satisfies Record<GapKind, MessageKey>;

function Change({ change }: { change: GapChange }) {
  const { t, formatPercentagePoints } = useI18n();
  if (change.state !== 'value') return <span className="text-[var(--muted)]">{t(`gaps.change.${change.state}`)}</span>;
  const steady = Math.abs(change.value) < VISIBLE_CHANGE;
  const rising = change.value > 0;
  const Icon = rising ? TrendingUp : TrendingDown;
  return (
    <span
      className="inline-flex items-center gap-1"
      style={{ color: steady ? 'var(--muted)' : rising ? 'var(--err)' : 'var(--ok)' }}
    >
      {!steady && <Icon size={13} aria-hidden="true" />}
      {formatPercentagePoints(steady ? 0 : change.value)}
    </span>
  );
}

export function GapGroups({
  rows,
  loading,
  error,
  onRetry,
  hrefFor,
}: {
  rows: GapRow[] | undefined;
  loading: boolean;
  error: unknown;
  onRetry: () => void;
  hrefFor: (collection: string, kind?: GapKind) => string;
}) {
  const { t, formatNumber, formatPercent } = useI18n();

  const gapColumn = (kind: GapKind): Column<GapRow> => ({
    key: kind,
    header: <Term hint={t(GAP_HINTS[kind])}>{t(`gaps.kind.${kind}`)}</Term>,
    numeric: true,
    render: ({ collection, gaps }) => {
      const cell = gaps[kind];
      if (cell.suppressed) return <SuppressedValue />;
      return (
        <>
          <Link
            href={hrefFor(collection, kind)}
            className="pulse-table-link"
            aria-label={t('gaps.groups.showAnswers', {
              value: formatNumber(cell.count),
              kind: t(`gaps.kind.${kind}`),
              collection: collectionLabel(collection, t),
            })}
          >
            {formatNumber(cell.count)}
          </Link>
          <span className="flex flex-wrap justify-end gap-x-2 text-[12px]">
            {cell.share !== null && (
              <span className="text-[var(--muted)]">
                {kind === 'negative'
                  ? t('gaps.groups.ofRatings', { share: formatPercent(cell.share), n: formatNumber(cell.n) })
                  : formatPercent(cell.share)}
              </span>
            )}
            <Change change={cell.change} />
          </span>
        </>
      );
    },
  });

  return (
    <DataTable
      caption={t('gaps.groups.title')}
      rows={rows}
      rowKey={(row) => row.collection}
      loading={loading}
      error={error}
      onRetry={onRetry}
      empty={<EmptyState title={t('gaps.groups.empty')} />}
      columns={[
        {
          key: 'collection',
          header: t('gaps.groups.collection'),
          render: ({ collection }) => (
            <Link href={hrefFor(collection)} className="pulse-table-link">
              {collectionLabel(collection, t)}
            </Link>
          ),
        },
        {
          key: 'completed',
          header: t('gaps.groups.completed'),
          numeric: true,
          render: (row) => (row.completed === null ? <SuppressedValue /> : formatNumber(row.completed)),
        },
        ...GAP_KINDS.map(gapColumn),
      ]}
    />
  );
}

'use client';

import { useState } from 'react';
import Link from 'next/link';
import { Upload } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { PagedTable, type Column } from '@/components/ui/data-table';
import { Panel } from '@/components/ui/page';
import { EmptyState } from '@/components/ui/states';
import { useI18n } from '@/i18n/provider';
import { pulse } from '@/lib/pulse-browser';
import type { GoldenSetSummary } from '@/lib/pulse-types';
import { useCursorPages } from '@/lib/use-cursor-pages';
import { goldenSetPath } from './model';
import { UploadGoldenSetDialog } from './upload-golden-set-dialog';

export function GoldenSetsPanel() {
  const { t, formatDateTime, formatNumber } = useI18n();
  const [uploading, setUploading] = useState(false);
  const pages = useCursorPages('golden-sets', (cursor, signal) => pulse.listGoldenSets({ cursor, limit: 20 }, signal));

  const columns: Column<GoldenSetSummary>[] = [
    {
      key: 'name',
      header: t('benchmarks.sets.name'),
      render: (set) => (
        <Link className="pulse-table-link" href={goldenSetPath(set.name, set.version)}>
          {t('benchmarks.setVersion', { name: set.name, version: set.version })}
        </Link>
      ),
    },
    { key: 'cases', header: t('benchmarks.sets.cases'), numeric: true, render: (set) => formatNumber(set.case_count) },
    { key: 'k', header: t('benchmarks.sets.kValues'), render: (set) => set.k_values.join(', ') },
    {
      key: 'created',
      header: t('benchmarks.sets.created'),
      render: (set) => <span className="portal-date">{formatDateTime(set.created_at)}</span>,
    },
  ];

  return (
    <Panel
      title={t('benchmarks.sets.title')}
      actions={
        <Button type="button" variant="outline" size="sm" onClick={() => setUploading(true)}>
          <Upload size={14} aria-hidden="true" />
          {t('benchmarks.sets.upload')}
        </Button>
      }
    >
      <PagedTable
        caption={t('benchmarks.sets.caption')}
        pages={pages}
        columns={columns}
        rowKey={(set) => set.id}
        empty={<EmptyState title={t('benchmarks.sets.empty')}>{t('benchmarks.sets.emptyHint')}</EmptyState>}
      />
      {uploading && <UploadGoldenSetDialog onClose={() => setUploading(false)} />}
    </Panel>
  );
}

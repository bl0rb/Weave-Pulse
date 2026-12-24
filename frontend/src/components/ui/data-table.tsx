'use client';

import type { ReactNode } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { useI18n } from '@/i18n/provider';
import type { CursorPages } from '@/lib/use-cursor-pages';
import { Button } from './button';
import { EmptyState, ErrorState, LoadingState } from './states';

export interface Column<T> {
  key: string;
  header: ReactNode;
  render: (row: T) => ReactNode;
  numeric?: boolean;
  className?: string;
}

export function DataTable<T>({
  caption,
  columns,
  rows,
  rowKey,
  loading = false,
  error,
  onRetry,
  empty,
}: {
  caption: string;
  columns: Column<T>[];
  rows: T[] | undefined;
  rowKey: (row: T) => string;
  loading?: boolean;
  error?: unknown;
  onRetry?: () => void;
  empty?: ReactNode;
}) {
  const { t } = useI18n();
  if (error) return <ErrorState error={error} onRetry={onRetry} />;
  if (!rows) return loading ? <LoadingState /> : null;
  if (rows.length === 0 && !loading) return <>{empty ?? <EmptyState title={t('common.empty')} />}</>;

  const cellClass = (column: Column<T>) =>
    [column.numeric && 'pulse-table-numeric', column.className].filter(Boolean).join(' ') || undefined;
  return (
    <div className="portal-table-scroll" role="region" aria-label={caption} tabIndex={0}>
      <table className={`portal-table ${loading ? 'pulse-table-busy' : ''}`} aria-busy={loading || undefined}>
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column.key} scope="col" className={cellClass(column)}>
                {column.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={rowKey(row)}>
              {columns.map((column) => (
                <td key={column.key} className={cellClass(column)}>
                  {column.render(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function CursorPagination({
  pages,
}: {
  pages: Pick<CursorPages<unknown>, 'page' | 'hasPrevious' | 'hasNext' | 'previous' | 'next' | 'loading'>;
}) {
  const { t, formatNumber } = useI18n();
  if (!pages.hasPrevious && !pages.hasNext && (!pages.loading || pages.page === 1)) return null;
  return (
    <nav className="portal-pagination" aria-label={t('common.pagination.label')}>
      <span aria-live="polite">{t('common.pagination.page', { page: formatNumber(pages.page) })}</span>
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={!pages.hasPrevious || pages.loading}
        onClick={pages.previous}
      >
        <ChevronLeft size={16} aria-hidden="true" />
        {t('common.pagination.previous')}
      </Button>
      <Button type="button" variant="outline" size="sm" disabled={!pages.hasNext || pages.loading} onClick={pages.next}>
        {t('common.pagination.next')}
        <ChevronRight size={16} aria-hidden="true" />
      </Button>
    </nav>
  );
}

export function PagedTable<T>({
  pages,
  ...table
}: {
  pages: CursorPages<T>;
  caption: string;
  columns: Column<T>[];
  rowKey: (row: T) => string;
  empty?: ReactNode;
}) {
  return (
    <>
      <DataTable
        {...table}
        rows={pages.items}
        loading={pages.loading}
        error={pages.error}
        onRetry={pages.reload}
      />
      <CursorPagination pages={pages} />
    </>
  );
}

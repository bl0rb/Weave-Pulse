'use client';

import { Badge, StateBadge } from '@/components/ui/badge';
import { DataTable, type Column } from '@/components/ui/data-table';
import { EmptyState } from '@/components/ui/states';
import { useI18n } from '@/i18n/provider';
import { NO_VALUE } from '@/lib/format';
import type { AnswerCheck, AnswerDetail, AnswerSource, FeedbackRevision } from '@/lib/pulse-types';
import { Code, MetadataList, YesNo, useTerm } from './values';

export function SourcesTable({ sources }: { sources: AnswerSource[] }) {
  const { t, formatNumber } = useI18n();
  const ranked = sources.toSorted(
    (left, right) => (left.rank ?? Infinity) - (right.rank ?? Infinity) || left.position - right.position,
  );
  const columns: Column<AnswerSource>[] = [
    { key: 'rank', header: t('answers.sources.rank'), numeric: true, render: (source) => formatNumber(source.rank) },
    {
      key: 'lineage',
      header: t('answers.sources.lineage'),
      className: 'min-w-[200px]',
      render: (source) => <Code>{source.lineage_id ?? source.source_job_id}</Code>,
    },
    {
      key: 'version',
      header: t('answers.sources.version'),
      className: 'min-w-[90px]',
      render: (source) => <Code>{source.document_version}</Code>,
    },
    {
      key: 'collection',
      header: t('answers.sources.collection'),
      render: (source) => source.collection ?? NO_VALUE,
    },
    {
      key: 'score',
      header: t('answers.sources.score'),
      numeric: true,
      render: (source) => formatNumber(source.score, { maximumFractionDigits: 4 }),
    },
    {
      key: 'scoreType',
      header: t('answers.sources.scoreType'),
      render: (source) => source.score_type ?? NO_VALUE,
    },
    { key: 'used', header: t('answers.sources.used'), render: (source) => <YesNo value={source.used} /> },
    { key: 'cited', header: t('answers.sources.cited'), render: (source) => <YesNo value={source.cited} /> },
    {
      key: 'metadata',
      header: t('answers.sources.metadata'),
      render: (source) => <MetadataList metadata={source.metadata} />,
    },
  ];
  return (
    <DataTable
      caption={t('answers.sources.caption')}
      columns={columns}
      rows={ranked}
      rowKey={(source) => String(source.position)}
      empty={<EmptyState title={t('answers.sources.empty')}>{t('answers.sources.emptyText')}</EmptyState>}
    />
  );
}

export function FeedbackTable({ feedback }: { feedback: AnswerDetail['feedback'] }) {
  const { t, formatNumber, formatDateTime } = useI18n();
  const term = useTerm();
  const columns: Column<FeedbackRevision>[] = [
    {
      key: 'revision',
      header: t('answers.feedback.revision'),
      render: (entry) => (
        <span className="flex items-center gap-2">
          {formatNumber(entry.revision)}
          {entry.revision === feedback.revision && <Badge>{t('answers.feedback.current')}</Badge>}
        </span>
      ),
    },
    { key: 'action', header: t('answers.feedback.action'), render: (entry) => term('answers.action', entry.action) },
    {
      key: 'rating',
      header: t('answers.feedback.rating'),
      render: (entry) => <StateBadge kind="rating" value={entry.rating} />,
    },
    {
      key: 'reason',
      header: t('answers.feedback.reason'),
      render: (entry) => term('common.reason', entry.reason_code),
    },
    {
      key: 'occurred',
      header: t('answers.feedback.occurred'),
      className: 'whitespace-nowrap',
      render: (entry) => formatDateTime(entry.occurred_at),
    },
    {
      key: 'received',
      header: t('answers.feedback.received'),
      className: 'whitespace-nowrap',
      render: (entry) => formatDateTime(entry.received_at),
    },
    {
      key: 'state',
      header: t('answers.feedback.state'),
      render: (entry) => term('answers.feedbackState', entry.state),
    },
  ];
  return (
    <DataTable
      caption={t('answers.feedback.caption')}
      columns={columns}
      rows={feedback.history.toSorted((left, right) => right.revision - left.revision)}
      rowKey={(entry) => String(entry.revision)}
      empty={<EmptyState title={t('answers.feedback.empty')}>{t('answers.feedback.emptyText')}</EmptyState>}
    />
  );
}

export const checkMethod = (check: AnswerCheck) => [check.method, check.method_version].filter(Boolean).join(' ');

export function ChecksTable({ checks }: { checks: AnswerCheck[] }) {
  const { t, formatNumber, formatDateTime, formatDuration } = useI18n();
  const columns: Column<AnswerCheck>[] = [
    { key: 'method', header: t('answers.checks.method'), render: checkMethod },
    {
      key: 'status',
      header: t('answers.checks.status'),
      render: (check) => <StateBadge kind="checkStatus" value={check.status} />,
    },
    { key: 'sample', header: t('answers.checks.sample'), render: (check) => check.sample_kind ?? NO_VALUE },
    { key: 'model', header: t('answers.checks.model'), render: (check) => check.model ?? NO_VALUE },
    {
      key: 'attempts',
      header: t('answers.checks.attempts'),
      numeric: true,
      render: (check) => formatNumber(check.attempts),
    },
    {
      key: 'duration',
      header: t('answers.checks.duration'),
      numeric: true,
      render: (check) => formatDuration(check.duration_ms),
    },
    {
      key: 'cost',
      header: t('answers.checks.cost'),
      numeric: true,
      render: (check) =>
        check.cost === null
          ? NO_VALUE
          : [formatNumber(check.cost, { maximumFractionDigits: 6 }), check.cost_currency].filter(Boolean).join(' '),
    },
    {
      key: 'created',
      header: t('answers.checks.created'),
      className: 'whitespace-nowrap',
      render: (check) => formatDateTime(check.created_at),
    },
    {
      key: 'finished',
      header: t('answers.checks.finished'),
      className: 'whitespace-nowrap',
      render: (check) => formatDateTime(check.finished_at),
    },
  ];
  return (
    <DataTable
      caption={t('answers.checks.caption')}
      columns={columns}
      rows={checks}
      rowKey={(check) => check.id}
      empty={<EmptyState title={t('answers.checks.empty')}>{t('answers.checks.emptyText')}</EmptyState>}
    />
  );
}

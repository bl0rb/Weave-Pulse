'use client';

import type { ReactNode } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { useBotOptions } from '@/components/overview/use-bot-options';
import { StateBadge } from '@/components/ui/badge';
import { PagedTable, type Column } from '@/components/ui/data-table';
import { FilterBar, SelectFilter } from '@/components/ui/filter-bar';
import { Page, Panel } from '@/components/ui/page';
import { EmptyState } from '@/components/ui/states';
import { Term } from '@/components/ui/term';
import { useI18n } from '@/i18n/provider';
import { collectionLabels } from '@/lib/collections';
import { NO_VALUE } from '@/lib/format';
import { pulse } from '@/lib/pulse-browser';
import type { AnswerSummary, Outcome, Rating } from '@/lib/pulse-types';
import { useCursorPages } from '@/lib/use-cursor-pages';
import { useFilters } from '@/lib/use-filters';
import { answerHref } from './answer-links';
import { useTerm } from './values';

const PAGE_SIZE = 25;
const OUTCOMES: readonly Outcome[] = ['answered', 'clarify', 'no_context', 'refused', 'other'];
const RATINGS: readonly Rating[] = ['helpful', 'wrong', 'outdated'];
const RATING_FILTERS = [...RATINGS, 'negative'] as const;

function CitedSources({ answer }: { answer: AnswerSummary }) {
  const { t, formatNumber } = useI18n();
  const total = formatNumber(answer.source_count);
  if (answer.source_count === 0) return <>{answer.status === 'completed' ? total : NO_VALUE}</>;
  if (!answer.citation_known) return <>{t('answers.table.citedUnknown', { total })}</>;
  return <>{t('answers.table.citedOf', { cited: formatNumber(answer.cited_source_count), total })}</>;
}

function TwoLines({ main, children }: { main: ReactNode; children: ReactNode }) {
  return (
    <>
      <span className="block">{main}</span>
      <span className="block text-[12px] text-[var(--muted)]">{children}</span>
    </>
  );
}

export function AnswersView() {
  const { t, formatDateTime, formatDuration } = useI18n();
  const term = useTerm();
  const searchParams = useSearchParams();
  const search = searchParams.toString();
  const { filters, query, setFilters, setParam, resetFilters } = useFilters();
  const botOptions = useBotOptions(query);
  const outcome = OUTCOMES.find((option) => option === searchParams.get('outcome')) ?? null;
  const rating = RATING_FILTERS.find((option) => option === searchParams.get('rating')) ?? null;
  const listQuery = { ...query, outcome: outcome ?? undefined, rating: rating ?? undefined, limit: PAGE_SIZE };
  const pages = useCursorPages(JSON.stringify(listQuery), (cursor, signal) =>
    pulse.listAnswers({ ...listQuery, cursor }, signal),
  );

  const columns: Column<AnswerSummary>[] = [
    {
      key: 'time',
      header: t('answers.table.time'),
      className: 'whitespace-nowrap',
      render: (answer) => (
        <TwoLines
          main={
            <Link className="pulse-table-link" href={answerHref(answer, search)} prefetch={false}>
              {formatDateTime(answer.occurred_at)}
            </Link>
          }
        >
          {term('common.channel', answer.channel)}
          {answer.is_benchmark && (
            <>
              {' · '}
              <span className="font-semibold text-[var(--proc)]">{t('answers.benchmark')}</span>
            </>
          )}
          {answer.conflict && (
            <>
              {' · '}
              <span className="font-semibold text-[var(--warn)]">{t('answers.conflict')}</span>
            </>
          )}
        </TwoLines>
      ),
    },
    {
      key: 'bot',
      header: t('answers.table.botAndCollections'),
      className: 'min-w-[150px] [overflow-wrap:anywhere]',
      render: (answer) => (
        <TwoLines main={answer.bot_id}>{collectionLabels(answer.collection_scope, t) || NO_VALUE}</TwoLines>
      ),
    },
    {
      key: 'outcome',
      header: t('answers.table.outcome'),
      render: (answer) =>
        answer.status === 'completed' && answer.outcome ? (
          <StateBadge kind="outcome" value={answer.outcome} />
        ) : (
          <StateBadge kind="answerStatus" value={answer.status} />
        ),
    },
    {
      key: 'rating',
      header: t('answers.table.rating'),
      render: (answer) => <StateBadge kind="rating" value={answer.feedback.rating} />,
    },
    {
      key: 'cited',
      header: <Term hint={t('common.hint.citedSources')}>{t('answers.table.cited')}</Term>,
      numeric: true,
      render: (answer) => <CitedSources answer={answer} />,
    },
    {
      key: 'duration',
      header: <Term hint={t('common.hint.latency')}>{t('answers.table.duration')}</Term>,
      numeric: true,
      render: (answer) => formatDuration(answer.duration_ms),
    },
  ];

  return (
    <Page title={t('answers.title')} description={t('answers.description')}>
      <FilterBar filters={filters} onChange={setFilters} onReset={resetFilters} botOptions={botOptions}>
        <SelectFilter
          label={t('answers.filter.outcome')}
          value={outcome}
          options={OUTCOMES.map((value) => ({ value, label: t(`common.outcome.${value}`) }))}
          onChange={(value) => setParam('outcome', value)}
        />
        <SelectFilter
          label={t('answers.filter.rating')}
          value={rating}
          options={RATING_FILTERS.map((value) => ({
            value,
            label: value === 'negative' ? t('answers.filter.negative') : t(`common.rating.${value}`),
          }))}
          onChange={(value) => setParam('rating', value)}
        />
      </FilterBar>
      <Panel>
        <PagedTable
          caption={t('answers.table.caption')}
          pages={pages}
          columns={columns}
          rowKey={(answer) => `${answer.installation_id}/${answer.answer_id}`}
          empty={<EmptyState title={t('answers.table.empty')}>{t('answers.table.emptyText')}</EmptyState>}
        />
      </Panel>
    </Page>
  );
}

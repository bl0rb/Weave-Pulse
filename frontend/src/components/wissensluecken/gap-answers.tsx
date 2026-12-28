'use client';

import Link from 'next/link';
import { CircleCheck } from 'lucide-react';
import { useSearchParams } from 'next/navigation';
import { answerHref } from '@/components/antworten/answer-links';
import { StateBadge } from '@/components/ui/badge';
import { PagedTable } from '@/components/ui/data-table';
import { EmptyState } from '@/components/ui/states';
import { hasMessage } from '@/i18n/messages';
import { useI18n } from '@/i18n/provider';
import { collectionLabels } from '@/lib/collections';
import type { AnswerSummary } from '@/lib/pulse-types';
import type { CursorPages } from '@/lib/use-cursor-pages';

function Rating({ feedback }: Pick<AnswerSummary, 'feedback'>) {
  const { t } = useI18n();
  const reason = feedback.reason_code;
  const key = `common.reason.${reason}`;
  return (
    <>
      <StateBadge kind="rating" value={feedback.rating} />
      {reason && (
        <span className="block text-[12px] text-[var(--muted)]">{hasMessage(key) ? t(key) : reason}</span>
      )}
    </>
  );
}

export function GapAnswers({ caption, pages }: { caption: string; pages: CursorPages<AnswerSummary> }) {
  const { t, formatDateTime, formatNumber } = useI18n();
  const search = useSearchParams().toString();
  return (
    <PagedTable
      caption={caption}
      pages={pages}
      rowKey={(answer) => `${answer.installation_id}/${answer.answer_id}`}
      empty={
        <EmptyState title={t('gaps.answers.empty')} icon={CircleCheck}>
          {t('gaps.answers.emptyHint')}
        </EmptyState>
      }
      columns={[
        {
          key: 'time',
          header: t('gaps.answers.time'),
          render: (answer) => {
            const time = formatDateTime(answer.occurred_at);
            return (
              <Link
                href={answerHref(answer, search)}
                className="pulse-table-link"
                aria-label={t('gaps.answers.open', { time })}
                prefetch={false}
              >
                {time}
              </Link>
            );
          },
        },
        { key: 'bot', header: t('gaps.answers.bot'), render: (answer) => answer.bot_id },
        {
          key: 'collections',
          header: t('gaps.answers.collections'),
          render: (answer) => collectionLabels(answer.collection_scope, t),
        },
        {
          key: 'outcome',
          header: t('gaps.answers.outcome'),
          render: (answer) => <StateBadge kind="outcome" value={answer.outcome} />,
        },
        {
          key: 'rating',
          header: t('gaps.answers.rating'),
          render: (answer) => <Rating feedback={answer.feedback} />,
        },
        {
          key: 'sources',
          header: t('gaps.answers.sources'),
          numeric: true,
          render: (answer) => formatNumber(answer.source_count),
        },
      ]}
    />
  );
}

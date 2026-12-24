'use client';

import { useState, type ReactNode } from 'react';
import { Eye, EyeOff } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Panel } from '@/components/ui/page';
import { EmptyState, ErrorState, LoadingState } from '@/components/ui/states';
import { useI18n } from '@/i18n/provider';
import { pulse } from '@/lib/pulse-browser';
import type { AnswerCheck, AnswerDetail, AnswerPassage } from '@/lib/pulse-types';
import { useResource } from '@/lib/use-resource';
import { checkMethod } from './answer-tables';

type ContentReference = Pick<AnswerDetail, 'answer_id' | 'installation_id' | 'profile' | 'content_erased_at'>;

const TEXT_CLASS = 'm-0 whitespace-pre-wrap text-[14px] leading-relaxed text-[var(--ink)] [overflow-wrap:anywhere]';

function ContentBlock({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="grid gap-1.5">
      <h3 className="m-0 text-[13px] font-semibold text-[var(--muted)]">{title}</h3>
      {children}
    </section>
  );
}

function Passage({ passage }: { passage: AnswerPassage }) {
  const label = [passage.citation_id, passage.source_job_id].filter(Boolean).join(' · ');
  return (
    <li className="grid gap-1 border-l-2 border-[var(--line-2)] pl-3">
      {label && <span className="text-[12px] text-[var(--muted)] [overflow-wrap:anywhere]">{label}</span>}
      <p className={TEXT_CLASS}>{passage.text}</p>
    </li>
  );
}

function checkText(check: AnswerCheck): string | null {
  const result =
    check.result === null || check.result === undefined
      ? null
      : typeof check.result === 'string'
        ? check.result
        : JSON.stringify(check.result, null, 2);
  return [check.reason, result].filter(Boolean).join('\n\n') || null;
}

function RevealedContent({ answer }: { answer: ContentReference }) {
  const { t } = useI18n();
  const { data, error, loading, reload } = useResource(`${answer.installation_id}/${answer.answer_id}`, (signal) =>
    pulse.getAnswer(answer.answer_id, { installation_id: answer.installation_id, include_content: true }, signal),
  );
  if (error) return <ErrorState error={error} onRetry={reload} />;
  if (loading || !data) return <LoadingState />;

  const { question, answer: text, passages = [], feedback_text: comments = {} } = data.content ?? {};
  const revisions = Object.entries(comments).sort(([left], [right]) => Number(right) - Number(left));
  const checked = data.checks.flatMap((check) => {
    const details = checkText(check);
    return details ? [{ check, details }] : [];
  });
  if (!question && !text && passages.length === 0 && revisions.length === 0 && checked.length === 0) {
    return <EmptyState title={t('answers.content.empty')}>{t('answers.content.emptyText')}</EmptyState>;
  }
  return (
    <div className="grid gap-5 px-5 py-4">
      {question && (
        <ContentBlock title={t('answers.content.question')}>
          <p className={TEXT_CLASS}>{question}</p>
        </ContentBlock>
      )}
      {text && (
        <ContentBlock title={t('answers.content.answer')}>
          <p className={TEXT_CLASS}>{text}</p>
        </ContentBlock>
      )}
      {passages.length > 0 && (
        <ContentBlock title={t('answers.content.passages')}>
          <ol className="m-0 grid list-none gap-3 p-0">
            {passages.map((passage, index) => (
              <Passage key={index} passage={passage} />
            ))}
          </ol>
        </ContentBlock>
      )}
      {revisions.map(([revision, comment]) => (
        <ContentBlock key={revision} title={t('answers.content.feedback', { revision })}>
          <p className={TEXT_CLASS}>{comment}</p>
        </ContentBlock>
      ))}
      {checked.map(({ check, details }) => (
        <ContentBlock key={check.id} title={t('answers.content.check', { method: checkMethod(check) })}>
          <p className={TEXT_CLASS}>{details}</p>
        </ContentBlock>
      ))}
    </div>
  );
}

export function AnswerContentPanel({ answer }: { answer: ContentReference }) {
  const { t, formatDateTime } = useI18n();
  const [revealed, setRevealed] = useState(false);
  const Icon = revealed ? EyeOff : Eye;
  const status = answer.content_erased_at
    ? t('answers.content.erased', { date: formatDateTime(answer.content_erased_at) })
    : answer.profile === 'quality'
      ? t('answers.content.qualityProfile')
      : t('answers.content.hidden');
  return (
    <Panel
      title={t('answers.content.title')}
      hint={t('answers.content.hint')}
      actions={
        <Button
          type="button"
          variant="outline"
          size="sm"
          aria-expanded={revealed}
          onClick={() => setRevealed((value) => !value)}
        >
          <Icon size={15} aria-hidden="true" />
          {t(revealed ? 'answers.content.hide' : 'answers.content.reveal')}
        </Button>
      }
    >
      {revealed ? (
        <RevealedContent answer={answer} />
      ) : (
        <p className="m-0 px-5 py-4 text-[14px] text-[var(--muted)]">{status}</p>
      )}
    </Panel>
  );
}

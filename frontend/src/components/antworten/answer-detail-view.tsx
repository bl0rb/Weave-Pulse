'use client';

import type { ReactNode } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { SearchX } from 'lucide-react';
import { BackLink } from '@/components/back-link';
import { runPath } from '@/components/benchmarks/model';
import { ScopeGate } from '@/components/shell/view-gate';
import { Badge, StateBadge } from '@/components/ui/badge';
import { Facts, Page, Panel } from '@/components/ui/page';
import { EmptyState, ErrorState, LoadingState, Notice } from '@/components/ui/states';
import { Term } from '@/components/ui/term';
import { useI18n } from '@/i18n/provider';
import { collectionLabels } from '@/lib/collections';
import { NO_VALUE } from '@/lib/format';
import { pulse } from '@/lib/pulse-browser';
import { PulseApiError } from '@/lib/pulse-error';
import type { AnswerDetail } from '@/lib/pulse-types';
import { useSession } from '@/lib/session-context';
import { useResource } from '@/lib/use-resource';
import { isUuid } from '@/lib/uuid';
import { AnswerContentPanel } from './answer-content';
import { answersHref, requestedInstallation } from './answer-links';
import { ChecksTable, FeedbackTable, SourcesTable } from './answer-tables';
import { Code, useTerm } from './values';

type Fact = { key: string; label: string; value: ReactNode };

const factIf = (present: unknown, fact: Fact): Fact[] => (present ? [fact] : []);

function ResultPanel({ answer }: { answer: AnswerDetail }) {
  const { t } = useI18n();
  const term = useTerm();
  return (
    <Panel title={t('answers.result.title')}>
      <Facts
        items={[
          {
            key: 'status',
            label: t('answers.result.status'),
            value: <StateBadge kind="answerStatus" value={answer.status} />,
          },
          {
            key: 'outcome',
            label: t('answers.result.outcome'),
            value: <StateBadge kind="outcome" value={answer.outcome} />,
          },
          ...factIf(answer.guard_reason, {
            key: 'guard',
            label: t('answers.result.guard'),
            value: term('answers.guard', answer.guard_reason),
          }),
          ...factIf(answer.error_code, {
            key: 'error',
            label: t('answers.result.error'),
            value: term('answers.errorCode', answer.error_code),
          }),
          ...factIf(answer.stage, {
            key: 'stage',
            label: t('answers.result.stage'),
            value: term('answers.stage', answer.stage),
          }),
          {
            key: 'rating',
            label: t('answers.result.rating'),
            value: <StateBadge kind="rating" value={answer.feedback.rating} />,
          },
          ...factIf(answer.feedback.reason_code, {
            key: 'reason',
            label: t('answers.result.reason'),
            value: term('common.reason', answer.feedback.reason_code),
          }),
          { key: 'channel', label: t('answers.result.channel'), value: term('common.channel', answer.channel) },
          { key: 'bot', label: t('answers.result.bot'), value: answer.bot_id },
          { key: 'botVersion', label: t('answers.result.botVersion'), value: <Code>{answer.bot_version}</Code> },
          { key: 'model', label: t('answers.result.model'), value: answer.model ?? NO_VALUE },
          { key: 'index', label: t('answers.result.indexVersion'), value: <Code>{answer.index_version}</Code> },
          {
            key: 'collections',
            label: t('answers.result.collections'),
            value: collectionLabels(answer.collection_scope, t) || NO_VALUE,
          },
        ]}
      />
    </Panel>
  );
}

function UsagePanel({ answer }: { answer: AnswerDetail }) {
  const { t, formatDuration, formatNumber } = useI18n();
  const { input_tokens: input, output_tokens: output, retrieval } = answer;
  return (
    <Panel title={t('answers.usage.title')}>
      <Facts
        items={[
          { key: 'duration', label: <Term hint={t('common.hint.latency')}>{t('answers.usage.duration')}</Term>, value: formatDuration(answer.duration_ms) },
          { key: 'ttft', label: <Term hint={t('common.hint.ttft')}>{t('answers.usage.ttft')}</Term>, value: formatDuration(answer.ttft_ms) },
          { key: 'input', label: <Term hint={t('common.hint.inputTokens')}>{t('answers.usage.input')}</Term>, value: formatNumber(input) },
          { key: 'output', label: <Term hint={t('common.hint.outputTokens')}>{t('answers.usage.output')}</Term>, value: formatNumber(output) },
          {
            key: 'total',
            label: t('answers.usage.total'),
            value: formatNumber(input === null || output === null ? null : input + output),
          },
          { key: 'results', label: t('answers.usage.results'), value: formatNumber(retrieval.result_count) },
          { key: 'scorer', label: t('answers.usage.scorer'), value: retrieval.scorer ?? NO_VALUE },
        ]}
      />
    </Panel>
  );
}

function BenchmarkRun({ runId }: { runId: string }) {
  const { can } = useSession();
  if (!can('eval:run') || !isUuid(runId)) return <Code>{runId}</Code>;
  return (
    <Link className="pulse-table-link" href={runPath(runId)}>
      <Code>{runId}</Code>
    </Link>
  );
}

function TechnicalPanel({ answer }: { answer: AnswerDetail }) {
  const { t, formatDateTime } = useI18n();
  const term = useTerm();
  return (
    <Panel title={t('answers.technical.title')}>
      <Facts
        items={[
          { key: 'id', label: t('answers.technical.answerId'), value: <Code>{answer.answer_id}</Code> },
          { key: 'installation', label: t('answers.technical.installation'), value: answer.installation_id },
          { key: 'occurred', label: t('answers.technical.occurred'), value: formatDateTime(answer.occurred_at) },
          { key: 'received', label: t('answers.technical.received'), value: formatDateTime(answer.received_at) },
          { key: 'updated', label: t('answers.technical.updated'), value: formatDateTime(answer.updated_at) },
          { key: 'profile', label: t('answers.technical.profile'), value: term('answers.profile', answer.profile) },
          { key: 'schema', label: t('answers.technical.schema'), value: answer.schema_version },
          { key: 'trace', label: t('answers.technical.trace'), value: <Code>{answer.trace_id}</Code> },
          ...factIf(answer.run_id, {
            key: 'run',
            label: t('answers.technical.run'),
            value: <BenchmarkRun runId={answer.run_id ?? ''} />,
          }),
          ...factIf(answer.query_id, {
            key: 'query',
            label: t('answers.technical.query'),
            value: <Code>{answer.query_id}</Code>,
          }),
          ...factIf(answer.conflict_event_ids.length, {
            key: 'conflicts',
            label: t('answers.technical.conflictEvents'),
            value: <Code>{answer.conflict_event_ids.join(', ')}</Code>,
          }),
        ]}
      />
    </Panel>
  );
}

function AnswerPanels({ answer }: { answer: AnswerDetail }) {
  const { t } = useI18n();
  const count = answer.sources.length;
  const sourceHint = [
    t('answers.sources.count', { count }),
    count > 0 && !answer.citation_known && t('answers.sources.citationUnknown'),
  ];
  return (
    <>
      {answer.conflict && <Notice>{t('answers.detail.conflictNotice')}</Notice>}
      <ResultPanel answer={answer} />
      <UsagePanel answer={answer} />
      <Panel title={t('answers.sources.title')} hint={count > 0 ? sourceHint.filter(Boolean).join(', ') : undefined}>
        <SourcesTable sources={answer.sources} />
      </Panel>
      <ScopeGate scope="content:read">
        <AnswerContentPanel key={`${answer.installation_id}/${answer.answer_id}`} answer={answer} />
      </ScopeGate>
      <Panel title={t('answers.feedback.title')}>
        <FeedbackTable feedback={answer.feedback} />
      </Panel>
      <Panel
        title={t('answers.checks.title')}
        actions={answer.check_status && <StateBadge kind="checkStatus" value={answer.check_status} />}
      >
        <ChecksTable checks={answer.checks} />
      </Panel>
      <TechnicalPanel answer={answer} />
    </>
  );
}

export function AnswerDetailView({ answerId }: { answerId: string }) {
  const { t, formatDateTime } = useI18n();
  const searchParams = useSearchParams();
  const installationId = requestedInstallation(searchParams);
  const { data, error, reload } = useResource(JSON.stringify([answerId, installationId]), (signal) =>
    pulse.getAnswer(answerId, { installation_id: installationId }, signal),
  );
  const answer = data?.answer_id === answerId.toLowerCase() ? data : undefined;
  const notFound = error instanceof PulseApiError && error.status === 404;

  return (
    <Page
      title={t('answers.detail.title')}
      description={answer && !error ? `${answer.bot_id} · ${formatDateTime(answer.occurred_at)}` : undefined}
      actions={
        answer &&
        !error && (
          <>
            {answer.is_benchmark && <Badge tone="working">{t('answers.benchmark')}</Badge>}
            {answer.conflict && <Badge tone="warning">{t('answers.conflict')}</Badge>}
          </>
        )
      }
    >
      <BackLink fallbackHref={answersHref(searchParams.toString())} fallbackLabel={t('answers.back')} />
      {notFound ? (
        <Panel>
          <EmptyState icon={SearchX} title={t('answers.detail.notFound')}>
            {t('answers.detail.notFoundText')}
          </EmptyState>
        </Panel>
      ) : error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : answer ? (
        <AnswerPanels answer={answer} />
      ) : (
        <LoadingState />
      )}
    </Page>
  );
}

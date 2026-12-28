'use client';

import type { ReactNode } from 'react';
import { Lock } from 'lucide-react';
import { ScopeGate, ViewGate } from '@/components/shell/view-gate';
import { StateBadge } from '@/components/ui/badge';
import { Page, Panel } from '@/components/ui/page';
import { EmptyState } from '@/components/ui/states';
import { Term } from '@/components/ui/term';
import { hasMessage } from '@/i18n/messages';
import { useI18n, type Translate } from '@/i18n/provider';
import type { Formatters } from '@/lib/format';
import type { RunSummary, Scope } from '@/lib/pulse-types';
import { caseErrorParts, metricLabel, rankMetricKeys } from './model';

export function messageOr(t: Translate, key: string, fallback: string): string {
  return hasMessage(key) ? t(key) : fallback;
}

export function measurementLabel(t: Translate, name: string): string {
  return messageOr(t, `benchmarks.measurement.${name}`, name);
}

export function versionLabel(t: Translate, name: string): string {
  return messageOr(t, `benchmarks.version.${name}`, name);
}

export function caseErrorText(t: Translate, error: string | null): string {
  return caseErrorParts(error)
    .map(({ call, code, status }) => {
      const message = messageOr(t, `benchmarks.caseError.${code}`, code);
      const text = status ? t('benchmarks.caseError.withStatus', { message, status }) : message;
      return call ? `${measurementLabel(t, call)}: ${text}` : text;
    })
    .join('; ');
}

export function metricHint(t: Translate, key: string, perQuestion = false): string {
  if (key === 'hit@1') return t(perQuestion ? 'common.hint.hit1One' : 'common.hint.hit1');
  if (key === 'mrr') return t(perQuestion ? 'common.hint.mrrOne' : 'common.hint.mrr');
  if (key === 'outcome_accuracy') return t('common.hint.outcomeAccuracy');
  const k = Number(key.slice('recall@'.length));
  return k === 1 ? t('common.hint.recallFirst') : t('common.hint.recall', { k });
}

export function MetricTerm({ metric, perQuestion }: { metric: string; perQuestion?: boolean }) {
  const { t } = useI18n();
  return <Term hint={metricHint(t, metric, perQuestion)}>{metricLabel(metric)}</Term>;
}

export function formatScore(format: Formatters, key: string, value: number | null | undefined): string {
  return key === 'mrr' ? format.formatNumber(value, { maximumFractionDigits: 3 }) : format.formatPercent(value);
}

export function formatScoreDelta(format: Formatters, key: string, delta: number | null | undefined): string {
  return key === 'mrr'
    ? format.formatNumber(delta, { maximumFractionDigits: 3, signDisplay: 'exceptZero' })
    : format.formatPercentagePoints(delta);
}

export function runLabel(format: Formatters, run: Pick<RunSummary, 'created_at' | 'bot_id' | 'version'>): string {
  return `${format.formatDateTime(run.created_at)} · v${run.version} · ${run.bot_id}`;
}

export function Delta({ metric, value }: { metric: string; value: number | null }) {
  const format = useI18n();
  const color = !value ? 'var(--muted)' : value > 0 ? 'var(--ok)' : 'var(--err)';
  return (
    <span className="font-semibold" style={{ color }}>
      {formatScoreDelta(format, metric, value)}
    </span>
  );
}

export function ScoreList({ metrics }: { metrics: Record<string, unknown> }) {
  const format = useI18n();
  return (
    <span className="flex flex-wrap gap-x-4 gap-y-1">
      {rankMetricKeys(metrics).map((key) => (
        <span key={key} className="whitespace-nowrap">
          <span className="text-[var(--muted)]">
            <MetricTerm metric={key} perQuestion />
          </span>{' '}
          <strong>{formatScore(format, key, metrics[key] as number)}</strong>
        </span>
      ))}
    </span>
  );
}

export function OutcomeChange({ before, after }: { before: string | null; after: string | null }) {
  if (before === after) return <StateBadge kind="outcome" value={after} />;
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <StateBadge kind="outcome" value={before} />
      <span aria-hidden="true">→</span>
      <StateBadge kind="outcome" value={after} />
    </span>
  );
}

export function BenchmarkScope({ scope, children }: { scope: Scope; children: ReactNode }) {
  const { t } = useI18n();
  return (
    <ViewGate view="benchmarks">
      <ScopeGate
        scope={scope}
        fallback={
          <Page title={t('benchmarks.title')}>
            <Panel>
              <EmptyState icon={Lock} title={t('chrome.gate.title')}>
                {t('chrome.gate.text', { scopes: scope })}
              </EmptyState>
            </Panel>
          </Page>
        }
      >
        {children}
      </ScopeGate>
    </ViewGate>
  );
}

'use client';

import type { ReactNode } from 'react';
import { Badge } from '@/components/ui/badge';
import { hasMessage } from '@/i18n/messages';
import { useI18n } from '@/i18n/provider';
import { NO_VALUE } from '@/lib/format';

type Vocabulary =
  | 'common.channel'
  | 'common.reason'
  | 'answers.guard'
  | 'answers.errorCode'
  | 'answers.stage'
  | 'answers.profile'
  | 'answers.action'
  | 'answers.feedbackState';

export function useTerm() {
  const { t } = useI18n();
  return (vocabulary: Vocabulary, value: string | null | undefined) => {
    if (!value) return NO_VALUE;
    const key = `${vocabulary}.${value}`;
    return hasMessage(key) ? t(key) : value;
  };
}

export function Code({ children }: { children: string | null | undefined }) {
  if (!children) return <>{NO_VALUE}</>;
  return <code className="font-mono text-[12.5px] [overflow-wrap:anywhere]">{children}</code>;
}

export function YesNo({ value }: { value: boolean | null }) {
  const { t } = useI18n();
  if (value === null) return <span className="text-[var(--muted)]">{t('common.unknown')}</span>;
  return value ? (
    <Badge tone="success">{t('common.yes')}</Badge>
  ) : (
    <span className="text-[var(--muted)]">{t('common.no')}</span>
  );
}

function metadataText(value: unknown): ReactNode {
  if (Array.isArray(value)) return value.map((item) => metadataText(item)).join(', ') || NO_VALUE;
  if (value === null || value === undefined || value === '') return NO_VALUE;
  return typeof value === 'object' ? JSON.stringify(value) : String(value);
}

export function MetadataList({ metadata }: { metadata: Record<string, unknown> }) {
  const entries = Object.entries(metadata);
  if (entries.length === 0) return <>{NO_VALUE}</>;
  return (
    <dl className="m-0 grid min-w-[180px] gap-0.5 text-[12.5px]">
      {entries.map(([key, value]) => (
        <div key={key} className="[overflow-wrap:anywhere]">
          <dt className="inline text-[var(--muted)]">{key}: </dt>
          <dd className="m-0 inline">{metadataText(value)}</dd>
        </div>
      ))}
    </dl>
  );
}

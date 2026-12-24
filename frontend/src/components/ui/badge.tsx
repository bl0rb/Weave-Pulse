'use client';

import type { ReactNode } from 'react';
import { hasMessage } from '@/i18n/messages';
import { useI18n } from '@/i18n/provider';
import { NO_VALUE } from '@/lib/format';

export type BadgeTone = 'neutral' | 'working' | 'warning' | 'success' | 'error';

export function Badge({ tone = 'neutral', children }: { tone?: BadgeTone; children: ReactNode }) {
  return <span className={`portal-badge portal-badge-${tone}`}>{children}</span>;
}

const TONES = {
  answerStatus: { completed: 'success', failed: 'error', cancelled: 'neutral' },
  outcome: { answered: 'success', clarify: 'working', no_context: 'warning', refused: 'error', other: 'neutral' },
  rating: { helpful: 'success', wrong: 'error', outdated: 'warning' },
  runStatus: { queued: 'neutral', running: 'working', completed: 'success', failed: 'error', cancelled: 'neutral' },
  runResult: { pass: 'success', regression: 'error', inconclusive: 'warning' },
  caseStatus: { regressed: 'error', incomplete: 'warning', improved: 'success', unchanged: 'neutral' },
  checkStatus: { pending: 'neutral', running: 'working', completed: 'success', failed: 'error' },
} satisfies Record<string, Record<string, BadgeTone>>;

export type StateKind = keyof typeof TONES;

export function StateBadge({ kind, value }: { kind: StateKind; value: string | null | undefined }) {
  const { t } = useI18n();
  if (!value) return <span className="text-[var(--muted)]">{NO_VALUE}</span>;
  const tones: Record<string, BadgeTone> = TONES[kind];
  const key = `common.${kind}.${value}`;
  return <Badge tone={Object.hasOwn(tones, value) ? tones[value] : 'neutral'}>{hasMessage(key) ? t(key) : value}</Badge>;
}

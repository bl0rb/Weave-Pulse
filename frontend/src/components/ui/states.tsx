'use client';

import type { ReactNode } from 'react';
import { Inbox, LoaderCircle, RefreshCw, type LucideIcon } from 'lucide-react';
import { useI18n } from '@/i18n/provider';
import { describeError } from '@/lib/describe-error';
import { Button } from './button';

export function Notice({
  children,
  tone = 'neutral',
  action,
}: {
  children: ReactNode;
  tone?: 'neutral' | 'error';
  action?: ReactNode;
}) {
  const error = tone === 'error';
  return (
    <div className={`portal-notice ${error ? 'portal-notice-error' : ''}`} role={error ? 'alert' : 'status'}>
      <span>{children}</span>
      {action}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useI18n();
  return (
    <Notice
      tone="error"
      action={
        onRetry && (
          <Button type="button" variant="outline" size="sm" onClick={onRetry}>
            <RefreshCw size={14} aria-hidden="true" />
            {t('common.retry')}
          </Button>
        )
      }
    >
      {describeError(error, t)}
    </Notice>
  );
}

export function EmptyState({
  title,
  children,
  action,
  icon: Icon = Inbox,
}: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  icon?: LucideIcon;
}) {
  return (
    <div className="portal-empty">
      <Icon size={28} aria-hidden="true" />
      <h3>{title}</h3>
      {children && <p>{children}</p>}
      {action}
    </div>
  );
}

export function LoadingState({ label }: { label?: string }) {
  const { t } = useI18n();
  return (
    <div role="status" className="portal-loading flex items-center gap-2">
      <LoaderCircle className="h-4 w-4 animate-spin text-[var(--accent)]" aria-hidden="true" />
      {label ?? t('common.loading')}
    </div>
  );
}

export function Skeleton({ width = '100%' }: { width?: string }) {
  return <span className="pulse-skeleton" style={{ width }} aria-hidden="true" />;
}

'use client';

import type { CSSProperties, ReactNode } from 'react';
import Link from 'next/link';
import { ArrowRight, EyeOff } from 'lucide-react';
import { useI18n } from '@/i18n/provider';
import { NO_VALUE } from '@/lib/format';
import { useSession } from '@/lib/session-context';
import { Skeleton } from './states';

export function KpiGrid({ children, label }: { children: ReactNode; label?: string }) {
  return (
    <div className="portal-tiles" role="group" aria-label={label}>
      {children}
    </div>
  );
}

export function KpiCard({
  label,
  value,
  n,
  suppressed = false,
  loading = false,
  hint,
  href,
  color,
}: {
  label: ReactNode;
  value: string | null;
  n?: number | null;
  suppressed?: boolean;
  loading?: boolean;
  hint?: ReactNode;
  href?: string;
  color?: string;
}) {
  const { t, formatNumber } = useI18n();
  const empty = !suppressed && value === null;
  const sample = n === null || n === undefined ? null : t('common.kpi.sample', { n: formatNumber(n) });
  const note = suppressed
    ? <SuppressedNote />
    : empty
      ? t('common.kpi.noData')
      : sample;

  const body = (
    <>
      <span className="portal-tile-label">{label}</span>
      {loading ? (
        <span className="pulse-tile-value">
          <Skeleton width="60%" />
        </span>
      ) : (
        <span className="pulse-tile-value" data-state={suppressed ? 'suppressed' : empty ? 'empty' : 'value'}>
          {suppressed ? (
            <>
              <EyeOff size={16} aria-hidden="true" />
              {t('common.suppressed')}
            </>
          ) : (
            (value ?? NO_VALUE)
          )}
        </span>
      )}
      {!loading && (note || hint || href) && (
        <small>
          {note}
          {note && hint ? ' · ' : null}
          {hint}
          {href && <ArrowRight size={14} aria-hidden="true" />}
        </small>
      )}
    </>
  );

  const style = color ? ({ '--c': color } as CSSProperties) : undefined;
  return href ? (
    <Link href={href} className="portal-tile" style={style}>
      {body}
    </Link>
  ) : (
    <div className="portal-tile" style={style} aria-busy={loading || undefined}>
      {body}
    </div>
  );
}

function SuppressedNote() {
  const { t } = useI18n();
  return <>{t('common.suppressed.note', { min: useSession().me.min_group_size })}</>;
}

export function SuppressedValue({ size = 14 }: { size?: number }) {
  const { t } = useI18n();
  const min = useSession().me.min_group_size;
  return (
    <span className="pulse-suppressed" title={t('common.suppressed.hint', { min })}>
      <EyeOff size={size} aria-hidden="true" />
      {t('common.suppressed')}
    </span>
  );
}

'use client';

import type { ReactNode } from 'react';
import { SuppressedValue } from '@/components/ui/kpi-card';
import { Skeleton } from '@/components/ui/states';
import { Term } from '@/components/ui/term';
import { useI18n } from '@/i18n/provider';
import { NO_VALUE } from '@/lib/format';
import { useSession } from '@/lib/session-context';
import type { Metric } from './metrics';

export type FormatMetric = (value: number) => string;

export function MetricCell({ metric, format, n }: { metric: Metric; format: FormatMetric; n?: number | null }) {
  const { t, formatNumber } = useI18n();
  if (metric.state === 'suppressed') return <SuppressedValue />;
  if (metric.state === 'empty') return <>{NO_VALUE}</>;
  return (
    <>
      {format(metric.value)}
      {n !== null && n !== undefined && (
        <span className="block text-xs text-[var(--muted)]">{t('common.kpi.sample', { n: formatNumber(n) })}</span>
      )}
    </>
  );
}

export interface MetricFigure {
  label?: string;
  metric: Metric;
}

export function MetricCard({
  label,
  hint,
  figures,
  format,
  basis,
  className,
}: {
  label: string;
  hint: string;
  figures: readonly MetricFigure[] | null;
  format: FormatMetric;
  basis: ReactNode;
  className?: string;
}) {
  const { t } = useI18n();
  const min = useSession().me.min_group_size;
  const every = (state: Metric['state']) => figures?.every(({ metric }) => metric.state === state) ?? false;
  const suppressed = every('suppressed');
  const empty = every('empty');
  const shown = suppressed || empty ? figures?.slice(0, 1).map(({ metric }) => ({ metric })) : figures;

  return (
    <div
      className={`portal-tile ${className ?? ''}`}
      role="group"
      aria-label={label}
      aria-busy={figures === null || undefined}
    >
      <span className="portal-tile-label">
        <Term hint={hint}>{label}</Term>
      </span>
      {shown ? (
        <>
          <span className="flex flex-wrap gap-x-6">
            {shown.map(({ label: name, metric }: MetricFigure, index) => (
              <span key={name ?? index}>
                <span className="pulse-tile-value" data-state={metric.state}>
                  {metric.state === 'suppressed' ? (
                    <SuppressedValue size={16} />
                  ) : metric.state === 'empty' ? (
                    NO_VALUE
                  ) : (
                    format(metric.value)
                  )}
                </span>
                {name && <small>{name}</small>}
              </span>
            ))}
          </span>
          <small>{suppressed ? t('common.suppressed.note', { min }) : empty ? t('common.kpi.noData') : basis}</small>
        </>
      ) : (
        <span className="pulse-tile-value">
          <Skeleton width="60%" />
        </span>
      )}
    </div>
  );
}

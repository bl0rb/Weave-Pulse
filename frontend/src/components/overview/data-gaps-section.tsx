'use client';

import { Facts, Panel } from '@/components/ui/page';
import { useI18n } from '@/i18n/provider';
import type { AnalyticsSummary } from '@/lib/pulse-types';
import { useSession } from '@/lib/session-context';
import { MetricCell } from './metric-value';
import { countMetric } from './metrics';

export function DataGapsSection({ summary }: { summary: AnalyticsSummary }) {
  const { t, formatNumber } = useI18n();
  const mayReadUnassigned = useSession().can('quality:admin');
  const { pending, orphaned } = summary.data_gaps.feedback_unassigned;
  const counts = [
    { key: 'failed', value: summary.failed },
    { key: 'cancelled', value: summary.cancelled },
    { key: 'pending', value: pending, restricted: !mayReadUnassigned },
    { key: 'orphaned', value: orphaned, restricted: !mayReadUnassigned },
    { key: 'events', value: summary.data_gaps.events_failed, restricted: !mayReadUnassigned },
    { key: 'citation', value: summary.citation_unknown },
    { key: 'rating', value: summary.feedback_unknown_rating },
    { key: 'usage', value: summary.token_usage_unknown },
    { key: 'conflicts', value: summary.conflicts },
  ] as const;

  return (
    <Panel title={t('overview.gaps')} hint={t('overview.gaps.hint')}>
      <Facts
        items={counts.map((item) => {
          const restricted = 'restricted' in item && item.restricted;
          return {
            key: item.key,
            label: t(`overview.gaps.${item.key}`),
            value: (
              <>
                {restricted ? (
                  <span className="text-[var(--muted)]">{t('overview.gaps.restricted')}</span>
                ) : (
                  <MetricCell metric={countMetric(item.value)} format={(value) => formatNumber(value)} />
                )}
                <span className="block text-xs font-normal text-[var(--muted)]">
                  {t(restricted ? 'overview.gaps.restrictedHint' : `overview.gaps.${item.key}Hint`)}
                </span>
              </>
            ),
          };
        })}
      />
    </Panel>
  );
}

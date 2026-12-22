'use client';

import { useSearchParams } from 'next/navigation';
import { RefreshCw } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { FilterBar, SelectFilter } from '@/components/ui/filter-bar';
import { Page, Panel } from '@/components/ui/page';
import { EmptyState, ErrorState, LoadingState } from '@/components/ui/states';
import { hasMessage } from '@/i18n/messages';
import { useI18n } from '@/i18n/provider';
import { defaultGranularity } from '@/lib/filters';
import { pulse } from '@/lib/pulse-browser';
import type { AnalyticsQuery, AnalyticsSummary, GroupBy } from '@/lib/pulse-types';
import { useFilters } from '@/lib/use-filters';
import { useResource } from '@/lib/use-resource';
import { DataGapsSection } from './data-gaps-section';
import { GroupSection } from './group-section';
import { KpiSection } from './kpi-section';
import { availableGranularities } from './metrics';
import { TrendSection } from './trend-section';
import { useBotOptions } from './use-bot-options';

const GROUP_OPTIONS: readonly GroupBy[] = ['bot', 'collection', 'metadata'];

function SummaryStatus({ summary }: { summary: AnalyticsSummary }) {
  const { t, formatDateTime } = useI18n();
  const key = `overview.completeness.${summary.completeness}`;
  const hintKey = `${key}Hint`;
  return (
    <div className="portal-context-bar mb-0! gap-y-1!" role="status">
      <span>
        {t('overview.asOf', { time: formatDateTime(summary.as_of) })}
      </span>
      <p>
        <strong>{t('overview.completeness', { value: hasMessage(key) ? t(key) : summary.completeness })}</strong>
        {hasMessage(hintKey) && <span className="text-[var(--muted)]"> · {t(hintKey)}</span>}
      </p>
    </div>
  );
}

export function OverviewView() {
  const { t } = useI18n();
  const params = useSearchParams();
  const { filters, query, setFilters, setParam, resetFilters } = useFilters();

  const granularities = availableGranularities(filters);
  const automatic = defaultGranularity(filters);
  const chosen = granularities.find((option) => option === params.get('granularity')) ?? null;
  const groupBy =
    GROUP_OPTIONS.find(
      (option) => option === params.get('group') && (option !== 'metadata' || filters.metadataKey !== null),
    ) ?? 'bot';

  const request: AnalyticsQuery = { ...query, granularity: chosen ?? automatic, group_by: groupBy };
  const { data, error, loading, reload } = useResource(JSON.stringify(request), (signal) =>
    pulse.analyticsSummary(request, signal),
  );

  const botOptions = useBotOptions(query);

  const summary = error ? undefined : data;
  return (
    <Page
      title={t('overview.title')}
      description={t('overview.description')}
      actions={
        <Button type="button" variant="outline" onClick={reload} disabled={loading}>
          <RefreshCw size={15} aria-hidden="true" />
          {t('overview.refresh')}
        </Button>
      }
    >
      <FilterBar filters={filters} onChange={setFilters} onReset={resetFilters} botOptions={botOptions}>
        <SelectFilter
          label={t('overview.granularity')}
          value={chosen}
          anyLabel={t('overview.granularity.auto', { value: t(`overview.granularity.${automatic}`) })}
          options={granularities.map((value) => ({ value, label: t(`overview.granularity.${value}`) }))}
          onChange={(value) => setParam('granularity', value)}
        />
      </FilterBar>
      {error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : (
        <div
          className={`grid grid-cols-1 gap-[var(--portal-gap)] ${loading && summary ? 'pulse-table-busy' : ''}`}
          aria-busy={loading}
        >
          {summary && <SummaryStatus summary={summary} />}
          <KpiSection summary={summary} />
          {!summary && (
            <Panel>
              <LoadingState />
            </Panel>
          )}
          {summary?.requests === 0 && (
            <Panel>
              <EmptyState title={t('overview.noAnswers')}>{t('overview.noAnswers.text')}</EmptyState>
            </Panel>
          )}
          {summary && summary.requests !== 0 && (
            <>
              {summary.granularity && <TrendSection summary={summary} granularity={summary.granularity} />}
              <GroupSection
                summary={summary}
                groupBy={groupBy}
                metadataKey={filters.metadataKey}
                onGroupByChange={(value) => setParam('group', value === 'bot' ? null : value)}
              />
            </>
          )}
          {summary && <DataGapsSection summary={summary} />}
        </div>
      )}
    </Page>
  );
}

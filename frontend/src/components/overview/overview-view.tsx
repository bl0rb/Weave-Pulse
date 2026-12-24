'use client';

import { useRouter, useSearchParams } from 'next/navigation';
import { RefreshCw } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { FilterBar, SelectFilter } from '@/components/ui/filter-bar';
import { Page, Panel } from '@/components/ui/page';
import { EmptyState, ErrorState, LoadingState, Notice } from '@/components/ui/states';
import { hasMessage } from '@/i18n/messages';
import { useI18n } from '@/i18n/provider';
import { describeError } from '@/lib/describe-error';
import { defaultGranularity } from '@/lib/filters';
import { pulse } from '@/lib/pulse-browser';
import { PulseApiError } from '@/lib/pulse-error';
import type { AnalyticsQuery, AnalyticsSummary, GroupBy } from '@/lib/pulse-types';
import { useFilters } from '@/lib/use-filters';
import { useResource } from '@/lib/use-resource';
import { DataGapsSection } from './data-gaps-section';
import { GroupSection } from './group-section';
import { KpiSection } from './kpi-section';
import { availableGranularities } from './metrics';
import { TrendSection } from './trend-section';
import { useBotOptions } from './use-bot-options';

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
  const router = useRouter();
  const { filters, query, setFilters, setParam, resetFilters, refreshDay } = useFilters();
  const installationKnown = filters.installationId !== null;

  const granularities = availableGranularities(filters);
  const automatic = defaultGranularity(filters);
  const chosen = granularities.find((option) => option === params.get('granularity')) ?? null;
  const groupOptions: GroupBy[] = [
    'bot',
    ...(filters.collection === null ? (['collection'] as const) : []),
    ...(filters.metadataKey === null ? [] : (['metadata'] as const)),
  ];
  const groupBy = groupOptions.find((option) => option === params.get('group')) ?? 'bot';

  const request: AnalyticsQuery = { ...query, granularity: chosen ?? automatic, group_by: groupBy };
  const { data, error, loading, reload } = useResource(installationKnown ? JSON.stringify(request) : null, (signal) =>
    pulse.analyticsSummary(request, signal),
  );

  const botOptions = useBotOptions(query);
  const refresh = () => {
    refreshDay();
    if (installationKnown) reload();
    else router.refresh();
  };
  const tooManyGroups = error instanceof PulseApiError && error.code === 'too_many_group_values';

  const summary = error ? undefined : data;
  return (
    <Page
      title={t('overview.title')}
      description={t('overview.description')}
      actions={
        <Button type="button" variant="outline" onClick={refresh} disabled={loading}>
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
      {!installationKnown ? (
        <Panel>
          <EmptyState title={t('overview.noAnswers')}>{t('overview.noAnswers.text')}</EmptyState>
        </Panel>
      ) : tooManyGroups ? (
        <Notice
          tone="error"
          action={
            <Button type="button" variant="outline" size="sm" onClick={() => setParam('group', null)}>
              {t('overview.groups.useBot')}
            </Button>
          }
        >
          {describeError(error, t)}
        </Notice>
      ) : error ? (
        <ErrorState error={error} onRetry={refresh} />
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
                options={groupOptions}
                collectionFiltered={filters.collection !== null}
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

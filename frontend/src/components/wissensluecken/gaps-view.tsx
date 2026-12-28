'use client';

import { usePathname, useSearchParams } from 'next/navigation';
import { useBotOptions } from '@/components/overview/use-bot-options';
import { Button } from '@/components/ui/button';
import { FilterBar } from '@/components/ui/filter-bar';
import { Page, Panel } from '@/components/ui/page';
import { EmptyState, Notice } from '@/components/ui/states';
import { useI18n } from '@/i18n/provider';
import { collectionLabel } from '@/lib/collections';
import { previousDays, writeFilters } from '@/lib/filters';
import { pulse } from '@/lib/pulse-browser';
import type { AnswerListQuery } from '@/lib/pulse-types';
import { useSession } from '@/lib/session-context';
import { useCursorPages } from '@/lib/use-cursor-pages';
import { useFilters } from '@/lib/use-filters';
import { useResource } from '@/lib/use-resource';
import { GapAnswers } from './gap-answers';
import {
  GAP_KIND_FILTERS,
  GAP_KINDS,
  GAP_PARAM,
  gapGranularity,
  gapRows,
  parseGapKind,
  previousRange,
  type GapKind,
} from './gap-data';
import { GapGroups } from './gap-groups';
import { GapTrend } from './gap-trend';

const ANSWERS_ID = 'gap-answers';
const PAGE_SIZE = 25;

export function GapsView() {
  const { t, formatDate } = useI18n();
  const { me, can } = useSession();
  const pathname = usePathname();
  const search = useSearchParams();
  const { filters, query, setFilters, setParam, resetFilters } = useFilters();
  const botOptions = useBotOptions(query);
  const kind = parseGapKind(search.get(GAP_PARAM));
  const { collection } = filters;
  const granularity = gapGranularity(filters);
  const analytics = can('analytics:read');
  const summaries = analytics && filters.installationId !== null;

  const allCollections = { ...query, collection: undefined, group_by: 'collection' as const };
  const before = previousDays(filters);
  const groups = useResource(summaries ? JSON.stringify([allCollections, before]) : null, async (signal) => {
    const [current, previous] = await Promise.all([
      pulse.analyticsSummary(allCollections, signal),
      pulse.analyticsSummary({ ...allCollections, ...previousRange(filters) }, signal),
    ]);
    return gapRows(current, previous);
  });
  const trend = useResource(summaries ? JSON.stringify([query, granularity]) : null, (signal) =>
    pulse.analyticsSummary({ ...query, granularity }, signal),
  );
  const listQuery: AnswerListQuery = {
    ...query,
    ...GAP_KIND_FILTERS[kind],
    scope: 'production',
    limit: PAGE_SIZE,
  };
  const answers = useCursorPages(JSON.stringify(listQuery), (cursor, signal) =>
    pulse.listAnswers({ ...listQuery, cursor }, signal),
  );

  const hrefFor = (target: string, targetKind: GapKind = kind) => {
    const params = writeFilters(new URLSearchParams(search), { ...filters, collection: target }, me);
    params.set(GAP_PARAM, targetKind);
    return `${pathname}?${params}#${ANSWERS_ID}`;
  };
  const label = collection && collectionLabel(collection, t);
  const answersTitle = label
    ? t('gaps.answers.titleCollection', { collection: label })
    : t('gaps.answers.title');
  const trendTitle = label ? t('gaps.trend.titleCollection', { collection: label }) : t('gaps.trend.title');

  return (
    <Page title={t('gaps.title')} description={t('gaps.description')}>
      <FilterBar filters={filters} onChange={setFilters} onReset={resetFilters} botOptions={botOptions} />
      {summaries ? (
        <>
          <Panel
            title={t('gaps.groups.title')}
            hint={t('gaps.groups.hint', {
              from: formatDate(before.from, { dateStyle: 'medium', timeZone: 'UTC' }),
              to: formatDate(before.to, { dateStyle: 'medium', timeZone: 'UTC' }),
              min: me.min_group_size,
            })}
            actions={
              collection && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setFilters({ collection: null })}
                >
                  {t('gaps.groups.showAll')}
                </Button>
              )
            }
          >
            <GapGroups
              rows={groups.data}
              loading={groups.loading}
              error={groups.error}
              onRetry={groups.reload}
              hrefFor={hrefFor}
            />
          </Panel>
          <Panel title={trendTitle} hint={t(`gaps.trend.hint.${granularity}`)}>
            <GapTrend
              label={trendTitle}
              summary={trend}
              granularity={granularity}
              range={{ from: `${filters.from}T00:00:00Z`, to: query.to ?? filters.to }}
            />
          </Panel>
        </>
      ) : analytics ? (
        <Panel>
          <EmptyState title={t('overview.noAnswers')}>{t('overview.noAnswers.text')}</EmptyState>
        </Panel>
      ) : (
        <Notice>{t('gaps.groups.noAnalytics')}</Notice>
      )}
      <div id={ANSWERS_ID} className="scroll-mt-20">
        <Panel
          title={answersTitle}
          hint={t('gaps.answers.hint')}
          actions={
            <div role="group" aria-label={t('gaps.answers.kind')} className="flex flex-wrap gap-2">
              {GAP_KINDS.map((option) => (
                <Button
                  key={option}
                  type="button"
                  size="sm"
                  variant={option === kind ? 'default' : 'outline'}
                  aria-pressed={option === kind}
                  onClick={() => setParam(GAP_PARAM, option)}
                >
                  {t(`gaps.kind.${option}`)}
                </Button>
              ))}
            </div>
          }
        >
          <GapAnswers caption={answersTitle} pages={answers} />
        </Panel>
      </div>
    </Page>
  );
}

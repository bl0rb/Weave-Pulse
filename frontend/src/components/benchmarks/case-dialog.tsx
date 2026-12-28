'use client';

import Link from 'next/link';
import { answerHref } from '@/components/antworten/answer-links';
import { StateBadge } from '@/components/ui/badge';
import { DataTable, type Column } from '@/components/ui/data-table';
import { Dialog } from '@/components/ui/dialog';
import { Facts } from '@/components/ui/page';
import { EmptyState, Notice } from '@/components/ui/states';
import { Term } from '@/components/ui/term';
import { useI18n } from '@/i18n/provider';
import { NO_VALUE } from '@/lib/format';
import type { RunCaseResult } from '@/lib/pulse-types';
import { useSession } from '@/lib/session-context';
import { MEASUREMENTS } from './model';
import { caseErrorText, ScoreList, versionLabel } from './shared';

interface Hit {
  position: number;
  rank: number | null;
  source: string | null;
  collection: string | null;
  version: string | null;
  cited: boolean | null;
}

function readHits(hits: Record<string, unknown>[]): Hit[] {
  const text = (value: unknown) => (typeof value === 'string' && value ? value : null);
  return hits.map((hit, position) => ({
    position,
    rank: typeof hit.rank === 'number' ? hit.rank : null,
    source: text(hit.lineage_id) ?? text(hit.document_id),
    collection: text(hit.collection),
    version: text(hit.document_version),
    cited: typeof hit.cited === 'boolean' ? hit.cited : null,
  }));
}

export function CaseDialog({
  result,
  installationId,
  onClose,
}: {
  result: RunCaseResult;
  installationId: string;
  onClose: () => void;
}) {
  const { t, formatDuration, formatNumber } = useI18n();
  const { can } = useSession();
  const answerId = result.answer_id;
  const columns = (withCited: boolean): Column<Hit>[] => [
    { key: 'rank', header: t('benchmarks.case.rank'), numeric: true, render: (hit) => formatNumber(hit.rank) },
    {
      key: 'source',
      header: t('benchmarks.case.source'),
      className: 'min-w-40 wrap-anywhere',
      render: (hit) => hit.source ?? NO_VALUE,
    },
    { key: 'collection', header: t('benchmarks.case.collection'), render: (hit) => hit.collection ?? NO_VALUE },
    { key: 'version', header: t('benchmarks.case.version'), render: (hit) => hit.version ?? NO_VALUE },
    ...(withCited
      ? [
          {
            key: 'cited',
            header: t('benchmarks.case.cited'),
            render: (hit: Hit) => (hit.cited === null ? NO_VALUE : t(hit.cited ? 'common.yes' : 'common.no')),
          },
        ]
      : []),
  ];

  return (
    <Dialog title={result.query_id} onClose={onClose} size="lg">
      <div className="grid gap-5 text-sm">
        {result.error && <Notice tone="error">{caseErrorText(t, result.error)}</Notice>}
        <Facts
          items={[
            {
              key: 'outcome',
              label: t('benchmarks.results.outcome'),
              value: <StateBadge kind="outcome" value={result.outcome} />,
            },
            { key: 'latency', label: <Term hint={t('common.hint.latency')}>{t('benchmarks.results.latency')}</Term>, value: formatDuration(result.chat_latency_ms) },
            { key: 'search', label: <Term hint={t('common.hint.searchLatency')}>{t('benchmarks.case.searchLatency')}</Term>, value: formatDuration(result.search_latency_ms) },
            {
              key: 'answer',
              label: t('benchmarks.case.answerId'),
              value:
                answerId && can('answers:read') ? (
                  <Link
                    className="pulse-table-link"
                    href={answerHref({ answer_id: answerId, installation_id: installationId })}
                    prefetch={false}
                  >
                    {answerId}
                  </Link>
                ) : (
                  (answerId ?? NO_VALUE)
                ),
            },
            ...Object.entries(result.versions ?? {})
              .filter(([, value]) => value !== null && value !== undefined)
              .map(([key, value]) => ({ key: `version-${key}`, label: versionLabel(t, key), value: String(value) })),
          ]}
        />
        {MEASUREMENTS.map((name) => {
          const title = t(name === 'chat' ? 'benchmarks.case.chatSources' : 'benchmarks.case.searchHits');
          const metrics = result.metrics?.[name];
          const hits = readHits(name === 'chat' ? result.chat_sources : result.search_hits);
          return (
            <section key={name} className="grid gap-2" aria-label={title}>
              <h3 className="font-semibold">{title}</h3>
              {metrics && <ScoreList metrics={metrics} />}
              {metrics?.comparable === false && (
                <p className="text-[var(--warn)]">{t('benchmarks.case.notComparable')}</p>
              )}
              <DataTable
                caption={title}
                columns={columns(name === 'chat')}
                rows={hits}
                rowKey={(hit) => String(hit.position)}
                empty={
                  <EmptyState title={t(metrics ? 'benchmarks.case.noHits' : 'benchmarks.notMeasured')} />
                }
              />
            </section>
          );
        })}
      </div>
    </Dialog>
  );
}

'use client';

import { StateBadge } from '@/components/ui/badge';
import { Facts } from '@/components/ui/page';
import { Term } from '@/components/ui/term';
import { useI18n } from '@/i18n/provider';
import type { ComparisonOverview } from '@/lib/pulse-types';
import { CASE_STATUSES, comparisonReasons, type ComparisonReason } from './model';
import { versionLabel } from './shared';

export function ComparisonSummary({ comparison }: { comparison: ComparisonOverview }) {
  const { t, formatNumber, formatPercent } = useI18n();
  const { coverage, summary, result } = comparison;
  const reasons = comparisonReasons(comparison);
  const reasonText = (reason: ComparisonReason) => {
    switch (reason.id) {
      case 'noPairs':
        return t('benchmarks.compare.reason.noPairs');
      case 'incomplete':
        return t('benchmarks.compare.reason.incomplete', { count: reason.count });
      case 'coverage':
        return t('benchmarks.compare.reason.coverage', {
          value: formatPercent(reason.value),
          min: formatPercent(reason.min),
        });
    }
  };
  const versionNotes = Object.entries(comparison.version_changes).flatMap(([key, counts]) => {
    const version = versionLabel(t, key);
    return [
      ...(counts.changed > 0 ? [t('benchmarks.compare.versionChanged', { count: counts.changed, version })] : []),
      ...(counts.unknown > 0 ? [t('benchmarks.compare.versionUnknown', { count: counts.unknown, version })] : []),
    ];
  });

  return (
    <>
      <Facts
        items={[
          {
            key: 'result',
            label: t('benchmarks.run.result'),
            value: <StateBadge kind="runResult" value={result} />,
          },
          {
            key: 'paired',
            label: <Term hint={t('common.hint.pairedCases')}>{t('benchmarks.compare.paired')}</Term>,
            value: (
              <>
                {t('benchmarks.compare.pairedValue', {
                  paired: formatNumber(coverage.paired),
                  cases: formatNumber(coverage.cases),
                })}
                <small className="block font-normal text-[var(--muted)]">
                  {t('benchmarks.compare.pairedHint', {
                    value: formatPercent(coverage.value),
                    min: formatPercent(coverage.min_coverage),
                  })}
                </small>
              </>
            ),
          },
          ...CASE_STATUSES.map((status) => ({
            key: status,
            label: <Term hint={t(`common.hint.${status}`)}>{t(`common.caseStatus.${status}`)}</Term>,
            value: formatNumber(summary[status]),
          })),
        ]}
      />
      {(reasons.length > 0 || versionNotes.length > 0) && (
        <div className="grid gap-3 border-t border-[var(--line)] px-5 py-4 text-sm text-[var(--ink-2)]">
          {reasons.length > 0 && (
            <div>
              <p className="font-semibold text-[var(--ink)]">
                {t(
                  result === 'inconclusive'
                    ? 'benchmarks.compare.reasonsInconclusive'
                    : 'benchmarks.compare.reasonsLimited',
                )}
              </p>
              <ul className="mt-1 list-disc pl-5">
                {reasons.map((reason) => (
                  <li key={reason.id}>{reasonText(reason)}</li>
                ))}
              </ul>
            </div>
          )}
          {versionNotes.map((note) => (
            <p key={note}>{note}</p>
          ))}
        </div>
      )}
    </>
  );
}

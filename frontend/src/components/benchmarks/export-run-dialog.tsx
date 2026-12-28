'use client';

import { useId, useState } from 'react';
import { Check, Copy, Download, Link2, LoaderCircle, Trash2 } from 'lucide-react';
import { ScopeGate } from '@/components/shell/view-gate';
import { Button } from '@/components/ui/button';
import { Dialog } from '@/components/ui/dialog';
import { SelectFilter } from '@/components/ui/filter-bar';
import { ErrorState, LoadingState, Notice } from '@/components/ui/states';
import { useI18n } from '@/i18n/provider';
import { downloadFile, downloadJson } from '@/lib/download';
import { pulse } from '@/lib/pulse-browser';
import { PulseApiError } from '@/lib/pulse-error';
import type { RunDetail } from '@/lib/pulse-types';
import { useResource } from '@/lib/use-resource';
import { runCsv, runFileName } from './export';

const LIFETIMES = ['7', '30', '90'];
const DEFAULT_LIFETIME = '30';

export function reportUrl(token: string): string {
  return `${window.location.origin}/report#${token}`;
}

export function ExportRunDialog({ run, onClose }: { run: RunDetail; onClose: () => void }) {
  const { t, locale } = useI18n();
  return (
    <Dialog title={t('benchmarks.export.title')} onClose={onClose}>
      <div className="grid gap-6 text-sm">
        <section className="grid gap-3">
          <h3 className="font-semibold">{t('benchmarks.export.files')}</h3>
          <p className="text-[var(--ink-2)]">{t('benchmarks.export.filesText')}</p>
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="outline" size="sm" onClick={() => downloadJson(runFileName(run, 'json'), run)}>
              <Download size={14} aria-hidden="true" />
              {t('benchmarks.export.json')}
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => downloadFile(runFileName(run, 'csv'), 'text/csv;charset=utf-8', runCsv(run, locale))}
            >
              <Download size={14} aria-hidden="true" />
              {t('benchmarks.export.csv')}
            </Button>
          </div>
        </section>
        <ScopeGate scope="quality:admin">
          <ReportLinks runId={run.run_id} />
        </ScopeGate>
      </div>
    </Dialog>
  );
}

function ReportLinks({ runId }: { runId: string }) {
  const { t, formatDateTime } = useI18n();
  const [lifetime, setLifetime] = useState(DEFAULT_LIFETIME);
  const [created, setCreated] = useState<{ id: string; url: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const links = useResource(runId, (signal) => pulse.listReports(runId, signal));

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
      links.reload();
    }
  }
  const create = () =>
    perform(async () => {
      const report = await pulse.createReport(runId, Number(lifetime));
      setCreated({ id: report.id, url: reportUrl(report.token) });
    });
  const revoke = (id: string) =>
    perform(async () => {
      await pulse.deleteReport(id).catch((failure: unknown) => {
        if (!(failure instanceof PulseApiError) || failure.status !== 404) throw failure;
      });
      if (created?.id === id) setCreated(null);
    });

  return (
    <section className="grid gap-3 border-t border-[var(--line)] pt-5">
      <h3 className="font-semibold">{t('benchmarks.export.link')}</h3>
      <p className="text-[var(--ink-2)]">{t('benchmarks.export.linkText')}</p>
      <div className="flex flex-wrap items-end gap-3">
        <SelectFilter
          label={t('benchmarks.export.lifetime')}
          value={lifetime}
          anyLabel={null}
          options={LIFETIMES.map((days) => ({ value: days, label: t('benchmarks.export.days', { days }) }))}
          onChange={(value) => setLifetime(value ?? DEFAULT_LIFETIME)}
        />
        <Button type="button" onClick={() => void create()} disabled={busy}>
          {busy ? (
            <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
          ) : (
            <Link2 size={16} aria-hidden="true" />
          )}
          {t('benchmarks.export.create')}
        </Button>
      </div>
      {created && <CreatedLink key={created.id} url={created.url} />}
      {error !== null && <ErrorState error={error} />}
      {links.error ? (
        <ErrorState error={links.error} onRetry={links.reload} />
      ) : !links.data ? (
        <LoadingState />
      ) : (
        links.data.items.length > 0 && (
          <div>
            <h4 className="font-semibold">{t('benchmarks.export.active')}</h4>
            <ul className="mt-1 divide-y divide-[var(--line)]">
              {links.data.items.map((link) => {
                const dates = { created: formatDateTime(link.created_at), expires: formatDateTime(link.expires_at) };
                return (
                  <li key={link.id} className="flex items-center justify-between gap-3 py-2">
                    <span>
                      {t('benchmarks.export.activeLink', dates)}
                      {created?.id === link.id && (
                        <strong className="block text-[12px] text-[var(--accent)]">{t('benchmarks.export.justCreated')}</strong>
                      )}
                    </span>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      disabled={busy}
                      aria-label={`${t('benchmarks.export.revoke')}: ${t('benchmarks.export.activeLink', dates)}`}
                      onClick={() => void revoke(link.id)}
                    >
                      <Trash2 size={14} aria-hidden="true" />
                      {t('benchmarks.export.revoke')}
                    </Button>
                  </li>
                );
              })}
            </ul>
          </div>
        )
      )}
    </section>
  );
}

function CreatedLink({ url }: { url: string }) {
  const { t } = useI18n();
  const id = useId();
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle');
  return (
    <div className="grid gap-2">
      <Notice>{t('benchmarks.export.created')}</Notice>
      <label htmlFor={id} className="font-semibold">
        {t('benchmarks.export.url')}
      </label>
      <div className="flex items-end gap-2">
        <input id={id} readOnly value={url} className="min-w-0 flex-1" onFocus={(event) => event.target.select()} />
        <Button
          type="button"
          variant="outline"
          onClick={() =>
            void Promise.resolve()
              .then(() => navigator.clipboard.writeText(url))
              .then(
                () => setState('copied'),
                () => setState('failed'),
              )
          }
        >
          {state === 'copied' ? <Check size={16} aria-hidden="true" /> : <Copy size={16} aria-hidden="true" />}
          {t('benchmarks.export.copy')}
        </Button>
      </div>
      <span role="status" className="text-[13px] text-[var(--muted)]">
        {state === 'copied' && t('benchmarks.export.copied')}
        {state === 'failed' && t('benchmarks.export.copyFailed')}
      </span>
    </div>
  );
}

'use client';

import { useId, useRef, useState, type FormEvent } from 'react';
import { useRouter } from 'next/navigation';
import { LoaderCircle } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Dialog } from '@/components/ui/dialog';
import { ErrorState, Notice } from '@/components/ui/states';
import { useI18n } from '@/i18n/provider';
import { pulse } from '@/lib/pulse-browser';
import type { GoldenSetInput } from '@/lib/pulse-types';
import { goldenSetPath, parseGoldenSet, type ParsedGoldenSet } from './model';

type Selection = ParsedGoldenSet | { ok: false; reason: 'read' };

const EXAMPLE = JSON.stringify(
  {
    name: 'support',
    version: 1,
    k_values: [1, 3, 5, 10],
    cases: [
      {
        query_id: 'reset-password',
        question: 'Wie setze ich mein Passwort zurück?',
        expected_outcome: 'answered',
        expected_lineage_ids: ['lineage-1'],
        labels: { topic: 'account' },
      },
    ],
  },
  null,
  2,
);

export function UploadGoldenSetDialog({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const router = useRouter();
  const formId = useId();
  const latestFile = useRef<File | null>(null);
  const [selection, setSelection] = useState<Selection | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function choose(file: File | null) {
    latestFile.current = file;
    setSelection(null);
    setError(null);
    if (!file) return;
    const parsed: Selection = await file.text().then(parseGoldenSet, () => ({ ok: false, reason: 'read' }));
    if (latestFile.current === file) setSelection(parsed);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !selection?.ok) return;
    setBusy(true);
    setError(null);
    try {
      const saved = await pulse.createGoldenSet(selection.body as GoldenSetInput);
      router.push(goldenSetPath(saved.name, saved.version));
    } catch (failure) {
      setError(failure);
      setBusy(false);
    }
  }

  return (
    <Dialog
      title={t('benchmarks.upload.title')}
      onClose={onClose}
      footer={
        <>
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button type="submit" form={formId} size="sm" disabled={busy || !selection?.ok}>
            {busy && <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />}
            {t('benchmarks.upload.submit')}
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit} className="grid gap-4 text-sm">
        <p className="text-[var(--ink-2)]">{t('benchmarks.upload.intro')}</p>
        <label>
          {t('benchmarks.upload.file')}
          <input
            type="file"
            accept=".json,application/json"
            disabled={busy}
            className="!py-1.5"
            onChange={(event) => void choose(event.target.files?.[0] ?? null)}
          />
        </label>
        {selection &&
          (selection.ok ? (
            <Notice>
              {t('benchmarks.upload.ready', {
                name: selection.name,
                version: selection.version,
                count: selection.cases,
              })}
            </Notice>
          ) : (
            <Notice tone="error">{t(`benchmarks.upload.error.${selection.reason}`)}</Notice>
          ))}
        {error !== null && <ErrorState error={error} />}
        <details>
          <summary className="cursor-pointer font-semibold text-[var(--accent-ink)]">
            {t('benchmarks.upload.example')}
          </summary>
          <pre className="mt-2 overflow-x-auto rounded-lg bg-[var(--surface-2)] p-3 text-xs">{EXAMPLE}</pre>
        </details>
      </form>
    </Dialog>
  );
}

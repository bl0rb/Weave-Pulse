'use client';

import { useId, useState, type FormEvent } from 'react';
import { useRouter } from 'next/navigation';
import { LoaderCircle } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Dialog } from '@/components/ui/dialog';
import { ErrorState, Notice } from '@/components/ui/states';
import { useI18n } from '@/i18n/provider';
import { pulse } from '@/lib/pulse-browser';
import type { GoldenSetSummary } from '@/lib/pulse-types';
import { useSession } from '@/lib/session-context';
import { useResource } from '@/lib/use-resource';
import { runPath } from './model';
import { runLabel } from './shared';

const SET_NAME = '[A-Za-z0-9][A-Za-z0-9._\\-]*';

async function loadGoldenSets(signal: AbortSignal): Promise<GoldenSetSummary[]> {
  const sets: GoldenSetSummary[] = [];
  let cursor: string | undefined;
  do {
    const page = await pulse.listGoldenSets({ cursor, limit: 200 }, signal);
    sets.push(...page.items);
    cursor = page.next_cursor ?? undefined;
  } while (cursor);
  return sets;
}

export function StartRunDialog({
  goldenSet,
  onClose,
}: {
  goldenSet?: { name: string; version: number };
  onClose: () => void;
}) {
  const { t, ...format } = useI18n();
  const router = useRouter();
  const formId = useId();
  const { me, can } = useSession();
  const canListSets = can('quality:admin');
  const [installationId, setInstallationId] = useState(me.eval_targets[0] ?? '');
  const [botId, setBotId] = useState('');
  const [setName, setSetName] = useState(goldenSet?.name ?? '');
  const [version, setVersion] = useState(goldenSet ? String(goldenSet.version) : '');
  const [baselineId, setBaselineId] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const sets = useResource(canListSets ? 'golden-sets' : null, loadGoldenSets);
  const validName = new RegExp(`^${SET_NAME}$`).test(setName) ? setName : null;
  const recent = useResource(installationId || null, (signal) =>
    pulse.listRuns({ installation_id: installationId, limit: 50 }, signal),
  );
  const candidates = useResource(
    installationId && validName ? JSON.stringify([installationId, validName]) : null,
    (signal) =>
      pulse.listRuns(
        { installation_id: installationId, golden_set: validName ?? undefined, status: 'completed', limit: 50 },
        signal,
      ),
  );

  const names = [...new Set(sets.data?.map((set) => set.name))];
  const versions = (sets.data ?? []).filter((set) => set.name === setName);
  const baselines = candidates.loading ? [] : (candidates.data?.items ?? []);
  const bots = [...new Set(recent.data?.items.map((run) => run.bot_id))];
  const listFailure = sets.error ?? candidates.error;

  function chooseSet(name: string) {
    setSetName(name);
    setBaselineId('');
    if (canListSets) setVersion(String(sets.data?.find((set) => set.name === name)?.version ?? ''));
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const run = await pulse.createRun({
        installation_id: installationId,
        bot_id: botId.trim(),
        golden_set: setName,
        version: Number(version),
        baseline_id: baselineId || null,
      });
      router.push(runPath(run.run_id));
    } catch (failure) {
      setError(failure);
      setBusy(false);
    }
  }

  if (me.eval_targets.length === 0) {
    return (
      <Dialog title={t('benchmarks.start.title')} onClose={onClose} size="sm">
        <Notice>{t('benchmarks.start.noTarget')}</Notice>
      </Dialog>
    );
  }

  return (
    <Dialog
      title={t('benchmarks.start.title')}
      onClose={onClose}
      footer={
        <>
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button
            type="submit"
            form={formId}
            size="sm"
            disabled={busy || !botId.trim() || !setName || !version || (canListSets && !sets.data)}
          >
            {busy && <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />}
            {t('benchmarks.start.submit')}
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit} className="grid gap-4 text-sm">
        <p className="text-[var(--ink-2)]">{t('benchmarks.start.intro')}</p>
        <div className="grid gap-4 sm:grid-cols-2">
          <label>
            {t('benchmarks.start.installation')}
            <select
              value={installationId}
              onChange={(event) => {
                setInstallationId(event.target.value);
                setBaselineId('');
              }}
            >
              {me.eval_targets.map((target) => (
                <option key={target}>{target}</option>
              ))}
            </select>
          </label>
          <label>
            {t('benchmarks.start.bot')}
            <input
              type="text"
              required
              maxLength={200}
              autoComplete="off"
              spellCheck={false}
              list={`${formId}-bots`}
              value={botId}
              onChange={(event) => setBotId(event.target.value)}
            />
          </label>
          <datalist id={`${formId}-bots`}>
            {bots.map((bot) => (
              <option key={bot} value={bot} />
            ))}
          </datalist>
          {canListSets ? (
            <>
              <label>
                {t('benchmarks.start.set')}
                <select required value={setName} disabled={!sets.data} onChange={(event) => chooseSet(event.target.value)}>
                  <option value="">{t(sets.loading ? 'common.loading' : 'benchmarks.start.setChoose')}</option>
                  {setName && !names.includes(setName) && <option value={setName}>{setName}</option>}
                  {names.map((name) => (
                    <option key={name} value={name}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t('benchmarks.start.version')}
                <select required value={version} disabled={!versions.length} onChange={(event) => setVersion(event.target.value)}>
                  {versions.map((set) => (
                    <option key={set.version} value={set.version}>
                      {t('benchmarks.start.versionOption', {
                        version: set.version,
                        cases: format.formatNumber(set.case_count),
                      })}
                    </option>
                  ))}
                </select>
              </label>
            </>
          ) : (
            <>
              <label>
                {t('benchmarks.start.set')}
                <input
                  type="text"
                  required
                  maxLength={200}
                  pattern={SET_NAME}
                  autoComplete="off"
                  spellCheck={false}
                  value={setName}
                  onChange={(event) => chooseSet(event.target.value.trim())}
                />
              </label>
              <label>
                {t('benchmarks.start.version')}
                <input
                  type="number"
                  required
                  min={1}
                  step={1}
                  value={version}
                  onChange={(event) => setVersion(event.target.value)}
                />
              </label>
            </>
          )}
        </div>
        {!canListSets && <p className="portal-field-hint">{t('benchmarks.start.setManual')}</p>}
        {sets.data?.length === 0 && <Notice>{t('benchmarks.start.setEmpty')}</Notice>}
        <div>
          <label>
            {t('benchmarks.start.baseline')}
            <select value={baselineId} disabled={!baselines.length} onChange={(event) => setBaselineId(event.target.value)}>
              <option value="">{t('benchmarks.start.baselineNone')}</option>
              {baselines.map((run) => (
                <option key={run.run_id} value={run.run_id}>
                  {runLabel(format, run)}
                </option>
              ))}
            </select>
          </label>
          <p className="portal-field-hint">{t('benchmarks.start.baselineHint')}</p>
        </div>
        {listFailure ? <ErrorState error={listFailure} /> : null}
        {error !== null && <ErrorState error={error} />}
      </form>
    </Dialog>
  );
}

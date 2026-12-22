'use client';

import { useState } from 'react';
import { Play } from 'lucide-react';
import { ScopeGate } from '@/components/shell/view-gate';
import { Button } from '@/components/ui/button';
import { Page } from '@/components/ui/page';
import { useI18n } from '@/i18n/provider';
import { GoldenSetsPanel } from './golden-sets-panel';
import { RunsPanel } from './runs-panel';
import { StartRunDialog } from './start-run-dialog';

export function BenchmarksView() {
  const { t } = useI18n();
  const [starting, setStarting] = useState(false);
  return (
    <Page
      title={t('benchmarks.title')}
      description={t('benchmarks.description')}
      actions={
        <ScopeGate scope="eval:run">
          <Button type="button" onClick={() => setStarting(true)}>
            <Play size={16} aria-hidden="true" />
            {t('benchmarks.startRun')}
          </Button>
        </ScopeGate>
      }
    >
      <ScopeGate scope="eval:run">
        <RunsPanel />
      </ScopeGate>
      <ScopeGate scope="quality:admin">
        <GoldenSetsPanel />
      </ScopeGate>
      {starting && <StartRunDialog onClose={() => setStarting(false)} />}
    </Page>
  );
}

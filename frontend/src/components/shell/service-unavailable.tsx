'use client';

import { RefreshCw, Unplug } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { EmptyState } from '@/components/ui/states';
import { useI18n } from '@/i18n/provider';

export function ServiceUnavailable() {
  const { t } = useI18n();
  return (
    <main className="flex min-h-screen items-center justify-center bg-[var(--bg)] px-4">
      <div role="alert" className="portal-panel w-full max-w-md">
        <EmptyState
          icon={Unplug}
          title={t('chrome.unavailable.title')}
          action={
            <Button type="button" variant="outline" onClick={() => window.location.reload()}>
              <RefreshCw className="h-4 w-4" aria-hidden="true" />
              {t('common.retry')}
            </Button>
          }
        >
          {t('chrome.unavailable.text')}
        </EmptyState>
      </div>
    </main>
  );
}

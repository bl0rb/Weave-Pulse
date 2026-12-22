'use client';

import { ErrorState } from '@/components/ui/states';
import { useI18n } from '@/i18n/provider';
import { Page } from '@/components/ui/page';

export default function ViewError({ error, retry }: { error: Error; retry: () => void }) {
  const { t } = useI18n();
  return (
    <Page title={t('common.error.title')}>
      <ErrorState error={error} onRetry={retry} />
    </Page>
  );
}

'use client';

import { useSyncExternalStore } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useI18n } from '@/i18n/provider';
import { canGoBackInApp, subscribeNavigation } from '@/lib/navigation-history';

export function BackLink({ fallbackHref, fallbackLabel }: { fallbackHref: string; fallbackLabel: string }) {
  const { t } = useI18n();
  const router = useRouter();
  const canGoBack = useSyncExternalStore(subscribeNavigation, canGoBackInApp, () => false);
  return (
    <Link
      href={fallbackHref}
      className="portal-back"
      onClick={(event) => {
        if (!canGoBack || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        router.back();
      }}
    >
      {canGoBack ? t('common.back') : fallbackLabel}
    </Link>
  );
}

'use client';

import { usePathname } from 'next/navigation';
import { Menu, Server } from 'lucide-react';
import { useI18n } from '@/i18n/provider';
import { useSession } from '@/lib/session-context';
import { VIEW_LABELS, activeView } from './navigation';

export function Topbar({ onMenuClick }: { onMenuClick: () => void }) {
  const { t } = useI18n();
  const { me } = useSession();
  const view = activeView(usePathname());
  return (
    <header className="sticky top-0 z-20 flex min-h-[62px] items-center gap-3 border-b border-[var(--line)] bg-[var(--bg)] px-4 sm:px-8">
      <button
        type="button"
        onClick={onMenuClick}
        aria-label={t('chrome.menuOpen')}
        className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-lg border border-[var(--line-2)] bg-[var(--surface)] text-[var(--ink)] transition hover:bg-[var(--hover)] lg:hidden"
      >
        <Menu className="h-4 w-4" aria-hidden="true" />
      </button>
      <p className="min-w-0 truncate text-sm text-[var(--muted)]">
        Weave Pulse
        {view && (
          <>
            {' '}
            <span aria-hidden="true">/</span>{' '}
            <strong className="font-semibold text-[var(--ink)]">{t(VIEW_LABELS[view])}</strong>
          </>
        )}
      </p>
      <span className="ml-auto hidden min-w-0 items-center gap-2 text-[13px] text-[var(--muted)] sm:flex">
        <Server className="h-4 w-4 flex-shrink-0" aria-hidden="true" />
        <span className="truncate">
          {me.installation_id ?? (me.installations.length === 1 ? me.installations[0] : t('chrome.allInstallations'))}
        </span>
      </span>
    </header>
  );
}

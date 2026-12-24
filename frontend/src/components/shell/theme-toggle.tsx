'use client';

import { useSyncExternalStore } from 'react';
import { Moon, Sun } from 'lucide-react';
import { useI18n } from '@/i18n/provider';
import { THEME_STORAGE_KEY } from '@/lib/theme';

function subscribe(onChange: () => void): () => void {
  const observer = new MutationObserver(onChange);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
  return () => observer.disconnect();
}

export function ThemeToggle({ className }: { className?: string }) {
  const { t } = useI18n();
  const dark = useSyncExternalStore(
    subscribe,
    () => document.documentElement.classList.contains('dark'),
    () => false,
  );

  function toggle() {
    const next = dark ? 'light' : 'dark';
    document.documentElement.classList.remove('light', 'dark');
    document.documentElement.classList.add(next);
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, next);
    } catch {
      return;
    }
  }

  const Icon = dark ? Sun : Moon;
  return (
    <button type="button" title={t(dark ? 'chrome.theme.light' : 'chrome.theme.dark')} onClick={toggle} className={className}>
      <Icon className="h-4 w-4 text-[var(--muted)]" aria-hidden="true" />
      {t('chrome.colorScheme')}
    </button>
  );
}

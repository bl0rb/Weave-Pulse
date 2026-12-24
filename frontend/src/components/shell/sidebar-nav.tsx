'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { ChevronDown, LogOut } from 'lucide-react';
import { PulseLogo } from '@/components/pulse-logo';
import { LanguageSwitch } from '@/i18n/language-switch';
import { useI18n } from '@/i18n/provider';
import { VIEW_IDS, VIEWS, landingPath } from '@/lib/scopes';
import { signOut } from '@/lib/session-client';
import { useSession } from '@/lib/session-context';
import { VIEW_ICONS, VIEW_LABELS, activeView } from './navigation';
import { ThemeToggle } from './theme-toggle';

const MENU_ITEM = 'flex min-h-10 items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-[13.5px] font-medium text-[var(--ink-2)]';
const MENU_ACTION = `${MENU_ITEM} w-full text-left hover:bg-[var(--hover)] hover:text-[var(--ink)]`;

export function SidebarNav({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const pathname = usePathname();
  const { t } = useI18n();
  const { me, canView } = useSession();
  const menuRef = useRef<HTMLDivElement>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [logoutFailed, setLogoutFailed] = useState(false);
  const current = activeView(pathname);
  const name = me.label ?? me.tenant_id;

  useEffect(() => {
    function onPointerDown(event: PointerEvent) {
      if (!menuRef.current?.contains(event.target as Node)) setMenuOpen(false);
    }
    function onKey(event: KeyboardEvent) {
      if (event.key !== 'Escape') return;
      onOpenChange(false);
      setMenuOpen(false);
    }
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [onOpenChange]);

  async function logout() {
    setLogoutFailed(false);
    try {
      await signOut();
      window.location.replace('/login');
    } catch {
      setLogoutFailed(true);
    }
  }

  return (
    <>
      {open && (
        <div
          className="fixed inset-0 z-40 bg-black/40 lg:hidden"
          aria-hidden="true"
          onClick={() => onOpenChange(false)}
        />
      )}
      <div
        className={`fixed left-0 top-0 z-40 flex h-full w-64 flex-col gap-3.5 overflow-y-auto border-r border-[var(--line)] bg-[var(--surface)] p-3.5 shadow-2xl transition-[transform,translate,visibility] duration-200 lg:visible lg:translate-x-0 lg:shadow-none ${open ? 'visible translate-x-0' : 'invisible -translate-x-full'}`}
      >
        <Link
          href={landingPath(me) ?? '/'}
          onClick={() => onOpenChange(false)}
          className="flex items-center gap-2.5 px-1.5 pb-1.5 pt-0.5 text-[var(--ink)] no-underline"
        >
          <PulseLogo className="h-8 w-8 flex-shrink-0" />
          <span>
            <span className="block text-[19px] font-bold leading-tight tracking-tight">Weave</span>
            <span className="block text-[11.5px] font-medium text-[var(--muted)]">{t('chrome.subtitle')}</span>
          </span>
        </Link>

        <nav aria-label={t('chrome.mainNav')} className="flex flex-1 flex-col gap-0.5">
          {VIEW_IDS.filter(canView).map((id) => {
            const Icon = VIEW_ICONS[id];
            return (
              <Link
                key={id}
                href={VIEWS[id].href}
                aria-current={current === id ? 'page' : undefined}
                onClick={() => onOpenChange(false)}
                className={`shell-nav-link ${MENU_ITEM} no-underline transition hover:bg-[var(--hover)] hover:text-[var(--ink)]`}
              >
                <Icon className="h-[18px] w-[18px] flex-shrink-0 text-[var(--muted)]" aria-hidden="true" />
                {t(VIEW_LABELS[id])}
              </Link>
            );
          })}
        </nav>

        <div ref={menuRef} className="relative mt-auto border-t border-[var(--line)] pt-2.5">
          {menuOpen && (
            <div className="shell-profile-menu">
              <ThemeToggle className={MENU_ACTION} />
              <div className={MENU_ITEM}>
                <LanguageSwitch />
              </div>
              <button type="button" onClick={() => void logout()} className={MENU_ACTION}>
                <LogOut className="h-4 w-4 text-[var(--muted)]" aria-hidden="true" />
                {t('chrome.logout')}
              </button>
              {logoutFailed && (
                <p role="alert" className="px-2.5 pb-1 text-xs text-[var(--err)]">
                  {t('chrome.logoutFailed')}
                </p>
              )}
            </div>
          )}
          <button
            type="button"
            onClick={() => setMenuOpen((value) => !value)}
            aria-expanded={menuOpen}
            className="flex w-full items-center gap-2.5 rounded-lg px-1.5 py-1 text-left transition hover:bg-[var(--hover)]"
          >
            <span className="grid h-8 w-8 flex-shrink-0 place-items-center rounded-full bg-[var(--accent-soft)] text-xs font-bold text-[var(--accent-ink)]">
              {name.slice(0, 2).toUpperCase()}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-[13px] font-semibold text-[var(--ink)]" title={name}>
                {name}
              </span>
              <span className="block truncate text-[11.5px] text-[var(--muted)]">{me.tenant_id}</span>
            </span>
            <ChevronDown
              className={`h-4 w-4 flex-shrink-0 text-[var(--muted)] transition-transform ${menuOpen ? 'rotate-180' : ''}`}
              aria-hidden="true"
            />
          </button>
        </div>
      </div>
    </>
  );
}

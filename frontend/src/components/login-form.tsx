'use client';

import { useEffect, useState, type FormEvent } from 'react';
import { AlertCircle } from 'lucide-react';
import { PulseLogo } from '@/components/pulse-logo';
import { Button } from '@/components/ui/button';
import { LanguageSwitch } from '@/i18n/language-switch';
import { useI18n } from '@/i18n/provider';
import { describeError } from '@/lib/describe-error';
import type { Me } from '@/lib/pulse-types';
import { landingPath } from '@/lib/scopes';
import { currentSession, signIn } from '@/lib/session-client';

export function LoginForm({ returnTo, expired }: { returnTo: string | null; expired: boolean }) {
  const { t } = useI18n();
  const [token, setToken] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    let cancelled = false;
    currentSession().then(
      (me) => {
        if (me && !cancelled) enter(me, returnTo);
      },
      () => undefined,
    );
    return () => {
      cancelled = true;
    };
  }, [returnTo]);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (pending) return;
    setPending(true);
    setError(null);
    try {
      const me = await signIn(token.trim());
      setToken('');
      if (me) enter(me, returnTo);
    } catch (failure) {
      setError(failure);
      setPending(false);
    }
  }

  const message = error ? describeError(error, t) : expired ? t('chrome.login.expired') : null;
  return (
    <main className="relative flex min-h-screen items-center justify-center bg-slate-50 px-4 py-12">
      <LanguageSwitch className="!absolute right-4 top-4" />
      <div className="w-full max-w-sm">
        <div className="mb-6 flex flex-col items-center gap-3">
          <PulseLogo animation="finite" className="h-14 w-14 drop-shadow-md" />
          <span className="text-lg font-semibold text-slate-950">{t('common.appTitle')}</span>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
          <h1 className="text-lg font-semibold text-slate-950">{t('chrome.login.title')}</h1>
          <p className="mt-1 text-sm text-slate-500">{t('chrome.login.subtitle')}</p>
          <form method="post" action="/api/session" onSubmit={onSubmit} className="mt-6 flex flex-col gap-4">
            <div>
              <label htmlFor="token" className="mb-1.5 block text-sm font-medium text-slate-700">
                {t('chrome.login.tokenLabel')}
              </label>
              <input
                id="token"
                name="token"
                type="password"
                autoComplete="off"
                autoFocus
                required
                spellCheck={false}
                placeholder="pulse_…"
                value={token}
                onChange={(event) => setToken(event.target.value)}
                className="h-10 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-950 outline-none transition placeholder:text-slate-400 focus:border-emerald-400 focus:ring-2 focus:ring-emerald-100"
              />
            </div>
            {message && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-xl border border-[var(--err)]/30 bg-[var(--err-bg)] px-3 py-2.5 text-sm text-[var(--err)]"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 flex-shrink-0" aria-hidden="true" />
                <span>{message}</span>
              </div>
            )}
            <Button type="submit" disabled={pending || !token.trim()} className="mt-1 w-full rounded-xl">
              {pending ? t('chrome.login.pending') : t('chrome.login.submit')}
            </Button>
          </form>
        </div>
      </div>
    </main>
  );
}

function enter(me: Me, returnTo: string | null): void {
  window.location.assign(returnTo ?? landingPath(me) ?? '/');
}

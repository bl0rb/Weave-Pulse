'use client';

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react';
import { useRouter } from 'next/navigation';
import { formatters } from '@/lib/format';
import { DEFAULT_LOCALE, LOCALE_COOKIE, resolveLocale, type Locale, type LocalePreference } from './config';
import { translate, type MessageKey, type MessageVars } from './messages';

type I18nContextValue = {
  locale: Locale;
  preference: LocalePreference;
  setLocale: (preference: LocalePreference) => void;
};

const I18nContext = createContext<I18nContextValue>({
  locale: DEFAULT_LOCALE,
  preference: 'auto',
  setLocale: () => {},
});

export function I18nProvider({
  initialLocale,
  initialPreference = 'auto',
  children,
}: {
  initialLocale: Locale;
  initialPreference?: LocalePreference;
  children: ReactNode;
}) {
  const [locale, setLocaleState] = useState<Locale>(initialLocale);
  const [preference, setPreferenceState] = useState<LocalePreference>(initialPreference);
  const router = useRouter();

  const setLocale = useCallback(
    (next: LocalePreference) => {
      document.cookie =
        next === 'auto'
          ? `${LOCALE_COOKIE}=; path=/; max-age=0; samesite=lax`
          : `${LOCALE_COOKIE}=${next}; path=/; max-age=31536000; samesite=lax`;
      const resolved = next === 'auto' ? resolveLocale(null, navigator.languages.join(',')) : next;
      document.documentElement.lang = resolved;
      setLocaleState(resolved);
      setPreferenceState(next);
      router.refresh();
    },
    [router],
  );

  const value = useMemo(() => ({ locale, preference, setLocale }), [locale, preference, setLocale]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n() {
  const { locale, preference, setLocale } = useContext(I18nContext);
  const t = useCallback((key: MessageKey, vars?: MessageVars) => translate(locale, key, vars), [locale]);
  const format = useMemo(() => formatters(locale), [locale]);
  return { locale, preference, setLocale, t, ...format };
}

export type Translate = ReturnType<typeof useI18n>['t'];

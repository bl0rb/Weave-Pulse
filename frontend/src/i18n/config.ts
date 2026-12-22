export const LOCALES = ['de', 'en'] as const;
export type Locale = (typeof LOCALES)[number];
export type LocalePreference = Locale | 'auto';

export const DEFAULT_LOCALE: Locale = 'de';
export const LOCALE_COOKIE = 'weave_pulse_lang';
export const INTL_LOCALE: Record<Locale, string> = { de: 'de-DE', en: 'en-GB' };

export function isLocale(value: unknown): value is Locale {
  return typeof value === 'string' && (LOCALES as readonly string[]).includes(value);
}

export function resolveLocale(cookieValue?: string | null, acceptLanguage?: string | null): Locale {
  if (isLocale(cookieValue)) return cookieValue;
  const preferred = (acceptLanguage ?? '')
    .split(',')
    .map((part) => part.split(';')[0].trim().slice(0, 2).toLowerCase());
  return preferred.find(isLocale) ?? DEFAULT_LOCALE;
}

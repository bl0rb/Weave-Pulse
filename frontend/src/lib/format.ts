import { INTL_LOCALE, type Locale } from '@/i18n/config';

export const NO_VALUE = '–';

type Nullable<T> = T | null | undefined;

export function formatters(locale: Locale) {
  const tag = INTL_LOCALE[locale];

  const formatNumber = (value: Nullable<number>, options?: Intl.NumberFormatOptions) =>
    value === null || value === undefined ? NO_VALUE : new Intl.NumberFormat(tag, options).format(value);

  const formatPercent = (value: Nullable<number>, digits = 1) =>
    formatNumber(value, { style: 'percent', maximumFractionDigits: digits });

  const formatPercentagePoints = (value: Nullable<number>) =>
    value === null || value === undefined
      ? NO_VALUE
      : `${formatNumber(value * 100, { maximumFractionDigits: 1, signDisplay: 'exceptZero' })} pp`;

  const formatDuration = (milliseconds: Nullable<number>) => {
    if (milliseconds === null || milliseconds === undefined) return NO_VALUE;
    if (milliseconds < 1000) return `${formatNumber(Math.round(milliseconds))} ms`;
    if (milliseconds < 60_000) return `${formatNumber(milliseconds / 1000, { maximumFractionDigits: 1 })} s`;
    return `${formatNumber(milliseconds / 60_000, { maximumFractionDigits: 1 })} min`;
  };

  const formatDate = (
    value: Nullable<string | number | Date>,
    options: Intl.DateTimeFormatOptions = { dateStyle: 'medium' },
  ) => {
    const date = value === null || value === undefined || value === '' ? null : new Date(value);
    return date && !Number.isNaN(date.getTime()) ? new Intl.DateTimeFormat(tag, options).format(date) : NO_VALUE;
  };

  const formatDateTime = (value: Nullable<string | number | Date>) =>
    formatDate(value, { dateStyle: 'medium', timeStyle: 'short' });

  return { formatNumber, formatPercent, formatPercentagePoints, formatDuration, formatDate, formatDateTime };
}

export type Formatters = ReturnType<typeof formatters>;

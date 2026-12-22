import type { AnswerFilterQuery, Granularity } from './pulse-types';

export const RANGE_PRESETS = ['this-week', 'last-week', 'this-month', 'last-month', 'last-3-months'] as const;
export type RangePreset = (typeof RANGE_PRESETS)[number];
export type FilterRange = RangePreset | 'custom';

export interface Filters {
  installationId: string | null;
  range: FilterRange;
  from: string;
  to: string;
  botId: string | null;
  collection: string | null;
  metadataKey: string | null;
  metadataValue: string | null;
}

const DAY_MS = 24 * 60 * 60 * 1000;
const DEFAULT_RANGE: RangePreset = 'last-3-months';
const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;
const PARAMS = {
  installationId: 'installation',
  botId: 'bot',
  collection: 'collection',
  metadataKey: 'meta',
  metadataValue: 'metaValue',
} as const;

export function isDay(value: string | null | undefined): value is string {
  if (!value || !DATE_PATTERN.test(value)) return false;
  const parsed = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().startsWith(value);
}

export function utcDay(date: Date): string {
  return date.toISOString().slice(0, 10);
}

export function shiftDay(day: string, days: number): string {
  return new Date(Date.parse(`${day}T00:00:00Z`) + days * DAY_MS).toISOString().slice(0, 10);
}

function shiftMonth(day: string, months: number): string {
  const date = new Date(`${day}T00:00:00Z`);
  return new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + months, 1)).toISOString().slice(0, 10);
}

export function dayCount({ from, to }: Pick<Filters, 'from' | 'to'>): number {
  return Math.round((Date.parse(to) - Date.parse(from)) / DAY_MS) + 1;
}

export function presetDays(range: RangePreset, now: Date): { from: string; to: string } {
  const today = utcDay(now);
  const week = shiftDay(today, -((now.getUTCDay() + 6) % 7));
  switch (range) {
    case 'this-week':
      return { from: week, to: today };
    case 'last-week':
      return { from: shiftDay(week, -7), to: shiftDay(week, -1) };
    case 'this-month':
      return { from: shiftMonth(today, 0), to: today };
    case 'last-month':
      return { from: shiftMonth(today, -1), to: shiftDay(shiftMonth(today, 0), -1) };
    case 'last-3-months':
      return { from: shiftMonth(today, -2), to: today };
  }
}

export function previousDays({ range, from, to }: Pick<Filters, 'range' | 'from' | 'to'>): { from: string; to: string } {
  const end = shiftDay(from, -1);
  switch (range) {
    case 'this-week':
    case 'last-week':
      return { from: shiftDay(from, -7), to: end };
    case 'this-month':
    case 'last-month':
      return { from: shiftMonth(from, -1), to: end };
    case 'last-3-months':
      return { from: shiftMonth(from, -3), to: end };
    case 'custom':
      return { from: shiftDay(from, -dayCount({ from, to })), to: end };
  }
}

export function parseFilters(
  params: Pick<URLSearchParams, 'get'>,
  { now, installations }: { now: Date; installations: string[] },
): Filters {
  const text = (name: string) => params.get(name)?.trim() || null;
  const from = params.get('from');
  const to = params.get('to');
  const custom = params.get('range') === 'custom' && isDay(from) && isDay(to) && from <= to;
  const preset = RANGE_PRESETS.find((option) => option === params.get('range')) ?? DEFAULT_RANGE;
  const requestedInstallation = text(PARAMS.installationId);
  const metadataKey = text(PARAMS.metadataKey);
  return {
    installationId:
      requestedInstallation && installations.includes(requestedInstallation)
        ? requestedInstallation
        : (installations[0] ?? null),
    range: custom ? 'custom' : preset,
    ...(custom ? { from, to } : presetDays(preset, now)),
    botId: text(PARAMS.botId),
    collection: text(PARAMS.collection),
    metadataKey,
    metadataValue: metadataKey ? text(PARAMS.metadataValue) : null,
  };
}

export function changeFilters(current: Filters, change: Partial<Filters>): Filters {
  const next = { ...current, ...change };
  if (next.from <= next.to) return next;
  return change.to === undefined ? { ...next, to: next.from } : { ...next, from: next.to };
}

export function writeFilters(
  current: URLSearchParams,
  filters: Filters,
  { installations }: { installations: string[] },
): URLSearchParams {
  const params = new URLSearchParams(current);
  const set = (name: string, value: string | null) => (value ? params.set(name, value) : params.delete(name));
  set('range', filters.range === DEFAULT_RANGE ? null : filters.range);
  set('from', filters.range === 'custom' ? filters.from : null);
  set('to', filters.range === 'custom' ? filters.to : null);
  set(PARAMS.installationId, filters.installationId === installations[0] ? null : filters.installationId);
  set(PARAMS.botId, filters.botId);
  set(PARAMS.collection, filters.collection);
  set(PARAMS.metadataKey, filters.metadataKey);
  set(PARAMS.metadataValue, filters.metadataKey ? filters.metadataValue : null);
  return params;
}

export function filterQuery(filters: Filters): AnswerFilterQuery {
  return {
    installation_id: filters.installationId ?? undefined,
    from: `${filters.from}T00:00:00Z`,
    to: `${shiftDay(filters.to, 1)}T00:00:00Z`,
    bot_id: filters.botId ?? undefined,
    collection: filters.collection ?? undefined,
    metadata_key: filters.metadataKey ?? undefined,
    metadata_value: filters.metadataValue ?? undefined,
  };
}

export function defaultGranularity(filters: Pick<Filters, 'from' | 'to'>): Granularity {
  const days = dayCount(filters);
  if (days <= 31) return 'day';
  return days <= 184 ? 'week' : 'month';
}

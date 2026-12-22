import { describe, expect, it } from 'vitest';
import { axisTicks, lineSegments } from './chart-scale';
import { changeFilters, defaultGranularity, filterQuery, parseFilters, presetDays, previousDays, writeFilters } from './filters';
import { formatters } from './format';
import { errorFromBody, readPulseResponse } from './pulse-error';
import { withQuery } from './pulse-api';
import { safeReturnTo } from './return-to';
import { canView, landingPath } from './scopes';
import { fillBuckets } from './time-buckets';

const CONTEXT = { now: new Date('2026-12-22T23:30:00Z'), installations: ['weave-a', 'weave-b'] };
const parse = (search: string) => parseFilters(new URLSearchParams(search), CONTEXT);

describe('filters', () => {
  it('defaults to three calendar months of the first installation', () => {
    const filters = parse('');
    expect(filters).toMatchObject({ range: 'last-3-months', from: '2026-10-01', to: '2026-12-22', installationId: 'weave-a' });
    expect(filterQuery(filters)).toEqual({
      installation_id: 'weave-a',
      from: '2026-10-01T00:00:00Z',
      to: '2026-12-23T00:00:00Z',
    });
  });

  it.each([
    ['this-week', '2026-12-21', '2026-12-22', '2026-12-14', '2026-12-20'],
    ['last-week', '2026-12-14', '2026-12-20', '2026-12-07', '2026-12-13'],
    ['this-month', '2026-12-01', '2026-12-22', '2026-11-01', '2026-11-30'],
    ['last-month', '2026-11-01', '2026-11-30', '2026-10-01', '2026-10-31'],
    ['last-3-months', '2026-10-01', '2026-12-22', '2026-07-01', '2026-09-30'],
  ])('uses calendar periods for %s and its comparison', (range, from, to, previousFrom, previousTo) => {
    const filters = parse(`range=${range}`);
    expect(filters).toMatchObject({ range, from, to });
    expect(previousDays(filters)).toEqual({ from: previousFrom, to: previousTo });
  });

  it('keeps calendar periods intact on sundays and across years', () => {
    expect(presetDays('this-week', new Date('2026-12-20T12:00:00Z'))).toEqual({ from: '2026-12-14', to: '2026-12-20' });
    expect(presetDays('last-month', new Date('2027-01-31T12:00:00Z'))).toEqual({ from: '2026-12-01', to: '2026-12-31' });
    expect(presetDays('last-3-months', new Date('2027-01-31T12:00:00Z')).from).toBe('2026-11-01');
  });

  it('round-trips a custom selection and keeps foreign parameters', () => {
    const search = 'outcome=clarify&range=custom&from=2026-11-01&to=2026-11-30&installation=weave-b&bot=b&meta=tags&metaValue=x';
    const filters = parse(search);
    expect(filters).toMatchObject({ range: 'custom', installationId: 'weave-b', metadataValue: 'x' });
    const written = writeFilters(new URLSearchParams('outcome=clarify'), filters, CONTEXT);
    expect(Object.fromEntries(written)).toEqual(Object.fromEntries(new URLSearchParams(search)));
  });

  it('falls back for invalid ranges, unknown installations and a value without a key', () => {
    expect(parse('range=custom&from=2026-12-10&to=2026-12-01').range).toBe('last-3-months');
    expect(parse('range=custom&from=2026-02-31&to=2026-12-01').range).toBe('last-3-months');
    expect(parse('installation=other').installationId).toBe('weave-a');
    expect(parse('metaValue=x').metadataValue).toBeNull();
  });

  it('moves the other end of a range and drops a value without its key', () => {
    const custom = parse('range=custom&from=2026-10-01&to=2026-10-15&meta=tags&metaValue=x');
    expect(changeFilters(custom, { from: '2026-11-01' })).toEqual({ ...custom, from: '2026-11-01', to: '2026-11-01' });
    expect(changeFilters(custom, { to: '2026-09-20' })).toEqual({ ...custom, from: '2026-09-20', to: '2026-09-20' });
    expect(changeFilters(custom, { to: '2026-10-20' })).toEqual({ ...custom, to: '2026-10-20' });
    const written = writeFilters(new URLSearchParams(), changeFilters(custom, { metadataKey: null }), CONTEXT);
    expect(written.has('metaValue')).toBe(false);
  });

  it('chooses a granularity by range length', () => {
    expect(defaultGranularity({ from: '2026-12-01', to: '2026-12-28' })).toBe('day');
    expect(defaultGranularity({ from: '2026-10-01', to: '2026-12-28' })).toBe('week');
    expect(defaultGranularity({ from: '2025-10-01', to: '2026-12-28' })).toBe('month');
  });
});

describe('time buckets', () => {
  it('fills missing days and aligns weeks and months', () => {
    const bucket = { period_start: '2026-12-02T00:00:00Z' };
    const days = fillBuckets([bucket], 'day', { from: '2026-12-01T00:00:00Z', to: '2026-12-04T00:00:00Z' });
    expect(days.map((slot) => slot.bucket)).toEqual([null, bucket, null]);
    const range = { from: '2026-12-03T00:00:00Z', to: '2027-01-02T00:00:00Z' };
    expect(fillBuckets([], 'week', range)[0].start).toBe('2026-11-30T00:00:00.000Z');
    expect(fillBuckets([], 'month', range).map((slot) => slot.start.slice(0, 7))).toEqual(['2026-12', '2027-01']);
  });
});

describe('chart scale', () => {
  it('produces round ticks that cover the maximum', () => {
    expect(axisTicks(1)).toEqual([0, 0.25, 0.5, 0.75, 1]);
    expect(axisTicks(37)).toEqual([0, 10, 20, 30, 40]);
    expect(axisTicks(2, { integer: true })).toEqual([0, 1, 2]);
    expect(axisTicks(0)).toEqual([0, 1]);
  });

  it('splits lines at gaps', () => {
    expect(lineSegments([null, 1, 2, null, 0, null])).toEqual([[1, 2], [4]]);
  });
});

describe('format', () => {
  const de = formatters('de');
  it('formats for the locale and shows missing values as a dash', () => {
    expect(de.formatPercent(0.1234)).toBe('12,3 %'.replace(' ', '\u00a0'));
    expect(de.formatDuration(850)).toBe('850 ms');
    expect(de.formatDuration(1540)).toBe('1,5 s');
    expect(de.formatPercentagePoints(-0.05)).toBe('-5 pp');
    expect([de.formatNumber(null), de.formatPercent(undefined), de.formatDuration(null), de.formatDate('x')]).toEqual(['–', '–', '–', '–']);
  });
});

describe('return path', () => {
  it('accepts only local application paths', () => {
    expect(safeReturnTo('/antworten?bot=a#x')).toBe('/antworten?bot=a#x');
    for (const value of [null, '', 'https://evil.example', '//evil.example', '/\\evil.example', '/\t/evil.example', '/.//evil.example', '/login', '/api/session']) {
      expect(safeReturnTo(value)).toBeNull();
    }
  });
});

describe('scopes', () => {
  it('maps scopes to views and the landing page', () => {
    expect(canView({ scopes: ['quality:admin'] }, 'benchmarks')).toBe(true);
    expect(canView({ scopes: ['analytics:read'] }, 'answers')).toBe(false);
    expect(landingPath({ scopes: ['analytics:read', 'eval:run'] })).toBe('/');
    expect(landingPath({ scopes: ['answers:read'] })).toBe('/antworten');
    expect(landingPath({ scopes: ['events:write', 'content:read'] })).toBeNull();
  });
});

describe('requests', () => {
  it('omits empty query values', () => {
    expect(withQuery('/answers', { bot_id: 'a b', cursor: undefined, collection: '', include: false })).toBe('/answers?bot_id=a+b&include=false');
    expect(withQuery('/me')).toBe('/me');
  });

  it('accepts an empty answer', async () => {
    expect(await readPulseResponse(new Response(null, { status: 204 }))).toBeUndefined();
  });

  it('derives an error code when the body has none', () => {
    expect(errorFromBody(409, { code: 'run_finished', detail: 'x' })).toMatchObject({ code: 'run_finished', detail: 'x' });
    expect(errorFromBody(403, undefined).code).toBe('scope_required');
    expect(errorFromBody(418, null).code).toBe('unexpected');
  });
});

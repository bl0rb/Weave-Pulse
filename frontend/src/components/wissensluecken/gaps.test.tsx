// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { translate } from '@/i18n/messages';
import type { Translate } from '@/i18n/provider';
import { NONE_COLLECTION, collectionLabel, collectionLabels } from '@/lib/collections';
import type { AnalyticsSummary, AnswerSummary, Me, MetricBlock, RateCell } from '@/lib/pulse-types';
import { SessionProvider } from '@/lib/session-context';
import { jsonResponse, makeMe } from '@/test-stubs/fixtures';
import { gapCell, gapGranularity, gapRows, previousRange } from './gap-data';
import { GapsView } from './gaps-view';

const navigation = vi.hoisted(() => ({ search: '', replace: vi.fn() }));

vi.mock('next/navigation', () => ({
  usePathname: () => '/wissensluecken',
  useRouter: () => ({ replace: navigation.replace }),
  useSearchParams: () => new URLSearchParams(navigation.search),
}));

const HIDDEN: RateCell = { value: null, n: null, suppressed: true };

function block(rates: Partial<Pick<MetricBlock, 'no_context_rate' | 'clarify_rate' | 'positive_feedback_rate'>> = {}) {
  return {
    completed: 50,
    no_context_rate: { value: 0.2, n: 50 },
    clarify_rate: { value: 0.1, n: 50 },
    positive_feedback_rate: { value: 0.7, n: 10 },
    suppressed: false,
    ...rates,
  } as MetricBlock;
}

const hiddenBlock = {
  ...block({ no_context_rate: HIDDEN, clarify_rate: HIDDEN, positive_feedback_rate: HIDDEN }),
  completed: null,
  suppressed: true,
};

const summary = (groups: AnalyticsSummary['groups'], buckets: AnalyticsSummary['buckets'] = null) =>
  ({ ...block(), groups, buckets }) as AnalyticsSummary;

function answer(id: string, overrides: Partial<AnswerSummary> = {}): AnswerSummary {
  return {
    answer_id: id,
    installation_id: 'weave-demo-01',
    status: 'completed',
    occurred_at: '2026-12-20T10:00:00Z',
    purpose: 'production',
    is_benchmark: false,
    collection_scope: ['service', 'billing'],
    channel: 'chat',
    bot_id: 'service-bot',
    model: null,
    index_version: null,
    outcome: 'no_context',
    error_code: null,
    stage: null,
    duration_ms: null,
    ttft_ms: null,
    source_count: 3,
    cited_source_count: 0,
    citation_known: true,
    feedback: { revision: 1, rating: 'wrong', reason_code: 'missing_source', occurred_at: null },
    conflict: false,
    ...overrides,
  };
}

describe('gap data', () => {
  it('derives counts from published rates and never from suppressed ones', () => {
    expect(gapCell(block(), 'no_context')).toEqual({ count: 10, share: 0.2, n: 50, suppressed: false });
    expect(gapCell(block(), 'negative')).toMatchObject({ count: 3, n: 10, suppressed: false });
    expect(gapCell(hiddenBlock, 'clarify')).toEqual({ count: null, share: null, n: null, suppressed: true });
    expect(gapCell(block({ positive_feedback_rate: { value: null, n: 0 } }), 'negative')).toEqual({
      count: 0,
      share: null,
      n: 0,
      suppressed: false,
    });
  });

  it('compares groups with the previous period and hides comparisons with suppressed values', () => {
    const rows = gapRows(
      summary([
        { ...hiddenBlock, value: 'hr' },
        { ...block(), value: 'billing' },
        { ...block({ no_context_rate: { value: 0.4, n: 50 } }), value: 'service' },
        { ...block({ no_context_rate: { value: 0, n: 50 } }), value: 'it' },
      ]),
      summary([
        { ...block({ no_context_rate: { value: 0.3, n: 50 }, clarify_rate: HIDDEN }), value: 'service' },
        { ...block(), value: 'hr' },
      ]),
    );
    expect(rows.map((row) => row.collection)).toEqual(['service', 'billing', 'it', 'hr']);
    expect(rows[0].gaps.no_context.change).toEqual({ state: 'value', value: expect.closeTo(0.1) });
    expect(rows[0].gaps.clarify.change).toEqual({ state: 'suppressed' });
    expect(rows[1].gaps.no_context.change).toEqual({ state: 'none' });
    expect(rows[3].gaps.no_context).toEqual({
      count: null,
      share: null,
      n: null,
      suppressed: true,
      change: { state: 'suppressed' },
    });
  });

  it('compares a custom period with the preceding days of the same length', () => {
    expect(previousRange({ range: 'custom', from: '2026-11-25', to: '2026-12-22' })).toEqual({
      from: '2026-10-28T00:00:00Z',
      to: '2026-11-25T00:00:00Z',
    });
    expect(gapGranularity({ from: '2026-12-16', to: '2026-12-22' })).toBe('day');
    expect(gapGranularity({ from: '2026-11-25', to: '2026-12-22' })).toBe('week');
    expect(gapGranularity({ from: '2025-12-23', to: '2026-12-22' })).toBe('month');
  });
});

describe('collection labels', () => {
  it('names answers without a knowledge space', () => {
    const t: Translate = (key, vars) => translate('de', key, vars);
    expect(collectionLabel('service', t)).toBe('service');
    expect(collectionLabels(['service', NONE_COLLECTION], t)).toBe('service, Ohne Wissensbereich');
  });
});

describe('GapsView', () => {
  let requests: URL[];

  beforeEach(() => {
    navigation.search = '';
    navigation.replace.mockReset();
    requests = [];
    vi.stubGlobal('fetch', async (input: string) => {
      const url = new URL(input, 'http://localhost');
      requests.push(url);
      if (url.pathname.endsWith('/answers')) return jsonResponse({ items: [answer('a-1')], next_cursor: null });
      return jsonResponse(
        url.searchParams.has('group_by')
          ? summary([
              { ...block(), value: 'service' },
              { ...hiddenBlock, value: 'billing' },
            ])
          : summary(null, []),
      );
    });
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  const show = (me: Partial<Me> = {}) =>
    render(
      <SessionProvider me={makeMe(me)}>
        <GapsView />
      </SessionProvider>,
    );
  const requested = (path: string) => requests.filter((url) => url.pathname === `/api/pulse${path}`);

  it('labels a filter for answers without a knowledge space even without the right to them', () => {
    navigation.search = `collection=${NONE_COLLECTION}`;
    show();
    const filter = screen.getByRole<HTMLSelectElement>('combobox', { name: 'Wissensbereich' });
    expect(filter.value).toBe(NONE_COLLECTION);
    expect(filter.selectedOptions[0].textContent).toBe('Ohne Wissensbereich');
  });

  it('lists collections with counts, marks small groups and links to the answers', async () => {
    show();
    const table = await screen.findByRole('table', { name: 'Nach Wissensbereich' });
    const service = within(table).getByRole('link', { name: 'service' }).closest('tr')!;
    const billing = within(table).getByRole('link', { name: 'billing' }).closest('tr')!;
    expect(service.textContent).toContain('10');
    expect(service.textContent).toContain('20');
    expect(service.textContent).toMatch(/30\s% von 10 Bewertungen/);
    expect(within(billing).getAllByText('Ausgeblendet')).toHaveLength(4);
    expect(billing.textContent).not.toMatch(/\d/);
    expect(
      within(service)
        .getByRole('link', { name: '5 – Rückfrage gestellt (service): Antworten zeigen' })
        .getAttribute('href'),
    ).toBe('/wissensluecken?collection=service&gap=clarify#gap-answers');

    const detail = await screen.findByRole('link', { name: /^Antwort vom/ });
    expect(detail.getAttribute('href')).toBe('/antworten/a-1?installation=weave-demo-01');
    expect(screen.getByRole('region', { name: 'Entwicklung' }).textContent).toContain('Keine Daten für diesen Zeitraum');
    expect(screen.getByText('Quelle fehlt')).toBeTruthy();
    expect(requested('/answers')[0].searchParams.get('outcome')).toBe('no_context');
  });

  it('applies the selection from the address but always compares all collections', async () => {
    navigation.search = 'collection=service&gap=negative';
    show();
    await screen.findByRole('link', { name: /^Antwort vom/ });
    const [list] = requested('/answers');
    expect(list.searchParams.get('rating')).toBe('negative');
    expect(list.searchParams.get('outcome')).toBeNull();
    expect(list.searchParams.get('collection')).toBe('service');
    const summaries = requested('/analytics/summary').map((url) => url.searchParams);
    expect(summaries.filter((params) => params.get('group_by') === 'collection').map((params) => params.get('collection'))).toEqual([
      null,
      null,
    ]);
    expect(summaries.find((params) => params.has('granularity'))?.get('collection')).toBe('service');
    expect(screen.getByRole('button', { name: 'Negativ bewertet', pressed: true })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Rückfrage gestellt', pressed: false }));
    expect(navigation.replace).toHaveBeenCalledWith('/wissensluecken?collection=service&gap=clarify', { scroll: false });
  });

  it.each(['no_context', 'clarify', 'negative'])('asks once for production answers of the kind %s', async (kind) => {
    navigation.search = `gap=${kind}`;
    vi.stubGlobal('fetch', async (input: string) => {
      const url = new URL(input, 'http://localhost');
      requests.push(url);
      if (!url.pathname.endsWith('/answers')) return jsonResponse(summary([], []));
      return jsonResponse(
        url.searchParams.get('scope') === 'production'
          ? { items: [answer('a-1')], next_cursor: null }
          : { items: [answer('b-1', { is_benchmark: true, purpose: 'benchmark' })], next_cursor: 'more' },
      );
    });
    show();
    const detail = await screen.findByRole('link', { name: /^Antwort vom/ });
    expect(detail.getAttribute('href')).toContain('/antworten/a-1');
    expect(requested('/answers').map((url) => url.searchParams.get('limit'))).toEqual(['25']);
    expect(screen.queryByText('Keine offenen Fälle')).toBeNull();
  });

  it('leaves periods after the data status open and marks the current one as incomplete', async () => {
    navigation.search = 'range=custom&from=2026-12-20&to=2026-12-23';
    vi.stubGlobal('fetch', async (input: string) =>
      jsonResponse(
        input.includes('/answers')
          ? { items: [], next_cursor: null }
          : {
              ...summary([], [
                { ...block(), period_start: '2026-12-20T00:00:00Z', period_end: '2026-12-21T00:00:00Z' },
              ]),
              as_of: '2026-12-22T12:00:00Z',
            },
      ),
    );
    show();
    const trend = await screen.findByRole('table', { name: 'Entwicklung' });
    const rows = within(trend).getAllByRole('row').slice(1);
    expect(rows.map((row) => within(row).getAllByRole('cell').map((cell) => cell.textContent))).toEqual([
      ['20. Dezember 2026', '10', '5', '3'],
      ['21. Dezember 2026', '0', '0', '0'],
      ['22. Dezember 2026 (unvollständig)', '0', '0', '0'],
      ['23. Dezember 2026', '–', '–', '–'],
    ]);
  });

  it('shows the empty state without requesting summaries while no installation is known', async () => {
    show({ installations: [] });
    expect(await screen.findByText('Keine Antworten im Zeitraum')).toBeTruthy();
    await waitFor(() => expect(requested('/answers')).toHaveLength(1));
    expect(requested('/analytics/summary')).toHaveLength(0);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.queryByRole('table', { name: 'Nach Wissensbereich' })).toBeNull();
  });

  it('works without analytics access and then requests no summaries', async () => {
    show({ scopes: ['answers:read'] });
    await screen.findByRole('link', { name: /^Antwort vom/ });
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('Auswertungen'));
    expect(requested('/analytics/summary')).toHaveLength(0);
    expect(screen.queryByRole('table', { name: 'Nach Wissensbereich' })).toBeNull();
  });
});

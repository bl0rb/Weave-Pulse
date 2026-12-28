// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PulseApiError } from '@/lib/pulse-error';
import type { AnalyticsQuery, AnalyticsSummary, Me, MetricBlock } from '@/lib/pulse-types';
import { SessionProvider } from '@/lib/session-context';
import { makeMe } from '@/test-stubs/fixtures';
import { availableGranularities, chartPoints, countMetric, quantileMetric, rateMetric, sortGroups } from './metrics';
import { OverviewView } from './overview-view';

const mocks = vi.hoisted(() => ({
  search: '',
  replace: vi.fn(),
  refresh: vi.fn(),
  analyticsSummary: vi.fn(),
}));

vi.mock('next/navigation', () => ({
  usePathname: () => '/',
  useRouter: () => ({ replace: mocks.replace, refresh: mocks.refresh }),
  useSearchParams: () => new URLSearchParams(mocks.search),
}));
vi.mock('@/lib/pulse-browser', () => ({ pulse: { analyticsSummary: mocks.analyticsSummary } }));

function block(overrides: Partial<MetricBlock> = {}): MetricBlock {
  return {
    requests: 1200,
    completed: 1100,
    failed: 60,
    cancelled: 40,
    answered: 900,
    clarify_rate: { value: 0.125, n: 1100 },
    no_context_rate: { value: 0.05, n: 1100 },
    citation_rate: { value: 0.8, n: 850 },
    citation_unknown: 50,
    positive_feedback_rate: { value: 0.75, n: 200 },
    feedback_unknown_rating: 0,
    feedback_coverage: { value: 0.2, n: 1000 },
    latency_ms: { median: 1500, p95: 4800, n: 1100 },
    ttft_ms: { median: 420, p95: 900, n: 1000 },
    tokens: { input_tokens: 1234567, output_tokens: 98765, n: 1080 },
    token_usage_unknown: 20,
    conflicts: 3,
    suppressed: false,
    ...overrides,
  };
}

const hiddenBlock = () =>
  block({
    requests: null,
    completed: null,
    failed: null,
    cancelled: null,
    answered: null,
    clarify_rate: { value: null, n: null, suppressed: true },
    no_context_rate: { value: null, n: null, suppressed: true },
    citation_rate: { value: null, n: null, suppressed: true },
    citation_unknown: null,
    positive_feedback_rate: { value: null, n: null, suppressed: true },
    feedback_unknown_rating: null,
    feedback_coverage: { value: null, n: null, suppressed: true },
    latency_ms: { median: null, p95: null, n: null, suppressed: true },
    ttft_ms: { median: null, p95: null, n: null, suppressed: true },
    tokens: { input_tokens: null, output_tokens: null, n: null, suppressed: true },
    token_usage_unknown: null,
    conflicts: null,
    suppressed: true,
  });

function summary(query: AnalyticsQuery, overrides: Partial<AnalyticsSummary> = {}): AnalyticsSummary {
  return {
    tenant_id: 'demo',
    installation_id: 'weave-demo-01',
    from: '2026-12-01T00:00:00Z',
    to: '2026-12-05T00:00:00Z',
    filters: {
      bot_id: query.bot_id ?? null,
      collection: query.collection ?? null,
      metadata_key: query.metadata_key ?? null,
      metadata_value: query.metadata_value ?? null,
    },
    as_of: '2026-12-03T12:00:00Z',
    completeness: 'unknown',
    min_group_size: 5,
    ...block(),
    granularity: query.granularity ?? null,
    buckets: query.granularity
      ? [
          { period_start: '2026-12-01T00:00:00Z', period_end: '2026-12-02T00:00:00Z', ...block({ requests: 30 }) },
          { period_start: '2026-12-03T00:00:00Z', period_end: '2026-12-04T00:00:00Z', ...hiddenBlock() },
        ]
      : null,
    group_by: query.group_by ?? null,
    groups: query.group_by
      ? [
          { value: 'archive', ...hiddenBlock() },
          { value: 'billing', ...block({ requests: 300 }) },
          { value: 'service', ...block({ requests: 900 }) },
        ]
      : null,
    data_gaps: { events_failed: 3, feedback_unassigned: { pending: 4, orphaned: 2 } },
    ...overrides,
  };
}

const answerWith = (overrides: Partial<AnalyticsSummary> = {}) =>
  mocks.analyticsSummary.mockImplementation(async (query: AnalyticsQuery) => summary(query, overrides));

const mount = (me: Partial<Me> = {}) =>
  render(
    <SessionProvider me={makeMe(me)}>
      <OverviewView />
    </SessionProvider>,
  );

const card = async (name: string) => {
  const group = await screen.findByRole('group', { name });
  await waitFor(() => expect(group.getAttribute('aria-busy')).toBeNull());
  return group.textContent;
};
const mainQueries = () =>
  mocks.analyticsSummary.mock.calls.map(([query]) => query as AnalyticsQuery).filter((query) => query.granularity);

beforeEach(() => {
  mocks.search = 'range=custom&from=2026-12-01&to=2026-12-04';
  mocks.replace.mockReset();
  mocks.refresh.mockReset();
  mocks.analyticsSummary.mockReset();
});
afterEach(cleanup);

describe('metrics', () => {
  it('separates values, missing data and suppressed cells', () => {
    expect(countMetric(0)).toEqual({ state: 'value', value: 0 });
    expect(countMetric(null)).toEqual({ state: 'suppressed' });
    expect(rateMetric({ value: null, n: 0 })).toEqual({ state: 'empty' });
    expect(rateMetric({ value: null, n: null, suppressed: true })).toEqual({ state: 'suppressed' });
    const partly = { median: 1200, p95: null, p95_suppressed: true, n: 40 };
    expect(quantileMetric(partly, 'median')).toEqual({ state: 'value', value: 1200 });
    expect(quantileMetric(partly, 'p95')).toEqual({ state: 'suppressed' });
    expect(quantileMetric({ median: null, p95: null, n: 6 }, 'median')).toEqual({ state: 'suppressed' });
  });

  it('fills periods without answers, leaves future periods open and marks suppressed ones', () => {
    const points = chartPoints(
      summary({ granularity: 'day' }),
      'day',
      [{ id: 'requests', metric: (row) => countMetric(row.requests) }],
      0,
    );
    expect(points.map((point) => [point.values.requests, point.suppressed, point.partial])).toEqual([
      [30, [], false],
      [0, [], false],
      [null, ['requests'], true],
      [null, [], false],
    ]);
  });

  it('offers only resolutions that stay readable', () => {
    expect(availableGranularities({ from: '2026-12-01', to: '2026-12-28' })).toEqual(['day', 'week', 'month']);
    expect(availableGranularities({ from: '2026-01-01', to: '2026-12-28' })).toEqual(['week', 'month']);
    expect(availableGranularities({ from: '2020-01-01', to: '2026-12-28' })).toEqual(['month']);
  });

  it('orders groups by requests with suppressed ones last', () => {
    expect(sortGroups(summary({ group_by: 'bot' }).groups ?? []).map((group) => group.value)).toEqual([
      'service',
      'billing',
      'archive',
    ]);
  });
});

describe('OverviewView', () => {
  it('shows every key figure with its basis', async () => {
    answerWith();
    mount();
    expect(await card('Anfragen')).toContain('1.200');
    expect(await card('Rückfragequote')).toMatch(/12,5\s%.*1\.100 abgeschlossenen/);
    expect(await card('Kein Wissen gefunden')).toMatch(/5\s%/);
    expect(await card('Quellenquote')).toMatch(/80\s%.*850/);
    expect(await card('Positive Bewertungen')).toMatch(/75\s%.*200 Bewertungen/);
    expect(await card('Bewertungsabdeckung')).toMatch(/20\s%.*1\.000/);
    expect(await card('Antwortzeit')).toMatch(/1,5 s.*P50.*4,8 s.*P95/);
    expect(await card('Zeit bis zum ersten Token')).toMatch(/420 ms.*900 ms/);
    expect(await card('Token')).toMatch(/1\.234\.567.*98\.765/);
    expect(screen.getByRole('status').textContent).toMatch(/^Stand: /);
    expect(screen.queryByText(/Vollständigkeit/)).toBeNull();
    expect(screen.getByText(/Stand:/)).toBeTruthy();
  });

  it('marks suppressed cells and explains them', async () => {
    answerWith({
      positive_feedback_rate: { value: null, n: null, suppressed: true },
      latency_ms: { median: 1500, p95: null, p95_suppressed: true, n: 40 },
    });
    mount({ min_group_size: 7 });
    expect(await card('Positive Bewertungen')).toMatch(/Ausgeblendet.*unter 7/);
    expect(await card('Antwortzeit')).toMatch(/1,5 s.*Ausgeblendet/);
    const row = screen.getByRole('row', { name: /archive/ });
    const hidden = within(row).getAllByText('Ausgeblendet');
    expect(hidden).toHaveLength(11);
    expect(hidden[0].getAttribute('title')).toContain('weniger als 7 Antworten');
  });

  it('requests the filtered period and reads resolution and grouping from the address', async () => {
    mocks.search += '&collection=billing&meta=document_type&group=metadata&granularity=week';
    answerWith();
    mount();
    await card('Anfragen');
    expect(mainQueries()).toEqual([
      expect.objectContaining({
        from: '2026-12-01T00:00:00Z',
        to: '2026-12-05T00:00:00Z',
        collection: 'billing',
        metadata_key: 'document_type',
        granularity: 'week',
        group_by: 'metadata',
      }),
    ]);
    expect(screen.getByRole('columnheader', { name: 'Metadatum „document_type“' })).toBeTruthy();
  });

  it('does not offer or request grouping by collection while one is selected', async () => {
    mocks.search += '&collection=billing&meta=document_type&group=collection';
    answerWith();
    mount();
    await card('Anfragen');
    expect(mainQueries()).toEqual([expect.objectContaining({ collection: 'billing', group_by: 'bot' })]);
    const options = within(screen.getByLabelText('Gruppieren nach')).getAllByRole('option');
    expect(options.map((option) => (option as HTMLOptionElement).value)).toEqual(['bot', 'metadata']);
    expect(screen.getByText(/solange oben keiner im Filter steht/)).toBeTruthy();
  });

  it('explains too many metadata values and leads back to a possible grouping', async () => {
    mocks.search += '&meta=document_id&group=metadata';
    mocks.analyticsSummary.mockRejectedValue(new PulseApiError(422, 'too_many_group_values'));
    mount();
    expect((await screen.findByRole('alert')).textContent).toContain('zu viele verschiedene Werte');
    expect(screen.queryByRole('button', { name: 'Erneut versuchen' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Nach Bot gruppieren' }));
    const target = mocks.replace.mock.lastCall?.[0];
    expect(target).toContain('meta=document_id');
    expect(target).not.toContain('group=');
  });

  it('includes the current day after a refresh past midnight UTC', async () => {
    mocks.search = 'range=this-month';
    vi.useFakeTimers({ now: new Date('2026-12-31T20:00:00Z'), toFake: ['Date'] });
    try {
      answerWith();
      mount();
      await card('Anfragen');
      expect(mainQueries()).toHaveLength(1);
      vi.setSystemTime(new Date('2027-01-01T09:00:00Z'));
      fireEvent.click(screen.getByRole('button', { name: 'Aktualisieren' }));
      await waitFor(() => expect(mainQueries()).toHaveLength(2));
      expect(mainQueries()[1]).toMatchObject({ from: '2027-01-01T00:00:00Z', to: '2027-01-02T00:00:00Z' });
    } finally {
      vi.useRealTimers();
    }
  });

  it('never groups by metadata without a key', async () => {
    mocks.search += '&group=metadata&granularity=hour';
    answerWith();
    mount();
    await card('Anfragen');
    expect(mainQueries()).toEqual([expect.objectContaining({ granularity: 'day', group_by: 'bot' })]);
  });

  it('writes resolution, grouping and bot to the address', async () => {
    answerWith();
    mount();
    await card('Anfragen');
    fireEvent.change(screen.getByLabelText('Auflösung'), { target: { value: 'week' } });
    expect(mocks.replace.mock.lastCall?.[0]).toContain('granularity=week');
    fireEvent.change(screen.getByLabelText('Gruppieren nach'), { target: { value: 'collection' } });
    expect(mocks.replace.mock.lastCall?.[0]).toContain('group=collection');
    await waitFor(() => expect(within(screen.getByLabelText('Bot')).getAllByRole('option')).toHaveLength(4));
    fireEvent.change(screen.getByLabelText('Bot'), { target: { value: 'service' } });
    expect(mocks.replace.mock.lastCall?.[0]).toContain('bot=service');
  });

  it('shows data gaps and hides unassigned feedback without the permission', async () => {
    answerWith();
    mount();
    const gaps = await screen.findByRole('region', { name: 'Datenlücken' });
    expect(gaps.textContent).toMatch(/Fehlgeschlagene Anfragen60/);
    expect(gaps.textContent).toMatch(/Abgebrochene Anfragen40/);
    expect(gaps.textContent).toMatch(/Wartende Bewertungen4/);
    expect(gaps.textContent).toMatch(/Verwaiste Bewertungen2/);
    expect(gaps.textContent).toMatch(/Nicht verarbeitete Ereignisse3/);
    cleanup();
    answerWith({ data_gaps: { events_failed: null, feedback_unassigned: { pending: null, orphaned: null } } });
    mount({ scopes: ['analytics:read'] });
    const restricted = await screen.findByRole('region', { name: 'Datenlücken' });
    expect(within(restricted).getAllByText('Nicht sichtbar')).toHaveLength(3);
    expect(within(restricted).queryByText('Ausgeblendet')).toBeNull();
  });

  it('replaces charts and groups when there are no answers', async () => {
    answerWith({ requests: 0, buckets: [], groups: [] });
    mount();
    expect(await screen.findByText('Keine Antworten im Zeitraum')).toBeTruthy();
    expect(screen.queryByRole('table')).toBeNull();
  });

  it('shows the empty state without requests while no installation is known', async () => {
    answerWith();
    mount({ installations: [] });
    expect(await screen.findByText('Keine Antworten im Zeitraum')).toBeTruthy();
    expect(screen.queryByRole('status')).toBeNull();
    expect(screen.queryByRole('alert')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Aktualisieren' }));
    expect(mocks.refresh).toHaveBeenCalledOnce();
    expect(mocks.analyticsSummary).not.toHaveBeenCalled();
  });

  it('explains a chart whose periods are all suppressed', async () => {
    answerWith({
      buckets: [{ period_start: '2026-12-01T00:00:00Z', period_end: '2026-12-02T00:00:00Z', ...hiddenBlock() }],
    });
    mount();
    const latency = await screen.findByRole('region', { name: 'Antwortzeit' });
    expect(latency.textContent).toContain('gröberen Auflösung');
    expect(within(latency).queryByRole('img')).toBeNull();
  });

  it('explains an error and recovers on retry', async () => {
    mocks.analyticsSummary.mockRejectedValue(new PulseApiError(503, 'unavailable'));
    mount();
    expect((await screen.findByRole('alert')).textContent).toContain('Datenspeicher');
    expect(screen.queryByRole('group', { name: 'Kennzahlen' })).toBeNull();
    answerWith();
    fireEvent.click(screen.getByRole('button', { name: 'Erneut versuchen' }));
    expect(await card('Anfragen')).toContain('1.200');
  });
});

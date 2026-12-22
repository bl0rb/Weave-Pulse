// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AnswerDetail, AnswerSource, AnswerSummary, Me } from '@/lib/pulse-types';
import { SessionProvider } from '@/lib/session-context';
import { jsonResponse, makeMe } from '@/test-stubs/fixtures';
import { AnswerDetailView } from './answer-detail-view';
import { answerHref, answersHref } from './answer-links';
import { AnswersView } from './answers-view';

const navigation = vi.hoisted(() => ({ search: '', replace: vi.fn() }));

vi.mock('next/navigation', () => ({
  usePathname: () => '/antworten',
  useRouter: () => ({ replace: navigation.replace, refresh: vi.fn() }),
  useSearchParams: () => new URLSearchParams(navigation.search),
}));

const ANSWER_ID = '0b9c8d7e-1111-4222-8333-444455556666';
const QUESTION = 'Wie lange gilt die Garantie?';

const summary: AnswerSummary = {
  answer_id: ANSWER_ID,
  installation_id: 'weave-demo-01',
  status: 'completed',
  occurred_at: '2026-12-20T10:15:00Z',
  purpose: 'production',
  is_benchmark: false,
  collection_scope: ['service', 'billing'],
  channel: 'chat_stream',
  bot_id: 'service-bot',
  model: 'local/model-a',
  index_version: 'idx-42',
  outcome: 'answered',
  error_code: null,
  stage: null,
  duration_ms: 2400,
  ttft_ms: 600,
  source_count: 2,
  cited_source_count: 1,
  citation_known: true,
  feedback: { revision: null, rating: null, reason_code: null, occurred_at: null },
  conflict: false,
};

const source: AnswerSource = {
  position: 0,
  lineage_id: 'lineage-second',
  source_job_id: 'job-2',
  document_version: 'v7',
  citation_id: null,
  collection: 'service',
  rank: 2,
  score_type: 'rerank',
  score: 0.51239,
  used: false,
  cited: null,
  metadata: { document_type: 'manual', tags: ['a', 'b'] },
};

const detail: AnswerDetail = {
  ...summary,
  feedback: {
    revision: 2,
    rating: 'wrong',
    reason_code: 'incomplete',
    occurred_at: '2026-12-20T11:00:00Z',
    history: [
      {
        revision: 1,
        action: 'upserted',
        rating: 'helpful',
        reason_code: null,
        occurred_at: '2026-12-20T10:30:00Z',
        received_at: '2026-12-20T10:30:01Z',
        state: 'attached',
      },
      {
        revision: 2,
        action: 'upserted',
        rating: 'wrong',
        reason_code: 'incomplete',
        occurred_at: '2026-12-20T11:00:00Z',
        received_at: '2026-12-20T11:00:01Z',
        state: 'attached',
      },
    ],
  },
  schema_version: '1.0',
  profile: 'full',
  run_id: null,
  query_id: null,
  trace_id: null,
  bot_version: 'sha-bot-7',
  guard_reason: 'custom_guard',
  input_tokens: 1200,
  output_tokens: 300,
  retrieval: { result_count: 8, scorer: 'reranker-a' },
  received_at: '2026-12-20T10:15:01Z',
  updated_at: '2026-12-20T11:00:01Z',
  conflict_event_ids: [],
  content_erased_at: null,
  sources: [source, { ...source, position: 1, lineage_id: 'lineage-first', rank: 1, used: true, cited: true }],
  checks: [
    {
      id: 'check-1',
      method: 'judge',
      method_version: '3',
      sample_kind: 'random',
      status: 'completed',
      model: 'judge-model',
      cost: 0.0012,
      cost_currency: 'EUR',
      attempts: 1,
      duration_ms: 900,
      created_at: '2026-12-20T12:00:00Z',
      finished_at: '2026-12-20T12:00:01Z',
    },
  ],
  check_status: 'completed',
  content: null,
};

const fetchMock = vi.fn<typeof fetch>();
const requests = () =>
  fetchMock.mock.calls
    .map(([url]) => new URL(String(url), 'http://localhost'))
    .filter((url) => url.pathname.startsWith('/api/pulse/answers'));
const respondWithList = (list: { items: AnswerSummary[]; next_cursor: string | null }) =>
  fetchMock.mockImplementation(async (url) =>
    jsonResponse(String(url).includes('/analytics/') ? { groups: [{ value: 'service-bot', requests: 9 }] } : list),
  );
const renderList = () =>
  render(
    <SessionProvider me={makeMe()}>
      <AnswersView />
    </SessionProvider>,
  );
const renderDetail = (me: Partial<Me> = {}) =>
  render(
    <SessionProvider me={makeMe(me)}>
      <AnswerDetailView answerId={ANSWER_ID} />
    </SessionProvider>,
  );
const rows = (table: HTMLElement) => within(table).getAllByRole('row').slice(1);

beforeEach(() => {
  navigation.search = '';
  navigation.replace.mockReset();
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('answer links', () => {
  it('carries the filters to the detail page and back', () => {
    expect(answerHref(summary, 'range=last-month&outcome=refused')).toBe(
      `/antworten/${ANSWER_ID}?range=last-month&outcome=refused&installation=weave-demo-01`,
    );
    expect(answersHref('range=last-month')).toBe('/antworten?range=last-month');
    expect(answersHref('')).toBe('/antworten');
  });
});

describe('AnswersView', () => {
  it('sends the filters, ignores unknown values and pages by cursor', async () => {
    navigation.search = 'bot=service-bot&collection=service&outcome=answered&rating=nonsense';
    fetchMock.mockImplementation(async (url) =>
      jsonResponse(
        String(url).includes('cursor=next-1')
          ? { items: [{ ...summary, bot_id: 'second-page' }], next_cursor: null }
          : { items: [summary], next_cursor: 'next-1' },
      ),
    );
    renderList();
    const table = await screen.findByRole('table');
    const [first] = requests();
    expect(first.pathname).toBe('/api/pulse/answers');
    expect(Object.fromEntries(first.searchParams)).toMatchObject({
      bot_id: 'service-bot',
      collection: 'service',
      outcome: 'answered',
      installation_id: 'weave-demo-01',
      limit: '25',
    });
    expect(first.searchParams.has('rating')).toBe(false);
    expect(first.searchParams.has('include_content')).toBe(false);
    expect(within(table).getByRole('link').getAttribute('href')).toContain(`/antworten/${ANSWER_ID}?bot=service-bot`);
    expect(within(table).getByText('1 von 2')).toBeTruthy();
    expect(within(table).getByText('Beantwortet')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Nächste' }));
    await screen.findByText('second-page');
    expect(requests().at(-1)?.searchParams.get('cursor')).toBe('next-1');
  });

  it('marks failed, conflicting and benchmark answers and unknown citations', async () => {
    respondWithList({
      items: [
        { ...summary, status: 'failed', outcome: null, source_count: 0, conflict: true },
        { ...summary, answer_id: 'other', citation_known: false, is_benchmark: true },
      ],
      next_cursor: null,
    });
    renderList();
    const [failed, benchmark] = rows(await screen.findByRole('table'));
    expect(within(failed).getByText('Fehlgeschlagen')).toBeTruthy();
    expect(within(failed).getByText('Widersprüchlich')).toBeTruthy();
    expect(within(benchmark).getByText('2, Zitate unbekannt')).toBeTruthy();
    expect(within(benchmark).getByText('Benchmark')).toBeTruthy();
  });

  it('writes the outcome filter to the address and explains an empty result', async () => {
    navigation.search = 'range=last-month';
    respondWithList({ items: [], next_cursor: null });
    renderList();
    await screen.findByText('Keine Antworten gefunden');
    expect(await within(screen.getByLabelText('Bot')).findByRole('option', { name: 'service-bot' })).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Ergebnis'), { target: { value: 'no_context' } });
    expect(navigation.replace).toHaveBeenCalledWith('/antworten?range=last-month&outcome=no_context', { scroll: false });
  });
});

describe('AnswerDetailView', () => {
  it('shows versions, tokens, ranked sources, feedback revisions and checks without content', async () => {
    navigation.search = 'range=last-month&installation=weave-demo-01';
    fetchMock.mockResolvedValue(jsonResponse(detail));
    renderDetail();
    const sources = rows(await screen.findByRole('table', { name: 'Quellen dieser Antwort nach Rang' }));
    expect(sources.map((row) => within(row).getAllByRole('cell')[1].textContent)).toEqual([
      'lineage-first',
      'lineage-second',
    ]);
    expect(within(sources[0]).getAllByText('Ja')).toHaveLength(2);
    expect(within(sources[1]).getByText('Unbekannt')).toBeTruthy();
    expect(within(sources[1]).getByText('0,5124')).toBeTruthy();
    expect(within(sources[1]).getByText('a, b')).toBeTruthy();
    for (const text of ['sha-bot-7', 'idx-42', 'custom_guard', '1.200', '1.500', '2,4 s', '600 ms']) {
      expect(screen.getByText(text)).toBeTruthy();
    }
    const history = rows(screen.getByRole('table', { name: /Verlauf der Rückmeldungen/ }));
    expect(history[0].textContent).toContain('aktuell');
    expect(history[0].textContent).toContain('Falsch');
    expect(history[1].textContent).toContain('Hilfreich');
    expect(screen.getByText('0,0012 EUR')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Zurück zu den Antworten' }).getAttribute('href')).toBe(
      '/antworten?range=last-month&installation=weave-demo-01',
    );
    expect(requests()).toHaveLength(1);
    expect(requests()[0].searchParams.get('installation_id')).toBe('weave-demo-01');
    expect(requests()[0].searchParams.has('include_content')).toBe(false);
  });

  it('links a benchmark answer to its run when the token may open it', async () => {
    const runId = '3f2b8c1e-5d4a-4c6b-9e7f-1a2b3c4d5e6f';
    fetchMock.mockImplementation(async () => jsonResponse({ ...detail, run_id: runId }));
    renderDetail();
    expect((await screen.findByRole('link', { name: runId })).getAttribute('href')).toBe(`/benchmarks/laeufe/${runId}`);
    cleanup();
    renderDetail({ scopes: ['answers:read'] });
    expect((await screen.findByText(runId)).closest('a')).toBeNull();
    cleanup();
    fetchMock.mockImplementation(async () => jsonResponse({ ...detail, run_id: 'nightly:7' }));
    renderDetail();
    expect((await screen.findByText('nightly:7')).closest('a')).toBeNull();
  });

  it('loads content only after an explicit click and drops it when hidden', async () => {
    fetchMock.mockImplementation(async (url) =>
      jsonResponse(
        String(url).includes('include_content=true')
          ? {
              ...detail,
              checks: [{ ...detail.checks[0], result: { score: 1 }, reason: 'gut belegt' }],
              content: {
                question: QUESTION,
                answer: '<b>Zwei Jahre</b>',
                passages: [{ citation_id: 'c-1', text: 'Garantie: 24 Monate' }],
                feedback_text: { '2': 'Es fehlt die Ausnahme' },
              },
            }
          : detail,
      ),
    );
    renderDetail();
    const reveal = await screen.findByRole('button', { name: 'Inhalte anzeigen' });
    expect(requests()).toHaveLength(1);
    fireEvent.click(reveal);
    await screen.findByText(QUESTION);
    expect(screen.getByText('<b>Zwei Jahre</b>')).toBeTruthy();
    expect(screen.getByText('Garantie: 24 Monate')).toBeTruthy();
    expect(screen.getByText('Kommentar zu Revision 2')).toBeTruthy();
    expect(screen.getByText(/gut belegt/)).toBeTruthy();
    expect(requests()).toHaveLength(2);
    fireEvent.click(screen.getByRole('button', { name: 'Inhalte ausblenden' }));
    expect(screen.queryByText(QUESTION)).toBeNull();
  });

  it('offers no content section without content:read', async () => {
    fetchMock.mockResolvedValue(jsonResponse(detail));
    renderDetail({ scopes: ['answers:read'] });
    await screen.findByRole('table', { name: 'Quellen dieser Antwort nach Rang' });
    expect(screen.queryByText('Inhalte')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Inhalte anzeigen' })).toBeNull();
  });

  it('explains erased content and a missing answer', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ ...detail, content_erased_at: '2026-12-21T08:00:00Z' }));
    renderDetail();
    expect(await screen.findByText(/Die Inhalte wurden am .* gelöscht/)).toBeTruthy();
    cleanup();
    fetchMock.mockResolvedValueOnce(jsonResponse({ code: 'not_found', detail: 'Answer not found' }, 404));
    renderDetail();
    await waitFor(() => expect(screen.getByText('Antwort nicht gefunden')).toBeTruthy());
    expect(screen.queryByRole('button', { name: 'Erneut versuchen' })).toBeNull();
  });
});

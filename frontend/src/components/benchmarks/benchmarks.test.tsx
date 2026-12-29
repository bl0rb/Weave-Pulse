// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { translate } from '@/i18n/messages';
import { PulseApiError } from '@/lib/pulse-error';
import type { ComparedCase, Me, RunCaseResult, RunComparison, RunDetail, RunSummary } from '@/lib/pulse-types';
import { SessionProvider } from '@/lib/session-context';
import { makeMe } from '@/test-stubs/fixtures';
import { BenchmarksView } from './benchmarks-view';
import { CompareView } from './compare-view';
import { GoldenSetView } from './golden-set-view';
import { caseErrorParts, comparisonReasons, matchesCaseFilter, parseGoldenSet, rankMetricKeys, sourceRows } from './model';
import { RunView } from './run-view';
import { caseErrorText } from './shared';

const navigation = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), search: '' }));
const api = vi.hoisted(() => ({
  listRuns: vi.fn(),
  getRun: vi.fn(),
  createRun: vi.fn(),
  cancelRun: vi.fn(),
  compareRun: vi.fn(),
  listGoldenSets: vi.fn(),
  getGoldenSet: vi.fn(),
  createGoldenSet: vi.fn(),
  deleteGoldenSet: vi.fn(),
}));

vi.mock('next/navigation', () => ({
  usePathname: () => '/benchmarks',
  useRouter: () => navigation,
  useSearchParams: () => new URLSearchParams(navigation.search),
}));
vi.mock('@/lib/pulse-browser', () => ({ pulse: api }));

const RUN_ID = '11111111-1111-4111-8111-111111111111';
const BASELINE_ID = '22222222-2222-4222-8222-222222222222';

const summary = (overrides: Partial<RunSummary> = {}): RunSummary => ({
  run_id: RUN_ID,
  installation_id: 'weave-demo-01',
  bot_id: 'support-bot',
  golden_set: 'support',
  version: 2,
  baseline_id: null,
  status: 'completed',
  result: null,
  cancel_requested: false,
  error: null,
  created_at: '2026-12-20T10:00:00+00:00',
  started_at: '2026-12-20T10:00:05+00:00',
  finished_at: '2026-12-20T10:01:05+00:00',
  ...overrides,
});

const result = (overrides: Partial<RunCaseResult> = {}): RunCaseResult => ({
  query_id: 'q-1',
  case_hash: 'hash',
  status: 'completed',
  answer_id: 'a-1',
  outcome: 'answered',
  outcome_matched: true,
  comparable: true,
  metrics: { chat: { comparable: true, ranked_ids: ['doc-a'], 'recall@1': 1, 'hit@1': 1, mrr: 1 } },
  versions: { bot_version: 'cfg-1' },
  required_facts_status: 'not_applicable',
  search_hits: [],
  chat_sources: [{ rank: 1, lineage_id: 'doc-a', collection: 'service', document_version: '3', cited: true }],
  search_latency_ms: 40,
  chat_latency_ms: 1500,
  error: null,
  ...overrides,
});

const detail = (overrides: Partial<RunDetail> = {}): RunDetail => ({
  ...summary(),
  config: { golden_set: 'support', version: 2, golden_set_hash: 'h', k_values: [1], min_coverage: 0.8 },
  versions: { bot_version: ['cfg-1', 'cfg-2'] },
  metrics: {
    cases: 2,
    completed: 2,
    errors: 0,
    coverage: 1,
    outcome_accuracy: { value: 0.5, n: 2 },
    chat: { comparable_cases: 2, 'recall@1': { value: 0.5, n: 2 }, 'hit@1': { value: 0.5, n: 2 }, mrr: { value: 0.75, n: 2 } },
    search: { comparable_cases: 0, 'recall@1': { value: null, n: 0 }, 'hit@1': { value: null, n: 0 }, mrr: { value: null, n: 0 } },
    latency_ms: { chat: { median: 1500, p95: 2400, n: 2 }, search: { median: 40, p95: 60, n: 2 } },
  },
  progress: { cases: 2, measured: 2 },
  comparison: null,
  results: [result(), result({ query_id: 'q-2', status: 'error', outcome: null, outcome_matched: null, metrics: {}, error: 'chat:weave_rejected:422' })],
  ...overrides,
});

const UNFINISHED = { metrics: {} as RunDetail['metrics'], versions: {} };
const NO_DELTA = { baseline: null, candidate: null, delta: null, n: 0 };
const comparedCase = (overrides: Partial<ComparedCase> = {}): ComparedCase => ({
  query_id: 'same',
  status: 'unchanged',
  labels: {},
  outcome: { expected: null, baseline: 'answered', candidate: 'answered' },
  changes: [],
  missing: [],
  not_compared: [],
  sources_changed: {},
  version_changes: { bot_version: { baseline: 'cfg-1', candidate: 'cfg-1', changed: false } },
  ...overrides,
});

const comparison = (overrides: Partial<RunComparison> = {}): RunComparison => ({
  run_id: RUN_ID,
  baseline_id: BASELINE_ID,
  result: 'inconclusive',
  coverage: { paired: 3, cases: 5, value: 0.6, min_coverage: 0.8 },
  summary: { regressed: 1, incomplete: 1, improved: 0, unchanged: 1 },
  version_changes: { bot_version: { changed: 1, unchanged: 1, unknown: 1 } },
  excluded_cases: [{ query_id: 'edited', reason: 'case_changed' }],
  metrics: {
    chat: { mrr: { baseline: 1, candidate: 0.5, delta: -0.5, n: 3 }, 'recall@1': { baseline: 0.5, candidate: 0.75, delta: 0.25, n: 3 } },
    search: { mrr: NO_DELTA },
    outcome_accuracy: NO_DELTA,
  },
  groups: [],
  cases: [
    comparedCase(),
    comparedCase({ query_id: 'gap', status: 'incomplete', missing: ['outcome'] }),
    comparedCase({
      query_id: 'worse',
      status: 'regressed',
      outcome: { expected: 'answered', baseline: 'answered', candidate: 'no_context' },
      changes: [
        { measurement: 'outcome', metric: 'outcome_matched', baseline: true, candidate: false },
        { measurement: 'chat', metric: 'mrr', baseline: 1, candidate: 0.5 },
      ],
      sources_changed: {
        chat: { added: ['doc-c'], removed: ['doc-b'], baseline: ['doc-a', 'doc-b'], candidate: ['doc-c', 'doc-a'] },
      },
      version_changes: { bot_version: { baseline: 'cfg-1', candidate: 'cfg-2', changed: true } },
    }),
  ],
  ...overrides,
});

const page = <T,>(items: T[]) => ({ items, next_cursor: null });
const show = (ui: ReactNode, me: Partial<Me> = {}) =>
  render(<SessionProvider me={makeMe({ eval_targets: ['weave-demo-01'], ...me })}>{ui}</SessionProvider>);
const rowOf = (text: string) => screen.getByText(text).closest('tr') as HTMLElement;

beforeEach(() => {
  vi.resetAllMocks();
  navigation.search = '';
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  api.listRuns.mockResolvedValue(page([]));
  api.listGoldenSets.mockResolvedValue(page([]));
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe('model', () => {
  it('orders metric keys and ignores other entries', () => {
    expect(rankMetricKeys({ mrr: 1, comparable: true, 'recall@10': 1, 'hit@1': 1, 'recall@3': 1, ranked_ids: [] })).toEqual([
      'recall@3',
      'recall@10',
      'hit@1',
      'mrr',
    ]);
  });

  it('derives the reasons of an inconclusive comparison', () => {
    expect(comparisonReasons(comparison()).map((reason) => reason.id)).toEqual(['incomplete', 'coverage']);
    expect(
      comparisonReasons({
        coverage: { paired: 0, cases: 4, value: 0, min_coverage: 0.8 },
        summary: { regressed: 0, incomplete: 0, improved: 0, unchanged: 0 },
      }),
    ).toEqual([{ id: 'noPairs' }]);
  });

  it('marks added, removed and moved sources', () => {
    const rows = sourceRows({ added: ['c'], removed: ['b'], baseline: ['a', 'b'], candidate: ['c', 'a'] });
    expect(rows.baseline.map((row) => row.state)).toEqual(['moved', 'removed']);
    expect(rows.candidate.map((row) => [row.state, row.otherRank])).toEqual([
      ['added', null],
      ['moved', 1],
    ]);
  });

  it('reads case errors of both calls', () => {
    expect(caseErrorParts('search:weave_rejected:422,chat:server_error:500')).toEqual([
      { call: 'search', code: 'weave_rejected', status: '422' },
      { call: 'chat', code: 'server_error', status: '500' },
    ]);
    const t = translate.bind(null, 'de');
    expect(caseErrorText(t, 'chat:server_error:500')).toBe('Chat-Kontext: Weave-Serverfehler (Status 500)');
    expect(caseErrorText(t, 'rate_limited')).toBe('zu viele Anfragen');
    expect(caseErrorText(t, 'search:embedding_error,chat:rerank_error')).toBe(
      'Suche: Bedeutungssuche ausgefallen; Chat-Kontext: Reranker ausgefallen',
    );
    expect(caseErrorText(t, 'chat:new_code')).toBe('Chat-Kontext: new_code');
  });

  it('filters compared cases', () => {
    const cases = comparison().cases;
    const ids = (filter: string | null) => cases.filter((entry) => matchesCaseFilter(entry, filter)).map((entry) => entry.query_id);
    expect(ids(null)).toHaveLength(3);
    expect(ids('incomplete')).toEqual(['gap']);
    expect(ids('sources')).toEqual(['worse']);
    expect(ids('outcome')).toEqual(['worse']);
    expect(ids('version')).toEqual(['worse']);
  });

  it('checks the basic shape of an uploaded set', () => {
    expect(parseGoldenSet('{')).toEqual({ ok: false, reason: 'json' });
    expect(parseGoldenSet('null')).toEqual({ ok: false, reason: 'shape' });
    expect(parseGoldenSet('{"name":"a","version":"1","cases":[{}]}')).toEqual({ ok: false, reason: 'shape' });
    expect(parseGoldenSet('{"name":"a","version":1,"cases":[]}')).toEqual({ ok: false, reason: 'shape' });
    expect(parseGoldenSet('{"name":"a","version":1,"cases":[{}]}')).toMatchObject({ ok: true, name: 'a', version: 1, cases: 1 });
  });
});

describe('BenchmarksView', () => {
  it('shows only what the scopes allow', async () => {
    show(<BenchmarksView />, { scopes: ['eval:run'] });
    await screen.findByText('Keine Läufe gefunden');
    expect(screen.getByRole('button', { name: 'Lauf starten' })).toBeTruthy();
    expect(screen.queryByText('Importieren')).toBeNull();
    expect(api.listGoldenSets).not.toHaveBeenCalled();
    cleanup();
    api.listRuns.mockClear();
    show(<BenchmarksView />, { scopes: ['quality:admin'] });
    await screen.findByText('Keine Fragensätze gefunden');
    expect(screen.getByRole('button', { name: 'Importieren' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Lauf starten' })).toBeNull();
    expect(api.listRuns).not.toHaveBeenCalled();
  });

  it('lists runs with badges and passes the URL filters on', async () => {
    navigation.search = 'status=completed&golden_set=support';
    api.listRuns.mockResolvedValue(page([summary({ result: 'regression', baseline_id: BASELINE_ID })]));
    show(<BenchmarksView />);
    const link = await screen.findByRole('link', { name: 'support v2' });
    expect(link.getAttribute('href')).toBe(`/benchmarks/laeufe/${RUN_ID}`);
    const row = within(link.closest('tr') as HTMLElement);
    expect(row.getByText('Abgeschlossen').className).toContain('success');
    expect(row.getByText('Verschlechtert').className).toContain('error');
    expect(row.getByRole('link', { name: 'Vergleichen' }).getAttribute('href')).toContain(`baseline_id=${BASELINE_ID}`);
    expect(api.listRuns.mock.calls[0][0]).toMatchObject({ status: 'completed', golden_set: 'support' });
    fireEvent.change(screen.getByLabelText('Status'), { target: { value: 'failed' } });
    expect(navigation.replace).toHaveBeenCalledWith('/benchmarks?status=failed&golden_set=support', { scroll: false });
  });
});

describe('start run', () => {
  const openDialog = () => {
    fireEvent.click(screen.getByRole('button', { name: 'Lauf starten' }));
    return within(screen.getByRole('dialog'));
  };

  it('starts a run with set, newest version and baseline', async () => {
    const set = { id: '1', k_values: [1], content_hash: 'h', created_at: null };
    api.listGoldenSets.mockResolvedValue(
      page([
        { ...set, name: 'support', version: 2, case_count: 12 },
        { ...set, id: '2', name: 'support', version: 1, case_count: 10 },
      ]),
    );
    api.listRuns.mockResolvedValue(page([summary({ run_id: BASELINE_ID })]));
    api.createRun.mockResolvedValue({ run_id: RUN_ID, status: 'queued' });
    show(<BenchmarksView />);
    const dialog = openDialog();
    await dialog.findByRole('option', { name: 'support' });
    fireEvent.change(dialog.getByLabelText('Fragensatz'), { target: { value: 'support' } });
    fireEvent.change(dialog.getByLabelText('Bot-ID'), { target: { value: ' support-bot ' } });
    expect(dialog.getByLabelText('Version')).toHaveProperty('value', '2');
    await waitFor(() => expect(dialog.getByLabelText('Vergleichslauf')).toHaveProperty('disabled', false));
    fireEvent.change(dialog.getByLabelText('Vergleichslauf'), { target: { value: BASELINE_ID } });
    fireEvent.click(dialog.getByRole('button', { name: 'Lauf starten' }));
    await waitFor(() => expect(navigation.push).toHaveBeenCalledWith(`/benchmarks/laeufe/${RUN_ID}`));
    expect(api.createRun).toHaveBeenCalledWith({
      installation_id: 'weave-demo-01',
      bot_id: 'support-bot',
      golden_set: 'support',
      version: 2,
      baseline_id: BASELINE_ID,
    });
  });

  it('lets eval:run tokens type the set and shows a refusal', async () => {
    api.createRun.mockRejectedValue(new PulseApiError(404, 'golden_set_not_found'));
    show(<BenchmarksView />, { scopes: ['eval:run'] });
    const dialog = openDialog();
    fireEvent.change(dialog.getByLabelText('Bot-ID'), { target: { value: 'bot' } });
    fireEvent.change(dialog.getByLabelText('Fragensatz'), { target: { value: 'support' } });
    fireEvent.change(dialog.getByLabelText('Version'), { target: { value: '9' } });
    fireEvent.click(dialog.getByRole('button', { name: 'Lauf starten' }));
    expect((await dialog.findByRole('alert')).textContent).toContain('Diese Version des Fragensatzes gibt es nicht.');
    expect(api.listGoldenSets).not.toHaveBeenCalled();
    expect(navigation.push).not.toHaveBeenCalled();
  });

  it('explains a missing target instead of offering a form', async () => {
    show(<BenchmarksView />, { eval_targets: [] });
    const dialog = openDialog();
    expect(dialog.getByText(/keine Installation mit Weave-Ziel/)).toBeTruthy();
    expect(dialog.queryByRole('button', { name: 'Lauf starten' })).toBeNull();
  });
});

describe('golden set upload', () => {
  const choose = (content: string) => {
    const file = new File([content], 'set.json', { type: 'application/json' });
    fireEvent.change(screen.getByLabelText('JSON-Datei'), { target: { files: [file] } });
  };

  it('refuses broken files and uploads a valid one unchanged', async () => {
    const body = { name: 'support', version: 3, cases: [{ query_id: 'q', question: 'Frage?' }] };
    api.createGoldenSet.mockResolvedValue(body);
    show(<BenchmarksView />);
    fireEvent.click(screen.getByRole('button', { name: 'Importieren' }));
    choose('{"name":');
    await screen.findByText('Die Datei enthält kein gültiges JSON.');
    expect(within(screen.getByRole('dialog')).getByRole('button', { name: 'Importieren' })).toHaveProperty('disabled', true);
    choose(JSON.stringify(body));
    await screen.findByText('support v3 mit einer Frage');
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Importieren' }));
    await waitFor(() => expect(navigation.push).toHaveBeenCalledWith('/benchmarks/fragensaetze/support/3'));
    expect(api.createGoldenSet).toHaveBeenCalledWith(body);
  });

  it('keeps the dialog open when the version exists with other content', async () => {
    api.createGoldenSet.mockRejectedValue(new PulseApiError(409, 'golden_set_conflict'));
    show(<BenchmarksView />);
    fireEvent.click(screen.getByRole('button', { name: 'Importieren' }));
    choose('{"name":"a","version":1,"cases":[{}]}');
    await screen.findByText('a v1 mit einer Frage');
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Importieren' }));
    expect((await screen.findByRole('alert')).textContent).toContain('bereits mit anderem Inhalt');
    expect(navigation.push).not.toHaveBeenCalled();
  });
});

describe('GoldenSetView', () => {
  beforeEach(() => {
    api.getGoldenSet.mockResolvedValue({
      id: '1',
      name: 'support',
      version: 2,
      k_values: [1, 5],
      content_hash: 'abcdef0123456789',
      case_count: 1,
      created_at: '2026-12-01T00:00:00',
      cases: [
        {
          query_id: 'q-1',
          question: 'Wie geht das?',
          expected_outcome: 'clarify',
          expected_lineage_ids: ['doc-a'],
          required_facts: ['Frist 14 Tage'],
          labels: { topic: 'account' },
          case_hash: 'h',
        },
      ],
    });
  });

  it('shows the cases with their expectations', async () => {
    show(<GoldenSetView name="support" version={2} />);
    const row = within((await screen.findByText('Wie geht das?')).closest('tr') as HTMLElement);
    for (const text of ['Rückfrage', 'doc-a', 'Frist 14 Tage', 'topic: account']) expect(row.getByText(text)).toBeTruthy();
  });

  it('names what is deleted, asks first and returns to the overview', async () => {
    api.deleteGoldenSet.mockResolvedValue(undefined);
    show(<GoldenSetView name="support" version={2} />);
    await screen.findByText('Wie geht das?');
    fireEvent.click(screen.getByRole('button', { name: 'Fragensatz löschen' }));
    const dialog = within(screen.getByRole('dialog', { name: 'Fragensatz support v2 löschen?' }));
    expect(dialog.getByText('einer Frage und ihrer Erwartung')).toBeTruthy();
    expect(dialog.getByText('allen Läufen mit dieser Version und ihren Ergebnissen')).toBeTruthy();
    expect(api.deleteGoldenSet).not.toHaveBeenCalled();
    fireEvent.click(dialog.getByRole('button', { name: 'Endgültig löschen' }));
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith('/benchmarks'));
    expect(api.deleteGoldenSet).toHaveBeenCalledWith('support', 2);
  });

  it('stays on the page when a run still uses the version', async () => {
    api.deleteGoldenSet.mockRejectedValue(new PulseApiError(409, 'golden_set_in_use'));
    show(<GoldenSetView name="support" version={2} />);
    await screen.findByText('Wie geht das?');
    fireEvent.click(screen.getByRole('button', { name: 'Fragensatz löschen' }));
    fireEvent.click(screen.getByRole('button', { name: 'Endgültig löschen' }));
    expect((await screen.findByRole('alert')).textContent).toContain('läuft oder wartet gerade ein Lauf');
    expect(navigation.replace).not.toHaveBeenCalled();
  });

  it('hides deletion without quality:admin', async () => {
    show(<GoldenSetView name="support" version={2} />, { scopes: ['eval:run'] });
    await screen.findByText('Wie geht das?');
    expect(screen.queryByRole('button', { name: 'Fragensatz löschen' })).toBeNull();
  });
});

describe('RunView', () => {
  it('shows metrics, version changes and case errors', async () => {
    api.getRun.mockResolvedValue(detail());
    show(<RunView runId={RUN_ID} />);
    await screen.findByRole('table', { name: 'Rangkennzahlen' });
    expect(screen.getByText('0,75 (n = 2)')).toBeTruthy();
    expect(screen.getByText('Wechsel im Lauf')).toBeTruthy();
    expect(within(rowOf('q-2')).getByText('Chat-Kontext: von Weave abgelehnt (Status 422)')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Lauf stoppen' })).toBeNull();
    fireEvent.change(screen.getByLabelText('Anzeigen'), { target: { value: 'error' } });
    expect(screen.queryByText('q-1')).toBeNull();
    fireEvent.change(screen.getByLabelText('Anzeigen'), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'q-1' }));
    expect(within(screen.getByRole('dialog')).getByText('doc-a')).toBeTruthy();
    expect(within(screen.getByRole('dialog')).getByRole('link', { name: 'a-1' }).getAttribute('href')).toBe(
      '/antworten/a-1?installation=weave-demo-01',
    );
    cleanup();
    show(<RunView runId={RUN_ID} />, { scopes: ['eval:run'] });
    fireEvent.click(await screen.findByRole('button', { name: 'q-1' }));
    expect(within(screen.getByRole('dialog')).getByText('a-1').closest('a')).toBeNull();
  });

  it('polls an active run until it ends', async () => {
    vi.useFakeTimers();
    api.getRun.mockResolvedValueOnce(
      detail({ status: 'running', ...UNFINISHED, progress: { cases: 2, measured: 1 } }),
    );
    api.getRun.mockResolvedValue(detail());
    show(<RunView runId={RUN_ID} />);
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(screen.getByText('1 von 2 Fragen')).toBeTruthy();
    expect(screen.getByText(/sobald der Lauf abgeschlossen ist/)).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(3000));
    expect(screen.getByText('2 von 2 Fragen')).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    expect(api.getRun).toHaveBeenCalledTimes(2);
  });

  it('asks before cancelling and shows the pending cancellation', async () => {
    api.getRun.mockResolvedValueOnce(detail({ status: 'running', ...UNFINISHED }));
    api.getRun.mockResolvedValue(detail({ status: 'running', ...UNFINISHED, cancel_requested: true }));
    api.cancelRun.mockResolvedValue({ run_id: RUN_ID, status: 'running', cancel_requested: true });
    show(<RunView runId={RUN_ID} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Lauf stoppen' }));
    expect(api.cancelRun).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Lauf stoppen' }));
    expect(await screen.findByRole('button', { name: 'Stopp angefordert' })).toHaveProperty('disabled', true);
    expect(api.cancelRun).toHaveBeenCalledWith(RUN_ID);
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('explains failed runs, missing runs and a vanished baseline', async () => {
    api.getRun.mockResolvedValue(detail({ status: 'failed', error: 'weave_auth_failed', ...UNFINISHED, results: [] }));
    show(<RunView runId={RUN_ID} />);
    expect((await screen.findByRole('alert')).textContent).toContain('Weave hat das Zugangstoken abgelehnt.');
    cleanup();
    api.getRun.mockRejectedValue(new PulseApiError(404, 'run_not_found'));
    show(<RunView runId={RUN_ID} />);
    expect(await screen.findByText(/nicht freigegeben/)).toBeTruthy();
    cleanup();
    api.getRun.mockResolvedValue(detail({ result: 'inconclusive', baseline_id: BASELINE_ID }));
    show(<RunView runId={RUN_ID} />);
    expect(await screen.findByText(/Vergleichslauf ist nicht mehr verfügbar/)).toBeTruthy();
    cleanup();
    api.getRun.mockResolvedValue(detail({ status: 'failed', error: 'weave_unavailable', ...UNFINISHED }));
    show(<RunView runId={RUN_ID} />);
    expect((await screen.findByRole('alert')).textContent).toContain('Weave war nicht erreichbar');
  });

  it('keeps the stored comparison of a deleted baseline without linking to it', async () => {
    api.getRun.mockResolvedValue(detail({ result: 'pass', baseline_id: null, comparison: comparison({ result: 'pass' }) }));
    show(<RunView runId={RUN_ID} />);
    expect(await screen.findByText('Bestanden')).toBeTruthy();
    expect(screen.getByText('Gelöscht')).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Vergleich je Frage öffnen' })).toBeNull();
    cleanup();
    api.getRun.mockResolvedValue(
      detail({ result: 'pass', baseline_id: BASELINE_ID, comparison: comparison({ result: 'pass' }) }),
    );
    show(<RunView runId={RUN_ID} />);
    const link = await screen.findByRole('link', { name: 'Vergleich je Frage öffnen' });
    expect(link.getAttribute('href')).toContain(`baseline_id=${BASELINE_ID}`);
  });
});

describe('CompareView', () => {
  it('shows reasons, deltas, changed sources, versions and excluded cases', async () => {
    api.getRun.mockResolvedValue(detail({ baseline_id: BASELINE_ID }));
    api.listRuns.mockResolvedValue(page([summary(), summary({ run_id: BASELINE_ID, version: 1 })]));
    api.compareRun.mockResolvedValue(comparison());
    show(<CompareView runId={RUN_ID} />);
    await screen.findByText('Warum das Ergebnis nicht eindeutig ist:');
    expect(screen.getByText('Bei einer Frage fehlt eine nötige Messung.')).toBeTruthy();
    expect(screen.getByText(/Nur 60\s%/)).toBeTruthy();
    expect(screen.getByText('Eine Frage lief mit anderer Bot-Version.')).toBeTruthy();
    expect(screen.getByText('+25 pp')).toBeTruthy();
    expect(screen.getByText('Frage oder Erwartung wurde zwischen den Versionen geändert')).toBeTruthy();
    expect(screen.queryAllByRole('option').some((option) => (option as HTMLOptionElement).value === RUN_ID)).toBe(false);

    const table = screen.getByRole('table', { name: 'Vergleich je Frage' });
    expect(within(table).getAllByRole('row')[1].textContent).toContain('worse');
    const row = within(rowOf('worse'));
    expect(row.getByText('Kein Wissen gefunden')).toBeTruthy();
    expect(row.getByText('Erwartet: Beantwortet')).toBeTruthy();
    expect(row.getByText('-0,5')).toBeTruthy();
    expect(row.getByText('cfg-1 → cfg-2')).toBeTruthy();
    expect(within(rowOf('gap')).getByText('Fehlende Messung: Antwortergebnis')).toBeTruthy();

    fireEvent.click(row.getByRole('button', { name: 'Chat-Kontext: 1 neu, 1 entfallen' }));
    const dialog = within(screen.getByRole('dialog'));
    expect(within(dialog.getByRole('list', { name: 'Chat-Kontext: Dieser Lauf' })).getByText('vorher Rang 1')).toBeTruthy();
    expect(dialog.getByText('entfallen')).toBeTruthy();
  });

  it('explains cases without an expectation and unchecked required facts', async () => {
    api.getRun.mockResolvedValue(detail({ baseline_id: BASELINE_ID }));
    api.compareRun.mockResolvedValue(
      comparison({
        excluded_cases: [{ query_id: 'open', reason: 'no_expectation' }],
        cases: [comparedCase({ query_id: 'facts', status: 'incomplete', missing: ['required_facts'] })],
      }),
    );
    show(<CompareView runId={RUN_ID} />);
    expect(await screen.findByText('Fehlende Messung: Erforderliche Fakten')).toBeTruthy();
    expect(within(rowOf('open')).getByText(/^Ohne erwartetes Ergebnis/)).toBeTruthy();
  });

  it('asks for a baseline and prefers the one from the URL', async () => {
    api.getRun.mockResolvedValue(detail());
    api.listRuns.mockResolvedValue(page([summary({ run_id: BASELINE_ID })]));
    show(<CompareView runId={RUN_ID} />);
    await screen.findByText(/Einen abgeschlossenen Lauf wählen/);
    expect(api.compareRun).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText('Vergleichslauf'), { target: { value: BASELINE_ID } });
    expect(navigation.replace).toHaveBeenCalledWith(`/benchmarks?baseline_id=${BASELINE_ID}`, { scroll: false });
    cleanup();
    navigation.search = `baseline_id=${BASELINE_ID}`;
    api.compareRun.mockResolvedValue(comparison({ result: 'pass' }));
    show(<CompareView runId={RUN_ID} />);
    await screen.findByText('Bestanden');
    expect(api.compareRun.mock.calls[0].slice(0, 2)).toEqual([RUN_ID, BASELINE_ID]);
  });

  it('does not compare unfinished runs', async () => {
    api.getRun.mockResolvedValue(detail({ status: 'cancelled', baseline_id: BASELINE_ID }));
    show(<CompareView runId={RUN_ID} />);
    await screen.findByText('Nur abgeschlossene Läufe lassen sich vergleichen.');
    expect(api.compareRun).not.toHaveBeenCalled();
  });
});

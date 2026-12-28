// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Me, RunCaseResult, RunDetail, RunReport } from '@/lib/pulse-types';
import { PulseApiError } from '@/lib/pulse-error';
import { SessionProvider } from '@/lib/session-context';
import { jsonResponse, makeMe } from '@/test-stubs/fixtures';
import { goldenSetFile, runCsv, toCsv } from './export';
import { ExportRunDialog } from './export-run-dialog';
import { parseGoldenSet } from './model';
import { ReportView } from './report-view';

const api = vi.hoisted(() => ({ listReports: vi.fn(), createReport: vi.fn(), deleteReport: vi.fn() }));
const download = vi.hoisted(() => ({ downloadFile: vi.fn(), downloadJson: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/pulse-browser', () => ({ pulse: api }));
vi.mock('@/lib/download', () => download);

const RUN_ID = '11111111-1111-4111-8111-111111111111';
const NOTHING = { value: null, n: 0 };

const results: RunCaseResult[] = [
  {
    query_id: 'q-1',
    case_hash: 'hash',
    status: 'completed',
    answer_id: 'a-1',
    outcome: 'answered',
    outcome_matched: true,
    comparable: true,
    metrics: { chat: { comparable: true, ranked_ids: ['doc-a'], 'hit@1': 1, mrr: 0.5 } },
    versions: {},
    required_facts_status: 'not_applicable',
    search_hits: [],
    chat_sources: [],
    search_latency_ms: 40,
    chat_latency_ms: 1500,
    error: null,
  },
];

const run: RunDetail = {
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
  config: { golden_set: 'support', version: 2, golden_set_hash: 'h', k_values: [1], min_coverage: 0.8 },
  versions: {},
  metrics: {
    cases: 1,
    completed: 1,
    errors: 0,
    coverage: 1,
    outcome_accuracy: { value: 1, n: 1 },
    chat: { comparable_cases: 1, 'hit@1': { value: 1, n: 1 }, mrr: { value: 0.5, n: 1 } },
    search: { comparable_cases: 0, 'hit@1': NOTHING, mrr: NOTHING },
    latency_ms: { chat: { median: 1500, p95: 1500, n: 1 }, search: { median: 40, p95: 40, n: 1 } },
  },
  progress: { cases: 1, measured: 1 },
  comparison: null,
  results,
};

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.open = true;
  };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
    this.open = false;
  };
  api.listReports.mockResolvedValue({ items: [] });
});

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  vi.unstubAllGlobals();
  window.location.hash = '';
});

describe('files', () => {
  it('writes a golden set file the import accepts', () => {
    const entry = {
      query_id: 'q-1',
      question: 'Wie?',
      expected_outcome: null,
      expected_lineage_ids: ['doc-a'],
      required_facts: [],
      labels: { topic: 'a' },
    };
    const file = goldenSetFile({
      id: 'id',
      name: 'support',
      version: 2,
      k_values: [1, 3],
      content_hash: 'h',
      case_count: 1,
      created_at: '2026-12-20T10:00:00Z',
      cases: [{ ...entry, case_hash: 'h' }],
    });
    expect(file).toEqual({ name: 'support', version: 2, k_values: [1, 3], cases: [entry] });
    expect(parseGoldenSet(JSON.stringify(file))).toMatchObject({ ok: true, name: 'support', version: 2, cases: 1 });
  });

  it('writes one CSV row per question in the format of the language', () => {
    expect(runCsv(run, 'de').split('\r\n')).toEqual([
      '\uFEFFquery_id;status;outcome;outcome_matched;chat_hit@1;chat_mrr;chat_latency_ms;search_latency_ms;answer_id;error',
      'q-1;completed;answered;true;1;0,5;1500;40;a-1;',
      '',
    ]);
    expect(runCsv(run, 'en')).toContain('q-1,completed,answered,true,1,0.5,1500,40,a-1,');
  });

  it('leaves scores of questions without stable sources empty', () => {
    const chat = { comparable: false, ranked_ids: [], 'hit@1': 0, mrr: 0 };
    expect(runCsv({ results: [{ ...results[0], metrics: { chat } }] }, 'de')).toContain('\r\nq-1;completed;answered;true;;;1500;40;a-1;');
  });

  it('quotes special characters and never writes a formula', () => {
    expect(toCsv([['a;b', 'say "x"', 'two\nlines'], ['=1+1', '@x', -2]], 'de')).toBe(
      `\uFEFF"a;b";"say ""x""";"two\nlines"\r\n'=1+1;'@x;-2\r\n`,
    );
  });
});

describe('ExportRunDialog', () => {
  const show = (me: Partial<Me> = {}) =>
    render(
      <SessionProvider me={makeMe(me)}>
        <ExportRunDialog run={run} onClose={() => {}} />
      </SessionProvider>,
    );

  it('downloads the run as JSON and CSV', () => {
    show();
    fireEvent.click(screen.getByText('JSON herunterladen'));
    expect(download.downloadJson).toHaveBeenCalledWith('support-v2-2026-12-20-10-00.json', run);
    fireEvent.click(screen.getByText('CSV herunterladen'));
    expect(download.downloadFile.mock.calls[0][0]).toBe('support-v2-2026-12-20-10-00.csv');
  });

  it('creates, copies and revokes a report link', async () => {
    const link = { id: 'r-1', created_at: '2026-12-28T10:00:00Z', expires_at: '2027-01-04T10:00:00Z' };
    const url = `${window.location.origin}/report#report_secret`;
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal('navigator', { clipboard: { writeText } });
    api.listReports.mockResolvedValueOnce({ items: [] }).mockResolvedValueOnce({ items: [link] });
    api.createReport.mockResolvedValue({ ...link, token: 'report_secret' });
    api.deleteReport.mockResolvedValue(undefined);
    show();
    fireEvent.change(screen.getByLabelText('Gültig für'), { target: { value: '7' } });
    fireEvent.click(screen.getByText('Link erstellen'));
    expect(await screen.findByDisplayValue(url)).toBeTruthy();
    expect(api.createReport).toHaveBeenCalledWith(RUN_ID, 7);
    fireEvent.click(screen.getByText('Kopieren'));
    expect(await screen.findByText('Kopiert')).toBeTruthy();
    expect(writeText).toHaveBeenCalledWith(url);

    fireEvent.click(await screen.findByText('Sperren'));
    await waitFor(() => expect(screen.queryByDisplayValue(url)).toBeNull());
    expect(api.deleteReport).toHaveBeenCalledWith('r-1');
  });

  it('drops a link that is already gone and names the limit', async () => {
    const link = { id: 'r-1', created_at: '2026-12-28T10:00:00Z', expires_at: '2027-01-04T10:00:00Z' };
    api.listReports.mockResolvedValueOnce({ items: [link] });
    api.deleteReport.mockRejectedValue(new PulseApiError(404, 'report_not_found'));
    api.createReport.mockRejectedValue(new PulseApiError(409, 'too_many_reports'));
    show();
    fireEvent.click(await screen.findByText('Sperren'));
    await waitFor(() => expect(screen.queryByText('Sperren')).toBeNull());
    expect(screen.queryByRole('alert')).toBeNull();
    fireEvent.click(screen.getByText('Link erstellen'));
    expect((await screen.findByRole('alert')).textContent).toContain('schon 20 aktive Links');
  });

  it('offers no report link without quality:admin', () => {
    show({ scopes: ['eval:run'] });
    expect(screen.getByText('CSV herunterladen')).toBeTruthy();
    expect(screen.queryByText('Link erstellen')).toBeNull();
    expect(api.listReports).not.toHaveBeenCalled();
  });
});

describe('ReportView', () => {
  const report: RunReport = {
    golden_set: 'support',
    version: 2,
    bot_id: 'support-bot',
    created_at: '2026-12-20T10:00:00Z',
    finished_at: '2026-12-20T10:01:00Z',
    expires_at: '2027-01-27T10:00:00Z',
    result: null,
    metrics: run.metrics!,
    versions: { model: ['model-a'] },
    comparison: null,
    cases: [
      {
        query_id: 'q-1',
        question: 'Wie kündige ich?',
        expected_outcome: 'answered',
        status: 'completed',
        outcome: 'no_context',
        outcome_matched: false,
        metrics: { chat: { 'hit@1': 1, mrr: 1 } },
        chat_latency_ms: 1500,
        comparison: null,
      },
    ],
  };
  const respond = (body: unknown, status = 200) => {
    const request = vi.fn().mockImplementation(async () => jsonResponse(body, status));
    vi.stubGlobal('fetch', request);
    return request;
  };

  it('shows the report without a session and sends the token only in the body', async () => {
    window.location.hash = '#report_secret';
    const request = respond(report);
    render(<ReportView />);
    expect(await screen.findByText('Wie kündige ich?')).toBeTruthy();
    expect(screen.getByText('nicht wie erwartet')).toBeTruthy();
    expect(screen.getByText('model-a')).toBeTruthy();
    expect(request).toHaveBeenCalledTimes(1);
    expect(request.mock.calls[0][0]).toBe('/api/report');
    expect(request.mock.calls[0][1]).toMatchObject({
      method: 'POST',
      body: '{"token":"report_secret"}',
      credentials: 'omit',
    });
  });

  it('says when the baseline is gone and prints every question', async () => {
    window.location.hash = '#report_secret';
    const cases = Array.from({ length: 60 }, (_, index) => ({ ...report.cases[0], query_id: `q-${index}` }));
    respond({ ...report, result: 'inconclusive', cases });
    render(<ReportView />);
    expect(await screen.findByText(/Vergleichslauf ist nicht mehr verfügbar/)).toBeTruthy();
    expect(screen.getAllByText(/^q-/)).toHaveLength(50);
    act(() => void window.dispatchEvent(new Event('beforeprint')));
    expect(screen.getAllByText(/^q-/)).toHaveLength(60);
    act(() => void window.dispatchEvent(new Event('afterprint')));
    expect(screen.getAllByText(/^q-/)).toHaveLength(50);
  });

  it('explains expired and incomplete links', async () => {
    const request = respond({ code: 'report_not_found', detail: null }, 404);
    render(<ReportView />);
    expect(await screen.findByText('Report nicht verfügbar')).toBeTruthy();
    expect(request).not.toHaveBeenCalled();
    cleanup();
    window.location.hash = '#report_old';
    render(<ReportView />);
    expect(await screen.findByText('Report nicht verfügbar')).toBeTruthy();
    expect(request).toHaveBeenCalledTimes(1);
  });
});

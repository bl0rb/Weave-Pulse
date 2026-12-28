import type {
  AnalyticsQuery,
  AnalyticsSummary,
  AnswerDetail,
  AnswerListQuery,
  AnswerSummary,
  CancelAccepted,
  CursorPage,
  GoldenSet,
  GoldenSetInput,
  GoldenSetSummary,
  Me,
  PageQuery,
  ReportLink,
  RunAccepted,
  RunComparison,
  RunDetail,
  RunInput,
  RunQuery,
  RunSummary,
} from './pulse-types';

export interface PulseRequestInit {
  method?: 'GET' | 'POST' | 'DELETE';
  body?: unknown;
  signal?: AbortSignal;
}

export type PulseRequest = <T>(path: string, init?: PulseRequestInit) => Promise<T>;

type QueryValue = string | number | boolean | null | undefined;

export function withQuery(path: string, query: object = {}): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query) as [string, QueryValue][]) {
    if (value !== undefined && value !== null && value !== '') params.set(key, String(value));
  }
  const search = params.toString();
  return search ? `${path}?${search}` : path;
}

export function createPulseApi(request: PulseRequest) {
  const segment = encodeURIComponent;
  return {
    me: (signal?: AbortSignal) => request<Me>('/me', { signal }),
    analyticsSummary: (query: AnalyticsQuery, signal?: AbortSignal) =>
      request<AnalyticsSummary>(withQuery('/analytics/summary', query), { signal }),
    listAnswers: (query: AnswerListQuery, signal?: AbortSignal) =>
      request<CursorPage<AnswerSummary>>(withQuery('/answers', query), { signal }),
    getAnswer: (
      answerId: string,
      query: { installation_id?: string; include_content?: boolean } = {},
      signal?: AbortSignal,
    ) => request<AnswerDetail>(withQuery(`/answers/${segment(answerId)}`, query), { signal }),
    listGoldenSets: (query: PageQuery & { name?: string } = {}, signal?: AbortSignal) =>
      request<CursorPage<GoldenSetSummary>>(withQuery('/golden-sets', query), { signal }),
    getGoldenSet: (name: string, version: number, signal?: AbortSignal) =>
      request<GoldenSet>(`/golden-sets/${segment(name)}/${version}`, { signal }),
    createGoldenSet: (body: GoldenSetInput) => request<GoldenSet>('/golden-sets', { method: 'POST', body }),
    deleteGoldenSet: (name: string, version: number) =>
      request<void>(`/golden-sets/${segment(name)}/${version}`, { method: 'DELETE' }),
    listRuns: (query: RunQuery = {}, signal?: AbortSignal) =>
      request<CursorPage<RunSummary>>(withQuery('/eval/runs', query), { signal }),
    getRun: (runId: string, signal?: AbortSignal) => request<RunDetail>(`/eval/runs/${segment(runId)}`, { signal }),
    createRun: (body: RunInput) => request<RunAccepted>('/eval/runs', { method: 'POST', body }),
    cancelRun: (runId: string) => request<CancelAccepted>(`/eval/runs/${segment(runId)}/cancel`, { method: 'POST' }),
    listReports: (runId: string, signal?: AbortSignal) =>
      request<{ items: ReportLink[] }>(`/eval/runs/${segment(runId)}/reports`, { signal }),
    createReport: (runId: string, expiresDays: number) =>
      request<ReportLink & { token: string }>(`/eval/runs/${segment(runId)}/reports`, {
        method: 'POST',
        body: { expires_days: expiresDays },
      }),
    deleteReport: (reportId: string) => request<void>(`/eval/reports/${segment(reportId)}`, { method: 'DELETE' }),
    compareRun: (runId: string, baselineId?: string, signal?: AbortSignal) =>
      request<RunComparison>(withQuery(`/eval/runs/${segment(runId)}/compare`, { baseline_id: baselineId }), { signal }),
  };
}

export type PulseApi = ReturnType<typeof createPulseApi>;

export const SCOPES = ['events:write', 'analytics:read', 'answers:read', 'content:read', 'eval:run', 'quality:admin'] as const;
export type Scope = (typeof SCOPES)[number];

export interface Me {
  tenant_id: string;
  installation_id: string | null;
  scopes: string[];
  allowed_collections: string[];
  installations: string[];
  eval_targets: string[];
  label: string | null;
  expires_at: string | null;
  min_group_size: number;
}

export interface Health {
  status: string;
  version: string;
}

export interface RateCell {
  value: number | null;
  n: number | null;
  suppressed?: boolean;
}

export interface DistributionCell {
  median: number | null;
  p95: number | null;
  median_suppressed?: boolean;
  p95_suppressed?: boolean;
  n: number | null;
  suppressed?: boolean;
}

export interface TokenCell {
  input_tokens: number | null;
  output_tokens: number | null;
  n: number | null;
  suppressed?: boolean;
}

export interface MetricBlock {
  requests: number | null;
  completed: number | null;
  failed: number | null;
  cancelled: number | null;
  answered: number | null;
  clarify_rate: RateCell;
  no_context_rate: RateCell;
  citation_rate: RateCell;
  citation_unknown: number | null;
  positive_feedback_rate: RateCell;
  feedback_unknown_rating: number | null;
  feedback_coverage: RateCell;
  latency_ms: DistributionCell;
  ttft_ms: DistributionCell;
  tokens: TokenCell;
  token_usage_unknown: number | null;
  conflicts: number | null;
  suppressed: boolean;
}

export type Granularity = 'day' | 'week' | 'month';
export type GroupBy = 'bot' | 'collection' | 'metadata';

export interface MetricBucket extends MetricBlock {
  period_start: string;
  period_end: string;
}

export interface MetricGroup extends MetricBlock {
  value: string;
}

export interface AnswerFilterQuery {
  installation_id?: string;
  from?: string;
  to?: string;
  bot_id?: string;
  collection?: string;
  metadata_key?: string;
  metadata_value?: string;
}

export interface AnswerListQuery extends AnswerFilterQuery, PageQuery {
  outcome?: Outcome;
  rating?: Rating | 'negative';
  scope?: 'production' | 'benchmark' | 'all';
}

export interface AnalyticsQuery extends AnswerFilterQuery {
  granularity?: Granularity;
  group_by?: GroupBy;
}

export interface AnalyticsSummary extends MetricBlock {
  tenant_id: string;
  installation_id: string;
  from: string | null;
  to: string | null;
  filters: {
    bot_id: string | null;
    collection: string | null;
    metadata_key: string | null;
    metadata_value: string | null;
  };
  as_of: string;
  completeness: string;
  min_group_size: number;
  granularity: Granularity | null;
  buckets: MetricBucket[] | null;
  group_by: GroupBy | null;
  groups: MetricGroup[] | null;
  data_gaps: {
    events_failed: number | null;
    feedback_unassigned: { pending: number | null; orphaned: number | null };
  };
}

export interface PageQuery {
  cursor?: string;
  limit?: number;
}

export interface CursorPage<T> {
  items: T[];
  next_cursor: string | null;
}

export type AnswerStatus = 'completed' | 'failed' | 'cancelled';
export type Outcome = 'answered' | 'clarify' | 'no_context' | 'refused' | 'other';
export type Rating = 'helpful' | 'wrong' | 'outdated';

export interface FeedbackState {
  revision: number | null;
  rating: string | null;
  reason_code: string | null;
  occurred_at: string | null;
}

export interface AnswerSummary {
  answer_id: string;
  installation_id: string;
  status: string;
  occurred_at: string;
  purpose: string;
  is_benchmark: boolean;
  collection_scope: string[];
  channel: string;
  bot_id: string;
  model: string | null;
  index_version: string | null;
  outcome: string | null;
  error_code: string | null;
  stage: string | null;
  duration_ms: number | null;
  ttft_ms: number | null;
  source_count: number;
  cited_source_count: number;
  citation_known: boolean;
  feedback: FeedbackState;
  conflict: boolean;
}

export interface AnswerSource {
  position: number;
  lineage_id: string | null;
  source_job_id: string | null;
  document_version: string | null;
  citation_id: string | null;
  collection: string | null;
  rank: number | null;
  score_type: string | null;
  score: number | null;
  used: boolean | null;
  cited: boolean | null;
  metadata: Record<string, unknown>;
}

export interface FeedbackRevision {
  revision: number;
  action: string;
  rating: string | null;
  reason_code: string | null;
  occurred_at: string;
  received_at: string;
  state: string;
}

export interface AnswerCheck {
  id: string;
  method: string;
  method_version: string | null;
  sample_kind: string | null;
  status: string;
  model: string | null;
  cost: number | null;
  cost_currency: string | null;
  attempts: number;
  duration_ms: number | null;
  created_at: string;
  finished_at: string | null;
  result?: unknown;
  reason?: string | null;
}

export interface AnswerPassage {
  citation_id?: string | null;
  source_job_id?: string | null;
  text?: string;
}

export interface AnswerContent {
  question?: string;
  answer?: string;
  passages?: AnswerPassage[];
  feedback_text?: Record<string, string>;
}

export interface AnswerDetail extends Omit<AnswerSummary, 'feedback'> {
  feedback: FeedbackState & { history: FeedbackRevision[] };
  schema_version: string;
  profile: string;
  run_id: string | null;
  query_id: string | null;
  trace_id: string | null;
  bot_version: string | null;
  guard_reason: string | null;
  input_tokens: number | null;
  output_tokens: number | null;
  retrieval: { result_count: number | null; scorer: string | null };
  received_at: string;
  updated_at: string;
  conflict_event_ids: string[];
  content_erased_at: string | null;
  sources: AnswerSource[];
  checks: AnswerCheck[];
  check_status: string | null;
  content: AnswerContent | null;
}

export interface GoldenCaseInput {
  query_id: string;
  question: string;
  expected_outcome?: Outcome | null;
  expected_lineage_ids?: string[];
  required_facts?: string[];
  labels?: Record<string, string>;
}

export interface GoldenSetInput {
  name: string;
  version: number;
  k_values?: number[];
  cases: GoldenCaseInput[];
}

export interface GoldenCase {
  query_id: string;
  question: string;
  expected_outcome: string | null;
  expected_lineage_ids: string[];
  required_facts: string[];
  labels: Record<string, string>;
  case_hash: string;
}

export interface GoldenSetSummary {
  id: string;
  name: string;
  version: number;
  k_values: number[];
  content_hash: string;
  case_count: number;
  created_at: string | null;
}

export interface GoldenSet extends GoldenSetSummary {
  cases: GoldenCase[];
}

export type RunStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';
export type RunResult = 'pass' | 'regression' | 'inconclusive';
export type CaseStatus = 'regressed' | 'incomplete' | 'improved' | 'unchanged';

export interface RunQuery extends PageQuery {
  installation_id?: string;
  status?: RunStatus;
  golden_set?: string;
}

export interface RunInput {
  installation_id: string;
  bot_id: string;
  golden_set: string;
  version: number;
  baseline_id?: string | null;
  min_coverage?: number;
}

export interface RunSummary {
  run_id: string;
  installation_id: string;
  bot_id: string;
  golden_set: string;
  version: number;
  baseline_id: string | null;
  status: string;
  result: string | null;
  cancel_requested: boolean;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface MeanCell {
  value: number | null;
  n: number;
}

export type MeasurementMetrics = { comparable_cases: number } & Record<string, MeanCell | number>;

export interface RunMetrics {
  cases: number;
  completed: number;
  errors: number;
  coverage: number | null;
  outcome_accuracy: MeanCell;
  chat: MeasurementMetrics;
  search: MeasurementMetrics;
  latency_ms: Record<'search' | 'chat', DistributionCell>;
}

export type RankMetrics = { comparable: boolean; ranked_ids: string[] } & Record<string, number | boolean | string[]>;

export interface RunCaseResult {
  query_id: string;
  case_hash: string;
  status: string;
  answer_id: string | null;
  outcome: string | null;
  outcome_matched: boolean | null;
  comparable: boolean | null;
  metrics: { chat?: RankMetrics; search?: RankMetrics } | null;
  versions: Record<string, unknown> | null;
  required_facts_status: string;
  search_hits: Record<string, unknown>[];
  chat_sources: Record<string, unknown>[];
  search_latency_ms: number | null;
  chat_latency_ms: number | null;
  error: string | null;
}

export interface MetricDelta {
  baseline: number | null;
  candidate: number | null;
  delta: number | null;
  n: number;
}

export interface MetricDeltas {
  chat: Record<string, MetricDelta>;
  search: Record<string, MetricDelta>;
  outcome_accuracy: MetricDelta;
}

export interface SourceChange {
  added: string[];
  removed: string[];
  baseline: string[];
  candidate: string[];
}

export interface VersionChange {
  baseline: string | null;
  candidate: string | null;
  changed: boolean | null;
}

export interface ComparedCase {
  query_id: string;
  status: string;
  labels: Record<string, string>;
  outcome: { expected: string | null; baseline: string | null; candidate: string | null };
  changes: { measurement: string; metric: string; baseline: number | boolean; candidate: number | boolean }[];
  missing: string[];
  not_compared: string[];
  sources_changed: Partial<Record<'chat' | 'search', SourceChange>>;
  version_changes: Record<string, VersionChange>;
}

export interface RunComparison {
  run_id: string;
  baseline_id: string;
  result: string;
  coverage: { paired: number; cases: number; value: number; min_coverage: number };
  summary: Record<CaseStatus, number>;
  version_changes: Record<string, { changed: number; unchanged: number; unknown: number }>;
  excluded_cases: { query_id: string; reason: string }[];
  metrics: MetricDeltas;
  groups: { label: string; value: string; cases: number; regressed: number; incomplete: number; metrics: MetricDeltas }[];
  cases: ComparedCase[];
}

export interface RunDetail extends RunSummary {
  config: { golden_set: string; version: number; golden_set_hash: string; k_values: number[]; min_coverage: number };
  versions: Record<string, (string | number | boolean)[]> | null;
  metrics: RunMetrics | null;
  progress: { cases: number; measured: number };
  comparison: RunComparison | null;
  results: RunCaseResult[];
}

export interface ReportLink {
  id: string;
  created_at: string;
  expires_at: string;
}

export interface ReportCase {
  query_id: string;
  question: string;
  expected_outcome: string | null;
  status: string | null;
  outcome: string | null;
  outcome_matched: boolean | null;
  metrics: Partial<Record<'chat' | 'search', Record<string, number>>>;
  chat_latency_ms: number | null;
  comparison: string | null;
}

export type ComparisonOverview = Pick<RunComparison, 'result' | 'coverage' | 'summary' | 'version_changes'>;

export interface RunReport {
  golden_set: string;
  version: number;
  bot_id: string;
  created_at: string;
  finished_at: string | null;
  expires_at: string;
  result: string | null;
  metrics: RunMetrics;
  versions: Record<string, (string | number | boolean)[]>;
  comparison: ComparisonOverview | null;
  cases: ReportCase[];
}

export interface RunAccepted {
  run_id: string;
  status: string;
}

export interface CancelAccepted extends RunAccepted {
  cancel_requested: boolean;
}

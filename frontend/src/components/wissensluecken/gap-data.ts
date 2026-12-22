import { dayCount, previousDays, type Filters } from '@/lib/filters';
import type {
  AnalyticsSummary,
  AnswerFilterQuery,
  AnswerSummary,
  CursorPage,
  Granularity,
  MetricBlock,
  Outcome,
  PageQuery,
} from '@/lib/pulse-types';

export const GAP_KINDS = ['no_context', 'clarify', 'negative'] as const;
export type GapKind = (typeof GAP_KINDS)[number];

export const GAP_PARAM = 'gap';
export const GAP_PAGE_SIZE = 25;
const MAX_REQUESTS_PER_PAGE = 10;

const KIND_FILTERS: Record<GapKind, { outcome?: Outcome; rating?: 'negative' }> = {
  no_context: { outcome: 'no_context' },
  clarify: { outcome: 'clarify' },
  negative: { rating: 'negative' },
};

export interface GapCell {
  count: number | null;
  share: number | null;
  n: number | null;
  suppressed: boolean;
}

export type GapChange = { state: 'value'; value: number } | { state: 'none' } | { state: 'suppressed' };

export interface GapRow {
  collection: string;
  completed: number | null;
  gaps: Record<GapKind, GapCell & { change: GapChange }>;
}

export function parseGapKind(value: string | null): GapKind {
  return GAP_KINDS.find((kind) => kind === value) ?? 'no_context';
}

export function gapCell(
  block: Pick<MetricBlock, 'no_context_rate' | 'clarify_rate' | 'positive_feedback_rate'>,
  kind: GapKind,
): GapCell {
  const rate = { no_context: block.no_context_rate, clarify: block.clarify_rate, negative: block.positive_feedback_rate }[
    kind
  ];
  if (rate.suppressed || rate.n === null) return { count: null, share: null, n: null, suppressed: true };
  if (rate.value === null) return { count: 0, share: null, n: rate.n, suppressed: false };
  const share = kind === 'negative' ? 1 - rate.value : rate.value;
  return { count: Math.round(share * rate.n), share, n: rate.n, suppressed: false };
}

function gapChange(current: GapCell, previous: GapCell | undefined): GapChange {
  if (current.suppressed || previous?.suppressed) return { state: 'suppressed' };
  if (current.share === null || !previous || previous.share === null) return { state: 'none' };
  return { state: 'value', value: current.share - previous.share };
}

function openCases(row: GapRow): number {
  return GAP_KINDS.reduce((sum, kind) => sum + (row.gaps[kind].count ?? 0), 0);
}

export function gapRows(current: AnalyticsSummary, previous: AnalyticsSummary): GapRow[] {
  const earlier = new Map((previous.groups ?? []).map((group) => [group.value, group]));
  return (current.groups ?? [])
    .map((group): GapRow => {
      const before = earlier.get(group.value);
      const cell = (kind: GapKind) => {
        const now = gapCell(group, kind);
        return { ...now, change: gapChange(now, before && gapCell(before, kind)) };
      };
      return {
        collection: group.value,
        completed: group.completed,
        gaps: { no_context: cell('no_context'), clarify: cell('clarify'), negative: cell('negative') },
      };
    })
    .sort((a, b) => openCases(b) - openCases(a) || a.collection.localeCompare(b.collection));
}

export function previousRange(filters: Pick<Filters, 'range' | 'from' | 'to'>): { from: string; to: string } {
  return { from: `${previousDays(filters).from}T00:00:00Z`, to: `${filters.from}T00:00:00Z` };
}

export function gapGranularity(range: Pick<Filters, 'from' | 'to'>): Granularity {
  const days = dayCount(range);
  if (days <= 14) return 'day';
  return days <= 184 ? 'week' : 'month';
}

type ListAnswers = (query: AnswerFilterQuery & PageQuery, signal?: AbortSignal) => Promise<CursorPage<AnswerSummary>>;

export async function loadGapAnswers(
  listAnswers: ListAnswers,
  filters: AnswerFilterQuery,
  kind: GapKind,
  cursor: string | undefined,
  signal?: AbortSignal,
): Promise<CursorPage<AnswerSummary>> {
  const items: AnswerSummary[] = [];
  let next: string | null = cursor ?? null;
  for (let request = 0; request < MAX_REQUESTS_PER_PAGE; request += 1) {
    const query = {
      ...filters,
      ...KIND_FILTERS[kind],
      cursor: next ?? undefined,
      limit: GAP_PAGE_SIZE - items.length,
    };
    const page = await listAnswers(query, signal);
    items.push(...page.items.filter((answer) => answer.purpose === 'production' && !answer.is_benchmark));
    next = page.next_cursor;
    if (next === null || items.length >= GAP_PAGE_SIZE) break;
  }
  return { items, next_cursor: next };
}

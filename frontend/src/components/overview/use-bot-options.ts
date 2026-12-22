'use client';

import { pulse } from '@/lib/pulse-browser';
import type { AnalyticsQuery, AnswerFilterQuery } from '@/lib/pulse-types';
import { useSession } from '@/lib/session-context';
import { useResource } from '@/lib/use-resource';
import { sortGroups } from './metrics';

export function useBotOptions({ installation_id, from, to }: AnswerFilterQuery): string[] | undefined {
  const allowed = useSession().can('analytics:read') && installation_id !== undefined;
  const request: AnalyticsQuery = { installation_id, from, to, group_by: 'bot' };
  const { data, error } = useResource(allowed ? JSON.stringify(request) : null, (signal) =>
    pulse.analyticsSummary(request, signal),
  );
  return !allowed || error ? undefined : sortGroups(data?.groups ?? []).map((group) => group.value);
}

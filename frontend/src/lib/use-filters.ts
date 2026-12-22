'use client';

import { useCallback, useMemo, useState } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { filterQuery, parseFilters, writeFilters, type Filters } from './filters';
import { useSession } from './session-context';

export function useFilters() {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams().toString();
  const { installations } = useSession().me;
  const [now] = useState(() => new Date());

  const filters = useMemo(
    () => parseFilters(new URLSearchParams(search), { now, installations }),
    [search, now, installations],
  );

  const setParams = useCallback(
    (params: URLSearchParams) => {
      const next = params.toString();
      router.replace(next ? `${pathname}?${next}` : pathname, { scroll: false });
    },
    [router, pathname],
  );

  const setFilters = useCallback(
    (next: Filters) => setParams(writeFilters(new URLSearchParams(search), next, { installations })),
    [setParams, search, installations],
  );

  const setParam = useCallback(
    (name: string, value: string | null) => {
      const params = new URLSearchParams(search);
      if (value) params.set(name, value);
      else params.delete(name);
      setParams(params);
    },
    [setParams, search],
  );

  const resetFilters = useCallback(() => setParams(new URLSearchParams()), [setParams]);
  const query = useMemo(() => filterQuery(filters), [filters]);
  return { filters, query, setFilters, setParam, resetFilters };
}

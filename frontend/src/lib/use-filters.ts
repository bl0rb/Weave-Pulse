'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { changeFilters, filterQuery, parseFilters, utcDay, writeFilters, type Filters } from './filters';
import { useSession } from './session-context';
import { useUrlParams } from './use-url-params';

export function useFilters() {
  const { search, update, set: setParam } = useUrlParams();
  const { installations } = useSession().me;
  const [today, setToday] = useState(() => utcDay(new Date()));

  const filters = useMemo(
    () => parseFilters(new URLSearchParams(search), { now: new Date(today), installations }),
    [search, today, installations],
  );

  const refreshDay = useCallback(() => setToday(utcDay(new Date())), []);

  useEffect(() => {
    const onVisibilityChange = () => {
      if (document.visibilityState === 'visible') refreshDay();
    };
    document.addEventListener('visibilitychange', onVisibilityChange);
    return () => document.removeEventListener('visibilitychange', onVisibilityChange);
  }, [refreshDay]);

  const setFilters = useCallback(
    (change: Partial<Filters>) => {
      refreshDay();
      update((params) => {
        const current = parseFilters(params, { now: new Date(), installations });
        return writeFilters(params, changeFilters(current, change), { installations });
      });
    },
    [update, refreshDay, installations],
  );

  const resetFilters = useCallback(() => update(() => new URLSearchParams()), [update]);
  const query = useMemo(() => filterQuery(filters), [filters]);
  return { filters, query, setFilters, setParam, resetFilters, refreshDay };
}

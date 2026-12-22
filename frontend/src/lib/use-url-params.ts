'use client';

import { useCallback, useEffect, useRef } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';

export function useUrlParams() {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams().toString();
  const requested = useRef(search);

  useEffect(() => {
    requested.current = search;
  }, [search]);

  const update = useCallback(
    (change: (params: URLSearchParams) => URLSearchParams) => {
      const next = change(new URLSearchParams(requested.current)).toString();
      requested.current = next;
      router.replace(next ? `${pathname}?${next}` : pathname, { scroll: false });
    },
    [router, pathname],
  );

  const set = useCallback(
    (name: string, value: string | null) =>
      update((params) => {
        if (value) params.set(name, value);
        else params.delete(name);
        return params;
      }),
    [update],
  );

  const get = (name: string) => new URLSearchParams(search).get(name)?.trim() || null;
  return { search, get, update, set };
}

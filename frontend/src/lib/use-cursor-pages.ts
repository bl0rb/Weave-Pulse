'use client';

import { useState } from 'react';
import type { CursorPage } from './pulse-types';
import { useResource } from './use-resource';

interface Position {
  key: string | null;
  cursors: (string | undefined)[];
}

export interface CursorPages<T> {
  items: T[] | undefined;
  error: unknown;
  loading: boolean;
  reload: () => void;
  page: number;
  hasPrevious: boolean;
  hasNext: boolean;
  previous: () => void;
  next: () => void;
}

export function useCursorPages<T>(
  key: string | null,
  load: (cursor: string | undefined, signal: AbortSignal) => Promise<CursorPage<T>>,
): CursorPages<T> {
  const [position, setPosition] = useState<Position>({ key, cursors: [undefined] });
  if (position.key !== key) setPosition({ key, cursors: [undefined] });
  const { cursors } = position;
  const cursor = cursors[cursors.length - 1];
  const { data, error, loading, reload } = useResource(key === null ? null : `${key}#${cursor ?? ''}`, (signal) =>
    load(cursor, signal),
  );
  const nextCursor = loading || error ? null : (data?.next_cursor ?? null);
  return {
    items: data?.items,
    error,
    loading,
    reload,
    page: cursors.length,
    hasPrevious: cursors.length > 1,
    hasNext: nextCursor !== null,
    previous: () => setPosition({ key, cursors: cursors.length > 1 ? cursors.slice(0, -1) : cursors }),
    next: () => {
      if (nextCursor !== null) setPosition({ key, cursors: [...cursors, nextCursor] });
    },
  };
}

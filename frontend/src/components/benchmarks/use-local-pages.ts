'use client';

import { useState } from 'react';

const PAGE_SIZE = 50;

export function useLocalPages<T>(rows: T[], key: string | null) {
  const [position, setPosition] = useState({ key, page: 1 });
  if (position.key !== key) setPosition({ key, page: 1 });
  const last = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const page = Math.min(position.page, last);
  return {
    rows: rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE),
    page,
    loading: false,
    hasPrevious: page > 1,
    hasNext: page < last,
    previous: () => setPosition({ key, page: page - 1 }),
    next: () => setPosition({ key, page: page + 1 }),
  };
}

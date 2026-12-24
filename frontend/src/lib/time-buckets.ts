import type { Granularity } from './pulse-types';

const MAX_SLOTS = 1000;

export interface BucketSlot<T> {
  start: string;
  bucket: T | null;
  future: boolean;
  partial: boolean;
}

function floorTo(moment: Date, granularity: Granularity): Date {
  const start = new Date(Date.UTC(moment.getUTCFullYear(), moment.getUTCMonth(), moment.getUTCDate()));
  if (granularity === 'week') start.setUTCDate(start.getUTCDate() - ((start.getUTCDay() + 6) % 7));
  if (granularity === 'month') start.setUTCDate(1);
  return start;
}

function advance(start: Date, granularity: Granularity): Date {
  const next = new Date(start);
  if (granularity === 'month') next.setUTCMonth(next.getUTCMonth() + 1);
  else next.setUTCDate(next.getUTCDate() + (granularity === 'week' ? 7 : 1));
  return next;
}

export function fillBuckets<T extends { period_start: string }>(
  buckets: readonly T[],
  granularity: Granularity,
  range: { from: string; to: string; asOf?: string },
): BucketSlot<T>[] {
  const known = new Map(buckets.map((bucket) => [Date.parse(bucket.period_start), bucket]));
  const from = Date.parse(range.from);
  const end = Date.parse(range.to);
  const asOf = range.asOf ? Date.parse(range.asOf) : Infinity;
  const slots: BucketSlot<T>[] = [];
  for (
    let start = floorTo(new Date(range.from), granularity), next = advance(start, granularity);
    start.getTime() < end && slots.length < MAX_SLOTS;
    start = next, next = advance(start, granularity)
  ) {
    const future = start.getTime() > asOf;
    slots.push({
      start: start.toISOString(),
      bucket: known.get(start.getTime()) ?? null,
      future,
      partial: !future && (start.getTime() < from || next.getTime() > Math.min(end, asOf)),
    });
  }
  return slots;
}

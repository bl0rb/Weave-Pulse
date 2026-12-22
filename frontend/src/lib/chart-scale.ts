const STEPS = [1, 2, 2.5, 5, 10];

export function axisTicks(maximum: number, { integer = false, count = 4 }: { integer?: boolean; count?: number } = {}): number[] {
  if (!(maximum > 0)) return [0, 1];
  const rough = maximum / count;
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const candidate = (STEPS.find((step) => step * magnitude >= rough * (1 - 1e-9)) ?? 10) * magnitude;
  const step = integer ? Math.max(1, Math.ceil(candidate)) : candidate;
  const steps = Math.max(1, Math.ceil(maximum / step - 1e-9));
  return Array.from({ length: steps + 1 }, (_, index) => Number((index * step).toPrecision(12)));
}

export function lineSegments(values: readonly (number | null)[]): number[][] {
  const segments: number[][] = [];
  let current: number[] = [];
  values.forEach((value, index) => {
    if (value !== null) {
      current.push(index);
    } else if (current.length > 0) {
      segments.push(current);
      current = [];
    }
  });
  if (current.length > 0) segments.push(current);
  return segments;
}

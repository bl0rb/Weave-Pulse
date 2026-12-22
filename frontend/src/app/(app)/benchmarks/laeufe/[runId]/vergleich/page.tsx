import type { Metadata } from 'next';
import { CompareView } from '@/components/benchmarks/compare-view';
import { BenchmarkScope } from '@/components/benchmarks/shared';
import { getTranslator } from '@/i18n/server';

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getTranslator();
  return { title: t('benchmarks.run.compare') };
}

export default async function ComparePage({ params }: { params: Promise<{ runId: string }> }) {
  const { runId } = await params;
  return (
    <BenchmarkScope scope="eval:run">
      <CompareView key={runId} runId={runId} />
    </BenchmarkScope>
  );
}

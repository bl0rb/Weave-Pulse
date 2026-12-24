import type { Metadata } from 'next';
import { RunView } from '@/components/benchmarks/run-view';
import { BenchmarkScope } from '@/components/benchmarks/shared';
import { getTranslator } from '@/i18n/server';

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getTranslator();
  return { title: t('benchmarks.runs.title') };
}

export default async function RunPage({ params }: { params: Promise<{ runId: string }> }) {
  const { runId } = await params;
  return (
    <BenchmarkScope scope="eval:run">
      <RunView key={runId} runId={runId} />
    </BenchmarkScope>
  );
}

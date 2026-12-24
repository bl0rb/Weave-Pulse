import type { Metadata } from 'next';
import { BenchmarksView } from '@/components/benchmarks/benchmarks-view';
import { ViewGate } from '@/components/shell/view-gate';
import { getTranslator } from '@/i18n/server';

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getTranslator();
  return { title: t('benchmarks.title') };
}

export default function BenchmarksPage() {
  return (
    <ViewGate view="benchmarks">
      <BenchmarksView />
    </ViewGate>
  );
}

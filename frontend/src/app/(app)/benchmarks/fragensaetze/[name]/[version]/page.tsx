import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { GoldenSetView } from '@/components/benchmarks/golden-set-view';
import { BenchmarkScope } from '@/components/benchmarks/shared';
import { getTranslator } from '@/i18n/server';

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getTranslator();
  return { title: t('benchmarks.sets.title') };
}

export default async function GoldenSetPage({ params }: { params: Promise<{ name: string; version: string }> }) {
  const { name, version } = await params;
  if (!/^[1-9][0-9]{0,8}$/.test(version)) notFound();
  return (
    <BenchmarkScope scope="quality:admin">
      <GoldenSetView key={`${name}/${version}`} name={name} version={Number(version)} />
    </BenchmarkScope>
  );
}

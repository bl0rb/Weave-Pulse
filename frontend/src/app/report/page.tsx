import type { Metadata } from 'next';
import { ReportView } from '@/components/benchmarks/report-view';
import { getTranslator } from '@/i18n/server';

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getTranslator();
  return { title: t('benchmarks.report.eyebrow'), robots: { index: false, follow: false }, referrer: 'no-referrer' };
}

export default function ReportPage() {
  return <ReportView />;
}

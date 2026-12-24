import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { AnswerDetailView } from '@/components/antworten/answer-detail-view';
import { ViewGate } from '@/components/shell/view-gate';
import { getTranslator } from '@/i18n/server';
import { isUuid } from '@/lib/uuid';

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getTranslator();
  return { title: t('answers.detail.title') };
}

export default async function AnswerPage({ params }: { params: Promise<{ answerId: string }> }) {
  const { answerId } = await params;
  if (!isUuid(answerId)) notFound();
  return (
    <ViewGate view="answers">
      <AnswerDetailView answerId={answerId} />
    </ViewGate>
  );
}

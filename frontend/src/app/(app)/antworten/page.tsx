import type { Metadata } from 'next';
import { AnswersView } from '@/components/antworten/answers-view';
import { ViewGate } from '@/components/shell/view-gate';
import { getTranslator } from '@/i18n/server';

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getTranslator();
  return { title: t('answers.title') };
}

export default function AnswersPage() {
  return (
    <ViewGate view="answers">
      <AnswersView />
    </ViewGate>
  );
}

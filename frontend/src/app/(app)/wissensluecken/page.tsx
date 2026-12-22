import type { Metadata } from 'next';
import { ViewGate } from '@/components/shell/view-gate';
import { GapsView } from '@/components/wissensluecken/gaps-view';
import { getTranslator } from '@/i18n/server';

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getTranslator();
  return { title: t('gaps.title') };
}

export default function GapsPage() {
  return (
    <ViewGate view="gaps">
      <GapsView />
    </ViewGate>
  );
}

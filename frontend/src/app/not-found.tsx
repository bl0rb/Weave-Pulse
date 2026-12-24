import Link from 'next/link';
import { SearchX } from 'lucide-react';
import { buttonVariants } from '@/components/ui/button';
import { getTranslator } from '@/i18n/server';

export default async function NotFound() {
  const { t } = await getTranslator();
  return (
    <main className="flex min-h-screen items-center justify-center bg-[var(--bg)] px-4">
      <div className="portal-panel portal-empty w-full max-w-md">
        <SearchX size={28} aria-hidden="true" />
        <h1 className="text-[15px] font-semibold text-[var(--ink)]">{t('chrome.notFound.title')}</h1>
        <p>{t('chrome.notFound.text')}</p>
        <Link href="/" className={buttonVariants({ variant: 'outline' })}>
          {t('chrome.notFound.action')}
        </Link>
      </div>
    </main>
  );
}

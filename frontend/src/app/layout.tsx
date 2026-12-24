import type { Metadata } from 'next';
import type { ReactNode } from 'react';
import { headers } from 'next/headers';
import { Source_Sans_3 } from 'next/font/google';
import { I18nProvider } from '@/i18n/provider';
import { getLocale, getLocalePreference, getTranslator } from '@/i18n/server';
import { NONCE_HEADER } from '@/lib/request-origin';
import { THEME_INIT_SCRIPT } from '@/lib/theme';
import './globals.css';

const sourceSans = Source_Sans_3({ subsets: ['latin'], variable: '--font-sans' });

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getTranslator();
  return {
    title: { default: t('common.appTitle'), template: `%s · ${t('common.appTitle')}` },
    description: t('common.appDescription'),
  };
}

export default async function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  const [locale, preference, requestHeaders] = await Promise.all([getLocale(), getLocalePreference(), headers()]);
  return (
    <html lang={locale} className={`h-full antialiased ${sourceSans.variable}`} suppressHydrationWarning>
      <head>
        <script
          nonce={requestHeaders.get(NONCE_HEADER) ?? undefined}
          suppressHydrationWarning
          dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }}
        />
      </head>
      <body className="flex min-h-full flex-col">
        <I18nProvider initialLocale={locale} initialPreference={preference}>
          {children}
        </I18nProvider>
      </body>
    </html>
  );
}

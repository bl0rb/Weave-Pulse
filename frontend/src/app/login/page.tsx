import type { Metadata } from 'next';
import { redirect } from 'next/navigation';
import { LoginForm } from '@/components/login-form';
import { getTranslator } from '@/i18n/server';
import { safeReturnTo } from '@/lib/return-to';
import { landingPath } from '@/lib/scopes';
import { loadSession } from '@/server/session';

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getTranslator();
  return { title: t('chrome.login.title') };
}

const first = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value);

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const [params, session] = await Promise.all([searchParams, loadSession()]);
  const returnTo = safeReturnTo(first(params.returnTo));
  if (session.status === 'active') redirect(returnTo ?? landingPath(session.me) ?? '/');
  return <LoginForm returnTo={returnTo} expired={first(params.reason) === 'expired'} />;
}

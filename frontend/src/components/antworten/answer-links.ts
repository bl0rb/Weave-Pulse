const INSTALLATION_PARAM = 'installation';

export function answerHref(answer: { answer_id: string; installation_id: string }, search = ''): string {
  const params = new URLSearchParams(search);
  params.set(INSTALLATION_PARAM, answer.installation_id);
  return `/antworten/${encodeURIComponent(answer.answer_id)}?${params.toString()}`;
}

export function answersHref(search: string): string {
  const params = new URLSearchParams(search).toString();
  return params ? `/antworten?${params}` : '/antworten';
}

export function requestedInstallation(params: Pick<URLSearchParams, 'get'>): string | undefined {
  return params.get(INSTALLATION_PARAM)?.trim() || undefined;
}

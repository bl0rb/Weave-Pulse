import { expect, it } from 'vitest';
import GoldenSetPage from './page';

const open = (version: string) => GoldenSetPage({ params: Promise.resolve({ name: 'support', version }) });

it('opens every version up to the largest integer and nothing else', async () => {
  for (const version of ['1', '2026122201', '2147483647']) {
    expect((await open(version)).props.children.props).toEqual({ name: 'support', version: Number(version) });
  }
  for (const version of ['0', '01', '1a', '21474836470']) {
    await expect(open(version)).rejects.toThrow('NEXT_HTTP_ERROR_FALLBACK;404');
  }
});

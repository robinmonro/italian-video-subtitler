// Editor e2e helpers (F6).
import { expect, type Page } from '@playwright/test';

/** Sign in and set a display name through the API (shares the page's cookie jar). */
export async function signInApi(page: Page, name = 'Tester') {
  const headers = { 'X-Req': '1' };
  expect((await page.request.post('/api/login', { data: { password: 'test' }, headers })).status()).toBe(204);
  expect((await page.request.put('/api/me', { data: { name }, headers })).ok()).toBe(true);
}

/** Open the editor for `id` and wait for the captions and video metadata. */
export async function openEditor(page: Page, id = 'demo') {
  await signInApi(page);
  await page.goto(`/#/v/${id}`);
  await expect(page.getByTestId('caption-list').locator('li')).toHaveCount(4);
  await page.waitForFunction(() => (document.querySelector('video')?.readyState ?? 0) >= 1);
  await expect(page.getByTestId('caption-overlay')).toHaveAttribute('data-ready', 'true');
}

// Export sheet + Export view (F13).
import { expect, test, type Page } from '@playwright/test';
import { openEditor } from './editor-helpers.ts';
import { smallTargets, watchErrors } from './helpers.ts';

async function openSheet(page: Page) {
  await page.getByRole('button', { name: 'Export', exact: true }).click();
  const sheet = page.getByTestId('export-sheet');
  await expect(sheet).toBeVisible();
  return sheet;
}

/** Hide (or fake) Web Share before the page loads. */
async function stubShare(page: Page, supported: boolean) {
  await page.addInitScript((ok) => {
    const w = window as unknown as { __shared: number };
    w.__shared = 0;
    const nav = Navigator.prototype as unknown as Record<string, unknown>;
    if (!ok) {
      Object.defineProperty(Navigator.prototype, 'canShare', { value: undefined, configurable: true });
      return;
    }
    nav.canShare = (d: { files?: File[] }) => !!d.files?.length;
    nav.share = async (d: { files?: File[] }) => {
      if (d.files?.[0]?.type === 'video/mp4') w.__shared++;
    };
  }, supported);
}

test('defaults are visible; More options is closed until opened', async ({ page }) => {
  const watch = await watchErrors(page);
  await openEditor(page);
  const sheet = await openSheet(page);

  const captions = sheet.getByRole('group', { name: 'Captions' });
  await expect(captions.getByRole('radio', { name: 'Both' })).toBeChecked();
  await expect(captions.getByRole('radio', { name: 'Italian' })).not.toBeChecked();
  await expect(sheet.getByRole('button', { name: 'Render' })).toBeEnabled();
  await expect(sheet.getByLabel('Framing')).toBeHidden();
  await expect(sheet.getByRole('button', { name: 'Preview frame' })).toBeHidden();

  await sheet.getByText('More options').click();
  await expect(sheet.getByLabel('Framing')).toHaveValue('source');
  await expect(sheet.getByRole('group', { name: /Fill/ })).toHaveCount(0); // only when not Source
  await expect(sheet.getByRole('switch', { name: /WhatsApp/ })).not.toBeChecked();
  expect(await smallTargets(page)).toEqual([]);

  await sheet.getByLabel('Framing').selectOption('9:16');
  await expect(sheet.getByRole('group', { name: /Fill/ })).toBeVisible();
  await sheet.getByRole('group', { name: /Fill/ }).getByText('Colour').click();
  await expect(sheet.locator('input[type=color]')).toBeVisible();
  await sheet.getByRole('group', { name: 'Caption position' }).getByText('Custom').click();
  await expect(sheet.getByLabel('Height on screen')).toBeVisible();
  await sheet.getByRole('switch', { name: /corrections/ }).check({ force: true });
  await expect(sheet).toContainText('re-runs corrections');
  expect(await smallTargets(page)).toEqual([]);

  // Preview frame at the playhead → an image (blob: URL, allowed by the CSP).
  const [req] = await Promise.all([
    page.waitForRequest('**/api/projects/demo/preview'),
    sheet.getByRole('button', { name: 'Preview frame' }).click(),
  ]);
  expect(req.postDataJSON()).toMatchObject({ t: 0, export: { aspect: '9:16', fill: 'color' }, style: { y: 0.8 } });
  await expect(sheet.getByTestId('export-preview')).toHaveAttribute('src', /^blob:/);
  await expect
    .poll(() => sheet.getByTestId('export-preview').evaluate((i: HTMLImageElement) => i.naturalWidth))
    .toBeGreaterThan(0);

  // Corrections: starts the job and says so.
  const [corr] = await Promise.all([
    page.waitForResponse('**/api/projects/demo/corrections'),
    sheet.getByRole('button', { name: 'Run corrections' }).click(),
  ]);
  expect(corr.status()).toBe(202);
  await expect(sheet.getByTestId('export-notice')).toContainText('Corrections are running');

  // Settings live in the doc: close and reopen keeps them.
  await sheet.getByRole('button', { name: 'Close' }).click();
  await expect(sheet).toBeHidden();
  await expect(page.getByRole('button', { name: 'Export', exact: true })).toBeFocused();
  const again = await openSheet(page);
  await again.getByText('More options').click();
  await expect(again.getByLabel('Framing')).toHaveValue('9:16');

  expect(await watch.csp()).toEqual([]);
  expect(watch.errors).toEqual([]);
});

test('Italian + 9:16 sends the right body; render completes and downloads', async ({ page }) => {
  const watch = await watchErrors(page);
  await stubShare(page, false);
  await openEditor(page);
  const sheet = await openSheet(page);
  await sheet.getByRole('group', { name: 'Captions' }).getByText('Italian').click();
  await sheet.getByText('More options').click();
  await sheet.getByLabel('Framing').selectOption('9:16');

  const [req] = await Promise.all([
    page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/api/projects/demo/renders')),
    sheet.getByRole('button', { name: 'Render' }).click(),
  ]);
  expect(req.postDataJSON()).toEqual({
    export: { captions: 'it', aspect: '9:16', fill: 'blur', fill_color: '#000000', fps: 'source', whatsapp: false },
  });
  await expect(page).toHaveURL(/#\/v\/demo\/export\/[\w-]+$/);
  await expect(page.getByRole('progressbar', { name: 'Render progress' })).toBeVisible();

  const download = page.getByTestId('download');
  await expect(download).toBeVisible({ timeout: 10_000 });
  await expect(page.getByRole('heading', { name: 'Your video is ready' })).toBeVisible();
  const href = await download.getAttribute('href');
  expect(href).toMatch(/^\/api\/renders\/[\w-]+\/download$/);
  const res = await page.request.get(href!);
  expect(res.status()).toBe(200);
  expect(res.headers()['content-type']).toBe('video/mp4');
  expect(res.headers()['content-disposition']).toMatch(/^attachment; filename="[\w-]+\.mp4"$/);
  expect((await res.body()).length).toBeGreaterThan(1000);

  const [dl] = await Promise.all([page.waitForEvent('download'), download.click()]);
  expect(dl.suggestedFilename()).toMatch(/\.mp4$/);

  await expect(page.getByRole('button', { name: 'Share' })).toHaveCount(0);
  expect(await smallTargets(page)).toEqual([]);

  await page.getByRole('link', { name: 'Back to editor' }).first().click();
  await expect(page.getByTestId('caption-list').locator('li')).toHaveCount(4);
  expect(await watch.csp()).toEqual([]);
  expect(watch.errors).toEqual([]);
});

test('Share appears when the browser can share files', async ({ page }) => {
  await stubShare(page, true);
  await openEditor(page);
  const sheet = await openSheet(page);
  await sheet.getByRole('button', { name: 'Render' }).click();
  const shareBtn = page.getByRole('button', { name: 'Share' });
  await expect(shareBtn).toBeVisible({ timeout: 10_000 });
  await shareBtn.click();
  await expect.poll(() => page.evaluate(() => (window as unknown as { __shared: number }).__shared)).toBe(1);
});

test('a failed render offers Try again', async ({ page }) => {
  await page.route('**/api/projects/*/renders', (route) =>
    route.continue({ headers: { ...route.request().headers(), 'x-mock-fail': 'render' } }),
  );
  await openEditor(page);
  const sheet = await openSheet(page);
  await sheet.getByRole('button', { name: 'Render' }).click();
  await expect(page.getByRole('alert')).toContainText('render didn’t work', { timeout: 10_000 });
  await page.unroute('**/api/projects/*/renders');
  await page.getByRole('button', { name: 'Try again' }).click();
  await expect(page.getByTestId('download')).toBeVisible({ timeout: 10_000 });
});

test('a render refused at the monthly cap (402) says why', async ({ page }) => {
  await page.route('**/api/projects/*/renders', (route) =>
    route.request().method() === 'POST'
      ? route.fulfill({
          status: 402,
          contentType: 'application/json',
          body: JSON.stringify({ error: 'Budget reached.', code: 'budget_reached' }),
        })
      : route.continue(),
  );
  await openEditor(page);
  const sheet = await openSheet(page);
  await sheet.getByRole('button', { name: 'Render' }).click();
  await expect(sheet.getByRole('alert')).toContainText('monthly budget is used up');
  await expect(sheet.getByRole('button', { name: 'Render' })).toBeEnabled();
});

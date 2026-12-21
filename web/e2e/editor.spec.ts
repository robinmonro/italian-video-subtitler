import { expect, test } from '@playwright/test';
import { openEditor, signInApi } from './editor-helpers.ts';
import { smallTargets, watchErrors } from './helpers.ts';

test('editor loads captions, video, poster and duration', async ({ page }) => {
  await openEditor(page);
  const video = page.locator('video');
  await expect(video).toHaveAttribute('src', '/api/projects/demo/proxy.mp4');
  await expect(video).toHaveAttribute('poster', '/api/projects/demo/poster.jpg');
  await expect(video).toHaveAttribute('playsinline', '');
  await expect(page.getByTestId('duration')).toHaveText('0:10.0');
  await expect(page.getByTestId('playhead')).toHaveText('0:00.0');
  await expect(page.getByTestId('caption-list')).toContainText('Ciao a tutti, sono Marco');
});

test('scrubbing updates the time, the active block and the overlay', async ({ page }) => {
  await openEditor(page);
  const scrub = page.getByRole('slider', { name: 'Seek' });
  const overlay = page.getByTestId('caption-overlay');
  const items = page.getByTestId('caption-list').locator('li');

  await scrub.fill('4');
  await expect(page.getByTestId('playhead')).toHaveText('0:04.0');
  await expect(items.nth(1)).toHaveAttribute('aria-current', 'true');
  await expect(overlay).toHaveAttribute('data-block', 'b0002');
  await expect(overlay).toContainText(/Oggi\s*andiamo/);
  await expect(overlay).toContainText(/market\s*together/);

  await scrub.fill('7');
  await expect(page.getByTestId('playhead')).toHaveText('0:07.0');
  await expect(overlay).toHaveAttribute('data-block', 'b0003');
  await expect(overlay).toContainText('Milano'); // correction drawn above "Roma"

  await scrub.fill('5.8'); // gap between blocks: nothing shown
  await expect(overlay).not.toHaveAttribute('data-block', /./);
  await expect(page.locator('li[aria-current]')).toHaveCount(0);
});

test('play advances the playhead; pause stops it', async ({ page }) => {
  await openEditor(page);
  await page.getByRole('button', { name: 'Play' }).click();
  await expect(page.getByRole('button', { name: 'Pause' })).toBeVisible();
  await expect(page.getByTestId('playhead')).not.toHaveText('0:00.0');
  await expect(page.getByTestId('caption-overlay')).toHaveAttribute('data-block', 'b0001');
  await page.getByRole('button', { name: 'Pause' }).click();
  await expect(page.getByRole('button', { name: 'Play' })).toBeVisible();
  const t = await page.getByTestId('playhead').textContent();
  await page.waitForTimeout(300);
  await expect(page.getByTestId('playhead')).toHaveText(t ?? '');
});

test('tapping a block seeks there; editing the text updates the overlay', async ({ page }) => {
  await openEditor(page);
  await page.getByRole('button', { name: /Perfetto!/ }).click();
  await expect(page.getByTestId('playhead')).toHaveText('0:08.6');
  const it = page.getByLabel('Italian');
  await it.fill('Benissimo!');
  await expect(page.getByTestId('caption-overlay')).toContainText('Benissimo!');
});

test('chevron hides and shows the video', async ({ page }) => {
  await openEditor(page);
  const pane = page.getByTestId('video-pane');
  await page.getByRole('button', { name: 'Hide video' }).click();
  await expect(pane).toBeHidden();
  await page.getByRole('button', { name: 'Show video' }).click();
  await expect(pane).toBeVisible();
});

test('video collapses while a textarea is focused and the keyboard is open', async ({ page }, info) => {
  test.skip(info.project.name !== 'iphone', 'on-screen keyboard behaviour is an iPhone concern');
  await openEditor(page);
  const pane = page.getByTestId('video-pane');
  const size = page.viewportSize() ?? { width: 390, height: 664 };
  await page.getByRole('button', { name: /Oggi andiamo/ }).click();
  await page.getByLabel('Italian').focus();
  await expect(pane).toBeVisible(); // focus alone: no keyboard yet
  // The keyboard shrinks the visual viewport.
  await page.setViewportSize({ width: size.width, height: Math.round(size.height * 0.55) });
  await expect(pane).toBeHidden();
  await expect(page.getByRole('button', { name: 'Show video' })).toBeVisible();
  // Keyboard closes: blur + viewport back.
  await page.getByLabel('Italian').blur();
  await page.setViewportSize(size);
  await expect(pane).toBeVisible();
});

test('two columns at ≥ 768 px', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 800 });
  await openEditor(page);
  const v = await page.getByTestId('video-pane').boundingBox();
  const l = await page.getByTestId('caption-list').boundingBox();
  expect(v && l && l.x >= v.x + v.width).toBe(true);
});

test('zero CSP violations, all targets ≥ 44 px', async ({ page }) => {
  const watch = await watchErrors(page);
  await openEditor(page);
  expect(await smallTargets(page)).toEqual([]);
  await page.getByRole('slider', { name: 'Seek' }).fill('7');
  await expect(page.getByTestId('caption-overlay')).toHaveAttribute('data-block', 'b0003');
  await page.getByRole('button', { name: /Oggi andiamo/ }).click();
  await expect(page.getByLabel('English')).toBeVisible();
  expect(await smallTargets(page)).toEqual([]);
  expect(await watch.csp()).toEqual([]);
  expect(watch.errors).toEqual([]);
});

test('mock captions API: ETag, If-Match, 428 and 409', async ({ page }) => {
  await signInApi(page);
  const r = page.request;
  const get = await r.get('/api/projects/x1/captions');
  expect(get.headers()['etag']).toBe('"v1"');
  const doc = await get.json();
  const h = { 'X-Req': '1' };
  expect((await r.put('/api/projects/x1/captions', { data: doc, headers: h })).status()).toBe(428);
  const ok = await r.put('/api/projects/x1/captions', { data: doc, headers: { ...h, 'If-Match': '"v1"' } });
  expect(await ok.json()).toEqual({ version: 2 });
  const stale = await r.put('/api/projects/x1/captions', { data: doc, headers: { ...h, 'If-Match': '1' } });
  expect(stale.status()).toBe(409);
  const body = await stale.json();
  expect(body.error).toBe('version_conflict');
  expect(body.doc.version).toBe(2);
  const range = await r.get('/api/projects/x1/proxy.mp4', { headers: { Range: 'bytes=0-99' } });
  expect(range.status()).toBe(206);
  expect((await range.body()).length).toBe(100);
});

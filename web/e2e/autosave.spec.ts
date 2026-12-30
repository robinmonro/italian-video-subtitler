// F11: autosave (debounced PUT + If-Match), offline copy on this phone + resync, 409 dialog.
import { expect, test, type Page, type Request } from '@playwright/test';
import { openEditor } from './editor-helpers.ts';
import { watchErrors } from './helpers.ts';

const CAPTIONS = '**/api/projects/demo/captions';
const DRAFT = 'subtitler.draft.demo';
const isPut = (r: Request) => r.method() === 'PUT' && r.url().endsWith('/api/projects/demo/captions');
const saveStatus = (page: Page) => page.getByTestId('save-status');
const conflictDialog = (page: Page) => page.getByRole('dialog', { name: 'This video was changed elsewhere' });

type Doc = { version: number; blocks: { it: string }[] };
async function serverDoc(page: Page): Promise<Doc> {
  return (await page.request.get('/api/projects/demo/captions')).json();
}

/** Open the last block ("Perfetto!") and replace its Italian text. */
async function editLast(page: Page, text: string) {
  await page.getByRole('button', { name: /Perfetto!/ }).click();
  await page.getByLabel('Italian').fill(text);
}

/** Make every caption PUT fail as if the network were down. */
async function goOffline(page: Page) {
  await page.route(CAPTIONS, (route) =>
    route.request().method() === 'PUT' ? route.abort('internetdisconnected') : route.continue(),
  );
}

async function backOnline(page: Page) {
  await page.unroute(CAPTIONS);
  const put = page.waitForRequest(isPut);
  await page.evaluate(() => window.dispatchEvent(new Event('online')));
  return put;
}

test('an edit is saved 800 ms after the last keystroke, with If-Match', async ({ page }) => {
  const watch = await watchErrors(page);
  await openEditor(page);
  await expect(saveStatus(page)).toHaveText('Saved');
  let puts = 0;
  page.on('request', (r) => {
    if (isPut(r)) puts++;
  });

  await page.getByRole('button', { name: /Perfetto!/ }).click();
  const put = page.waitForRequest(isPut);
  const t0 = Date.now();
  await page.getByLabel('Italian').fill('Benissimo!');
  await expect(saveStatus(page)).toHaveText('Saving…');
  const req = await put;
  expect(Date.now() - t0).toBeGreaterThanOrEqual(600);
  expect(req.headers()['if-match']).toBe('"v1"');
  expect(req.headers()['x-req']).toBe('1');
  expect((req.postDataJSON() as Doc).blocks[3].it).toBe('Benissimo!');
  await expect(saveStatus(page)).toHaveText('Saved');

  const doc = await serverDoc(page);
  expect(doc.version).toBe(2);
  expect(doc.blocks[3].it).toBe('Benissimo!');
  expect(puts).toBe(1);
  expect(await watch.csp()).toEqual([]);
  expect(watch.errors).toEqual([]);
});

test('offline: "Saved on this phone" banner, then resync when back online', async ({ page }) => {
  const watch = await watchErrors(page);
  await openEditor(page);
  await goOffline(page);
  await editLast(page, 'Senza rete');
  await expect(saveStatus(page)).toHaveText('Saved on this phone');
  await expect(page.getByTestId('offline-banner')).toBeVisible();
  const draft = JSON.parse((await page.evaluate((k) => localStorage.getItem(k), DRAFT)) ?? 'null');
  expect(draft.base).toBe(1);
  expect(draft.doc.blocks[3].it).toBe('Senza rete');

  const req = await backOnline(page);
  expect(req.headers()['if-match']).toBe('"v1"');
  await expect(saveStatus(page)).toHaveText('Saved');
  await expect(page.getByTestId('offline-banner')).toBeHidden();
  expect(await page.evaluate((k) => localStorage.getItem(k), DRAFT)).toBeNull();
  const doc = await serverDoc(page);
  expect(doc.version).toBe(2);
  expect(doc.blocks[3].it).toBe('Senza rete');
  expect(await watch.csp()).toEqual([]);
});

test('reload while offline with unsaved edits restores the copy on this phone', async ({ page }) => {
  const watch = await watchErrors(page);
  await openEditor(page);
  await goOffline(page);
  await editLast(page, 'Salvato sul telefono');
  await expect(saveStatus(page)).toHaveText('Saved on this phone');

  await page.reload();
  const list = page.getByTestId('caption-list');
  await expect(list.locator('li')).toHaveCount(4);
  await expect(list).toContainText('Salvato sul telefono');
  await expect(saveStatus(page)).toHaveText('Saved on this phone'); // resend failed: still offline
  expect((await serverDoc(page)).version).toBe(1);

  await backOnline(page);
  await expect(saveStatus(page)).toHaveText('Saved');
  const doc = await serverDoc(page);
  expect(doc.version).toBe(2);
  expect(doc.blocks[3].it).toBe('Salvato sul telefono');
  expect(await watch.csp()).toEqual([]);
});

/** Another device saves (version 1 → 2, first block changed), then we edit → 409. */
async function conflict(page: Page) {
  const r = await page.request.post('/api/_mock/projects/demo/captions/bump', {
    data: { it: 'Cambiato altrove' },
    headers: { 'X-Req': '1' },
  });
  expect(r.ok()).toBe(true);
  await editLast(page, 'Il mio testo');
  const dialog = conflictDialog(page);
  await expect(dialog).toBeVisible();
  await expect(saveStatus(page)).toHaveText('Not saved');
  return dialog;
}

test('409 → Keep mine re-saves over the server version', async ({ page }) => {
  const watch = await watchErrors(page);
  await openEditor(page);
  const dialog = await conflict(page);

  // Modal: focus is inside, Escape does not dismiss it.
  expect(await page.evaluate(() => !!document.activeElement?.closest('dialog'))).toBe(true);
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');
  await expect(dialog).toBeVisible();
  for (const name of ['Keep mine', 'Take theirs']) {
    const box = await dialog.getByRole('button', { name }).boundingBox();
    expect(box?.height ?? 0).toBeGreaterThanOrEqual(43.99);
    expect(box?.width ?? 0).toBeGreaterThanOrEqual(43.99);
  }

  const put = page.waitForRequest(isPut);
  await dialog.getByRole('button', { name: 'Keep mine' }).click();
  expect((await put).headers()['if-match']).toBe('"v2"');
  await expect(dialog).toBeHidden();
  await expect(saveStatus(page)).toHaveText('Saved');
  const doc = await serverDoc(page);
  expect(doc.version).toBe(3);
  expect(doc.blocks[3].it).toBe('Il mio testo');
  expect(doc.blocks[0].it).not.toBe('Cambiato altrove');
  expect(await watch.csp()).toEqual([]);
});

test('409 → Take theirs loads the server copy', async ({ page }) => {
  const watch = await watchErrors(page);
  await openEditor(page);
  const dialog = await conflict(page);
  let puts = 0;
  page.on('request', (r) => {
    if (isPut(r)) puts++;
  });

  await dialog.getByRole('button', { name: 'Take theirs' }).click();
  await expect(dialog).toBeHidden();
  await expect(saveStatus(page)).toHaveText('Saved');
  const list = page.getByTestId('caption-list');
  await expect(list).toContainText('Cambiato altrove');
  await expect(page.getByTestId('caption-overlay')).not.toContainText('Il mio testo');
  await page.waitForTimeout(1200); // past the debounce: nothing is sent
  expect(puts).toBe(0);
  const doc = await serverDoc(page);
  expect(doc.version).toBe(2);
  expect(doc.blocks[3].it).toBe('Perfetto!');
  expect(await page.evaluate((k) => localStorage.getItem(k), DRAFT)).toBeNull();
  expect(await watch.csp()).toEqual([]);
});

test('422 bad markup: names the caption, no retry loop, saves after the next edit', async ({ page }) => {
  await openEditor(page);
  let puts = 0;
  page.on('request', (r) => {
    if (isPut(r)) puts++;
  });
  await editLast(page, 'Perf{etto');
  await expect(page.getByTestId('save-error')).toContainText('caption 4');
  await page.waitForTimeout(1500);
  expect(puts).toBe(1);
  await page.getByLabel('Italian').fill('Perfetto, davvero');
  await expect(saveStatus(page)).toHaveText('Saved');
  expect((await serverDoc(page)).blocks[3].it).toBe('Perfetto, davvero');
});

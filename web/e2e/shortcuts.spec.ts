// F14: desktop keyboard shortcuts and the two-column layout (project "desktop", Desktop Chrome).
import { expect, test, type Page } from '@playwright/test';
import { openEditor } from './editor-helpers.ts';
import { signIn, watchErrors } from './helpers.ts';

const list = (page: Page) => page.getByTestId('caption-list');
const rows = (page: Page) => list(page).locator('li');
const be = (page: Page) => page.getByTestId('block-editor');
const range = (page: Page) => page.getByTestId('block-range');
const playhead = (page: Page) => page.getByTestId('playhead');
const paused = (page: Page) => page.locator('video').evaluate((v: HTMLVideoElement) => v.paused);

async function openBlock(page: Page, text: RegExp) {
  await list(page).getByRole('button', { name: text }).click();
  await expect(be(page)).toBeVisible();
}

/** Move focus off any control (keys then go to the page). */
const blurAll = (page: Page) => page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());

test('Space/K play and pause; J/L move 1 s; Space still activates a focused button', async ({ page }) => {
  await openEditor(page);
  await blurAll(page);
  await page.keyboard.press('Space');
  await expect.poll(() => paused(page)).toBe(false);
  await page.keyboard.press('k');
  await expect.poll(() => paused(page)).toBe(true);

  await page.getByRole('slider', { name: 'Seek' }).fill('3');
  await blurAll(page);
  await page.keyboard.press('l');
  await expect(playhead(page)).toHaveText('0:04.0');
  await page.keyboard.press('j');
  await page.keyboard.press('j');
  await expect(playhead(page)).toHaveText('0:02.0');

  // A focused caption row: Space opens it (native button behaviour), playback untouched.
  await list(page).getByRole('button', { name: /Oggi andiamo/ }).focus();
  await page.keyboard.press('Space');
  await expect(be(page)).toBeVisible();
  expect(await paused(page)).toBe(true);
});

test('Alt+[ / Alt+] set the open block’s start/end; plain keys type in text boxes', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/); // playhead → 0:03.0
  await blurAll(page);
  await page.keyboard.press('l');
  await page.keyboard.press('Alt+BracketLeft');
  await expect(range(page)).toHaveText('0:04.0 → 0:05.6');
  await page.keyboard.press('l');
  await page.keyboard.press('Alt+BracketRight');
  await expect(range(page)).toHaveText('0:04.0 → 0:05.0');

  const it = page.getByLabel('Italian');
  await it.focus();
  await page.keyboard.press('End');
  await page.keyboard.type(' jkl k');
  await page.keyboard.press('Alt+BracketLeft');
  await expect(it).toHaveValue(/ jkl k\[?$/);
  await expect(playhead(page)).toHaveText('0:05.0');
  await expect(range(page)).toHaveText('0:04.0 → 0:05.0');
  expect(await paused(page)).toBe(true);
});

test('Ctrl/⌘+Shift+S splits at the caret, Ctrl/⌘+Shift+M merges, Ctrl/⌘+Z / Shift+Z undo and redo', async ({
  page,
}) => {
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  const it = page.getByLabel('Italian');
  await it.evaluate((el: HTMLTextAreaElement) => {
    el.focus();
    el.setSelectionRange(10, 10);
  });
  await page.keyboard.press('ControlOrMeta+Shift+S');
  await expect(rows(page)).toHaveCount(5);
  await expect(it).toHaveValue('Oggi andiamo');

  // Outside text boxes Ctrl/⌘+Z is the editor's undo.
  await page.getByRole('button', { name: 'Set start to playhead' }).focus();
  await page.keyboard.press('ControlOrMeta+z');
  await expect(rows(page)).toHaveCount(4);
  await page.keyboard.press('ControlOrMeta+Shift+z');
  await expect(rows(page)).toHaveCount(5);
  await page.keyboard.press('ControlOrMeta+z');
  await expect(rows(page)).toHaveCount(4);

  await page.keyboard.press('ControlOrMeta+Shift+M');
  await expect(rows(page)).toHaveCount(3);
  await expect(it).toHaveValue('Oggi andiamo al mercato insieme Ieri ho visto {+gl}i amici -il a Roma>Milano');
  await page.keyboard.press('ControlOrMeta+z');
  await expect(rows(page)).toHaveCount(4);
});

test('Ctrl/⌘+Z in a text box is the box’s own undo, not the editor’s', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Ciao a tutti/);
  await page.getByRole('button', { name: 'Start 0.1 s later' }).click();
  await expect(page.getByTestId('start-time')).toHaveText('0:00.6');

  const it = page.getByLabel('Italian');
  await it.focus();
  await page.keyboard.press('End');
  await page.keyboard.type('xyz');
  await expect(it).toHaveValue('Ciao a tutti, sono Marcoxyz');
  await page.keyboard.press('ControlOrMeta+z');
  await expect(it).toHaveValue('Ciao a tutti, sono Marco');
  await expect(page.getByTestId('start-time')).toHaveText('0:00.6'); // the nudge stays
  await expect(rows(page)).toHaveCount(4);
});

test('"?" lists the shortcuts; Escape closes and focus returns', async ({ page }) => {
  await openEditor(page);
  const row = list(page).getByRole('button', { name: /Perfetto!/ });
  await row.focus();
  await page.keyboard.press('?');
  const dlg = page.getByTestId('shortcuts-dialog');
  await expect(dlg).toBeVisible();
  await expect(dlg.getByRole('heading', { name: 'Keyboard shortcuts' })).toBeVisible();
  await expect(dlg).toContainText('Play or pause');
  // Keys inside the dialog don't reach the player.
  await page.keyboard.press('k');
  expect(await paused(page)).toBe(true);
  await page.keyboard.press('Escape');
  await expect(dlg).toHaveCount(0);
  await expect(row).toBeFocused();

  const btn = page.getByRole('button', { name: 'Keyboard shortcuts' });
  await btn.click();
  await expect(dlg).toBeVisible();
  await dlg.getByRole('button', { name: 'Close' }).click();
  await expect(btn).toBeFocused();
});

test('desktop layout: sticky video beside the list; waveform open at ≥ 1200 px', async ({ page }) => {
  const watch = await watchErrors(page);
  await openEditor(page);
  const video = page.locator('section.sticky');
  const vb = (await video.boundingBox())!;
  const lb = (await list(page).boundingBox())!;
  expect(vb.x + vb.width).toBeLessThanOrEqual(lb.x);
  expect(await video.evaluate((el) => getComputedStyle(el).position)).toBe('sticky');
  await openBlock(page, /Oggi andiamo/);
  await expect(page.getByTestId('fine-timing')).toHaveAttribute('open', '');
  // Scrolling the list leaves the video in place.
  await page.mouse.wheel(0, 2000);
  await expect.poll(async () => (await video.boundingBox())!.y).toBeGreaterThanOrEqual(52);
  expect((await video.boundingBox())!.y).toBeLessThan(120);
  expect(await watch.csp()).toEqual([]);
  expect(watch.errors).toEqual([]);
});

test('between 768 and 1200 px: two columns, waveform closed until asked', async ({ page }) => {
  await page.setViewportSize({ width: 1000, height: 760 });
  await openEditor(page);
  const vb = (await page.locator('section.sticky').boundingBox())!;
  const lb = (await list(page).boundingBox())!;
  expect(vb.x + vb.width).toBeLessThanOrEqual(lb.x);
  await openBlock(page, /Oggi andiamo/);
  await expect(page.getByTestId('fine-timing')).not.toHaveAttribute('open', '');
});

test('videos, processing and export are centred with capped widths at desktop size', async ({ page }) => {
  await signIn(page);
  const vw = page.viewportSize()!.width;
  const upload = (await page.locator('label.upload').boundingBox())!;
  expect(upload.width).toBeLessThanOrEqual(28 * 16);

  const narrow = async () => {
    const main = (await page.locator('main').boundingBox())!;
    expect(main.width).toBeLessThanOrEqual(28 * 16 + 1);
    expect(Math.abs(main.x - (vw - main.x - main.width))).toBeLessThan(20); // centred
  };
  await page.route('**/api/uploads', (route) => route.continue({ url: `${route.request().url()}?fail=translating` }));
  await page.locator('input[type=file]').setInputFiles('e2e/.media/short.mp4');
  await expect(page).toHaveURL(/#\/v\/[\w-]+\/processing$/, { timeout: 15_000 }); // upload under parallel load
  // The view swaps in a view transition, a frame or so after the URL changes.
  await expect(page.getByRole('list', { name: 'Progress' })).toBeVisible();
  await narrow();
  await page.goto('/#/v/demo/export/nope');
  await expect(page.getByRole('heading', { name: 'Export' })).toBeVisible();
  await narrow();
});

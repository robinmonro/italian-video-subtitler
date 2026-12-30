// Fine-timing waveform (F12): hidden behind "Fine timing"; a drag equals the nudges.
import { expect, test, type Page } from '@playwright/test';
import { openEditor } from './editor-helpers.ts';
import { smallTargets, watchErrors } from './helpers.ts';

const be = (page: Page) => page.getByTestId('block-editor');
const fine = (page: Page) => page.getByTestId('fine-timing');
const wave = (page: Page) => page.getByTestId('waveform');
const startHandle = (page: Page) => page.getByRole('slider', { name: 'Start time' });
const endHandle = (page: Page) => page.getByRole('slider', { name: 'End time' });
const startTime = (page: Page) => page.getByTestId('start-time');
const globalUndo = (page: Page) => page.getByRole('group', { name: 'Edit history' }).getByRole('button', { name: 'Undo' });

async function openBlock(page: Page, text: RegExp) {
  await page.getByTestId('caption-list').getByRole('button', { name: text }).click();
  await expect(be(page)).toBeVisible();
}

async function openFine(page: Page) {
  await fine(page).locator('summary').click();
  await expect(wave(page)).toBeVisible();
  // Let the height/opacity reveal finish: geometry is still changing while it runs.
  await fine(page).evaluate((el) =>
    Promise.all(el.getAnimations({ subtree: true }).map((a) => a.finished.catch(() => {}))),
  );
}

/** Pixels per second of the current (frozen-at-drag-start) view. */
async function pxPerSec(page: Page) {
  const span = Number(await wave(page).getAttribute('data-span'));
  const box = (await wave(page).boundingBox())!;
  return box.width / span;
}

/** Drag a handle horizontally by `dx` px with the mouse, in small steps. */
async function dragBy(page: Page, name: 'Start time' | 'End time', dx: number) {
  const h = page.getByRole('slider', { name });
  // Bottom of the viewport: clear of the sticky video (clicks elsewhere may have scrolled).
  await h.evaluate((el) => el.scrollIntoView({ block: 'end' }));
  const b = (await h.boundingBox())!;
  const x = b.x + b.width / 2;
  const y = b.y + b.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + dx, y, { steps: 8 });
  await page.mouse.up();
}

const value = async (page: Page, name: 'Start time' | 'End time') =>
  Number(await page.getByRole('slider', { name }).getAttribute('aria-valuenow'));

test('hidden until "Fine timing" is opened', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  await expect(fine(page)).toBeVisible();
  await expect(fine(page)).not.toHaveAttribute('open');
  await expect(wave(page)).toHaveCount(0);
  await expect(startHandle(page)).toHaveCount(0);
  await openFine(page);
  await expect(startHandle(page)).toHaveAttribute('aria-valuenow', '3');
  await expect(endHandle(page)).toHaveAttribute('aria-valuenow', '5.6');
  await expect(startHandle(page)).toHaveAttribute('aria-valuemin', '2.8');
  await expect(startHandle(page)).toHaveAttribute('aria-valuemax', '5.3');
  // The open state is remembered for the next block.
  await page.getByRole('button', { name: 'Close editor' }).click();
  await openBlock(page, /Perfetto!/);
  await expect(wave(page)).toBeVisible();
});

test('dragging a handle equals the equivalent nudges; one undo reverts the drag', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  await openFine(page);

  // +0.3 s worth of pixels (snapped to 0.05 s) → same as three "+" nudges.
  const pps = await pxPerSec(page);
  const dx = Math.round(0.3 * pps); // whole pixels: off-grid by < 1 px, which the snap absorbs
  await dragBy(page, 'Start time', dx);
  const snapped = Math.round(dx / pps / 0.05) * 0.05;
  expect(snapped).toBeCloseTo(0.3, 5);
  await expect(startTime(page)).toHaveText('0:03.3');
  expect(await value(page, 'Start time')).toBe(3.3);

  // One undo reverts the whole drag.
  await globalUndo(page).click();
  await expect(startTime(page)).toHaveText('0:03.0');
  expect(await value(page, 'Start time')).toBe(3);

  const later = be(page).getByRole('button', { name: 'Start 0.1 s later' });
  for (let i = 0; i < 3; i++) await later.click();
  expect(await value(page, 'Start time')).toBe(3.3);
  for (let i = 0; i < 3; i++) await globalUndo(page).click();
  expect(await value(page, 'Start time')).toBe(3);

  // Far to the left clamps at the previous caption's end, exactly like repeated "−".
  await dragBy(page, 'Start time', -Math.round(1.5 * (await pxPerSec(page))));
  expect(await value(page, 'Start time')).toBe(2.8);
  await globalUndo(page).click();
  expect(await value(page, 'Start time')).toBe(3);
  const earlier = be(page).getByRole('button', { name: 'Start 0.1 s earlier' });
  for (let i = 0; i < 5; i++) await earlier.click();
  expect(await value(page, 'Start time')).toBe(2.8);

  // The end handle too: −0.5 s.
  const before = await value(page, 'End time');
  await dragBy(page, 'End time', -Math.round(0.5 * (await pxPerSec(page))));
  expect(await value(page, 'End time')).toBeCloseTo(before - 0.5, 5);
  await expect(page.getByTestId('end-time')).toHaveText('0:05.1');
});

test('handles are keyboard sliders: arrows ±0.1 s, shift ±0.5 s', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  await openFine(page);
  await startHandle(page).focus();
  await page.keyboard.press('ArrowRight');
  await expect(startHandle(page)).toHaveAttribute('aria-valuenow', '3.1');
  await page.keyboard.press('Shift+ArrowRight');
  await expect(startHandle(page)).toHaveAttribute('aria-valuenow', '3.6');
  await page.keyboard.press('ArrowLeft');
  await expect(startHandle(page)).toHaveAttribute('aria-valuetext', '0:03.5');
  await endHandle(page).focus();
  await page.keyboard.press('Shift+ArrowLeft');
  await expect(endHandle(page)).toHaveAttribute('aria-valuenow', '5.1');
  await expect(page.getByTestId('end-time')).toHaveText('0:05.1');
  // Clamped like the buttons: end can't pass the next caption's start (6.0).
  for (let i = 0; i < 3; i++) await page.keyboard.press('Shift+ArrowRight');
  await expect(endHandle(page)).toHaveAttribute('aria-valuenow', '6');
});

test('tapping the waveform seeks; zoom buttons change the window', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  await openFine(page);
  const box = (await wave(page).boundingBox())!;
  const t0 = Number(await wave(page).getAttribute('data-t0'));
  const span = Number(await wave(page).getAttribute('data-span'));
  // Tap halfway between the start handle's line and the left edge (outside the handles).
  const x = box.x + 10;
  await wave(page).locator('canvas').click({ position: { x: 10, y: 10 } });
  const expected = t0 + ((x - box.x) / box.width) * span;
  await expect(page.getByTestId('playhead')).toHaveText(`0:0${(Math.round(expected * 10) / 10).toFixed(1)}`);

  await page.getByRole('button', { name: 'Zoom in' }).click();
  expect(Number(await wave(page).getAttribute('data-span'))).toBeCloseTo(span / 1.5, 5);
  await page.getByRole('button', { name: 'Zoom out' }).click();
  expect(Number(await wave(page).getAttribute('data-span'))).toBeCloseTo(span, 5);
});

test('only the handles block touch scrolling; a swipe on the waveform scrolls the page', async ({ page, browserName }) => {
  await page.setViewportSize({ width: 390, height: 500 });
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  await openFine(page);
  const ta = (sel: string) => wave(page).locator(sel).first().evaluate((el) => getComputedStyle(el).touchAction);
  expect(await ta('canvas')).toBe('pan-y');
  expect(await ta('.handle')).toBe('none');
  expect(await page.evaluate(() => getComputedStyle(document.querySelector('[data-testid=fine-timing]')!).touchAction)).toBe('auto');

  test.skip(browserName !== 'chromium', 'touch gestures are synthesised through CDP (Chromium only)');
  // Bring the waveform's bottom edge just above the viewport's bottom (clear of the sticky video).
  await wave(page).evaluate((el) => window.scrollBy(0, el.getBoundingClientRect().bottom - window.innerHeight + 8));
  const box = (await wave(page).boundingBox())!;
  const before = await page.evaluate(() => window.scrollY);
  const cdp = await page.context().newCDPSession(page);
  // Swipe up over the canvas, away from both handles.
  const x = box.x + 6;
  const y0 = box.y + box.height - 10;
  expect(await page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.tagName, [x, y0])).toBe('CANVAS');
  const send = (type: 'touchStart' | 'touchMove' | 'touchEnd', y?: number) =>
    cdp.send('Input.dispatchTouchEvent', { type, touchPoints: y === undefined ? [] : [{ x, y }] });
  await send('touchStart', y0);
  for (let i = 1; i <= 10; i++) await send('touchMove', y0 - i * 20);
  await send('touchEnd');
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(before + 20);
});

test('"Waveform unavailable" when peaks.json is missing', async ({ page }) => {
  await page.route('**/api/projects/*/peaks.json', (r) =>
    r.fulfill({ status: 404, contentType: 'application/json', body: '{"error":"not_found","code":"not_found"}' }),
  );
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  await openFine(page);
  await expect(wave(page).getByText('Waveform unavailable')).toBeVisible();
  // The handles still work without peaks.
  await startHandle(page).focus();
  await page.keyboard.press('ArrowRight');
  await expect(startTime(page)).toHaveText('0:03.1');
});

test('peaks.json is fetched once per project', async ({ page }) => {
  let hits = 0;
  page.on('request', (r) => {
    if (r.url().endsWith('/peaks.json')) hits++;
  });
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  await openFine(page);
  await openBlock(page, /Perfetto!/);
  await expect(wave(page)).toBeVisible();
  await openBlock(page, /Ciao a tutti/);
  await expect(wave(page)).toBeVisible();
  expect(hits).toBe(1);
});

test('zero CSP violations; waveform targets ≥ 44 px', async ({ page }) => {
  const watch = await watchErrors(page);
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  expect(await smallTargets(page)).toEqual([]);
  await openFine(page);
  await dragBy(page, 'End time', -20);
  expect(await smallTargets(page)).toEqual([]);
  for (const h of [startHandle(page), endHandle(page)]) {
    const b = (await h.boundingBox())!;
    expect(b.width).toBeGreaterThanOrEqual(43.99);
    expect(b.height).toBeGreaterThanOrEqual(43.99);
  }
  expect(await watch.csp()).toEqual([]);
  expect(watch.errors).toEqual([]);
});

test('open by default at ≥ 1200 px', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  await expect(fine(page)).toHaveAttribute('open');
  await expect(wave(page)).toBeVisible();
});

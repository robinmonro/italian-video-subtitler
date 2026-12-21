// Core editing UX (F7 caption list follow mode, F8 block editor, F9 split/merge/more + undo).
import { expect, test, type Locator, type Page } from '@playwright/test';
import { openEditor } from './editor-helpers.ts';
import { smallTargets, watchErrors } from './helpers.ts';

const list = (page: Page) => page.getByTestId('caption-list');
const rows = (page: Page) => list(page).locator('li');
const be = (page: Page) => page.getByTestId('block-editor');
const toast = (page: Page) => page.getByTestId('undo-toast');
const globalUndo = (page: Page) => page.getByRole('group', { name: 'Edit history' }).getByRole('button', { name: 'Undo' });

async function openBlock(page: Page, text: RegExp) {
  await list(page).getByRole('button', { name: text }).click();
  await expect(be(page)).toBeVisible();
}

/** Row fully visible below the sticky video/transport (portrait). */
function clearOfSticky(row: Locator) {
  return row.evaluate((el) => {
    const r = el.getBoundingClientRect();
    const s = document.querySelector('section.sticky')!.getBoundingClientRect();
    return r.top >= s.bottom - 1 && r.bottom <= window.innerHeight + 1;
  });
}

test('tapping a row seeks to its start and opens the editor', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  await expect(page.getByTestId('playhead')).toHaveText('0:03.0');
  await expect(page.getByTestId('block-range')).toHaveText('0:03.0 → 0:05.6');
  await expect(page.getByLabel('Italian')).toHaveValue('Oggi andiamo al mercato insieme');
  // Escape closes and returns focus to the row.
  await page.getByLabel('Italian').press('Escape');
  await expect(be(page)).toHaveCount(0);
  await expect(list(page).getByRole('button', { name: /Oggi andiamo/ })).toBeFocused();
  // Tapping another row moves the editor there.
  await openBlock(page, /Perfetto!/);
  await openBlock(page, /Ciao a tutti/);
  await expect(be(page)).toHaveCount(1);
  await expect(page.getByLabel('Italian')).toHaveValue('Ciao a tutti, sono Marco');
});

test('the list shows correction marks', async ({ page }) => {
  await openEditor(page);
  const row = rows(page).nth(2);
  await expect(row.locator('ins.added')).toHaveText('gl');
  await expect(row.locator('del.extra')).toHaveText('il');
  await expect(row.locator('del.wrong')).toHaveText('Roma');
  await expect(row.locator('ins.fix')).toHaveText('Milano');
});

test('the active row follows playback until a manual scroll; Jump to now resumes', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 600 });
  await openEditor(page);
  const last = rows(page).nth(3);
  const scrub = page.getByRole('slider', { name: 'Seek' });
  await page.evaluate(() => window.scrollTo(0, 0));
  expect(await clearOfSticky(last)).toBe(false);

  await scrub.fill('9');
  await expect(last).toHaveAttribute('aria-current', 'true');
  await expect.poll(() => clearOfSticky(last)).toBe(true);

  // A hand scroll (wheel/touch gesture + scroll) pauses following.
  await page.evaluate(() => {
    window.dispatchEvent(new WheelEvent('wheel', { deltaY: -500 }));
    window.scrollTo(0, 0);
  });
  const jump = page.getByRole('button', { name: /Jump to now/ });
  await expect(jump).toBeVisible();
  await scrub.fill('0.6');
  await expect(rows(page).first()).toHaveAttribute('aria-current', 'true');
  await scrub.fill('9');
  await page.waitForTimeout(300);
  expect(await clearOfSticky(last)).toBe(false); // not following

  await jump.click();
  await expect(jump).toBeHidden();
  await expect.poll(() => clearOfSticky(last)).toBe(true);
});

test('editing IT updates the overlay live; bad markup is explained, not blocked', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Perfetto!/);
  const it = page.getByLabel('Italian');
  await it.fill('Benissimo!');
  await expect(page.getByTestId('caption-overlay')).toContainText('Benissimo!');
  await it.fill('Bene {+gl');
  await expect(it).toHaveValue('Bene {+gl');
  await expect(page.getByTestId('it-error')).toContainText("unclosed '{'");
  await expect(it).toHaveAttribute('aria-invalid', 'true');
  await it.fill('Bene {+gl}i');
  await expect(page.getByTestId('it-error')).toHaveCount(0);
});

test('Set start = playhead and ±0.1 s nudges', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  await page.getByRole('slider', { name: 'Seek' }).fill('3.4');
  await page.getByRole('button', { name: 'Set start to playhead' }).click();
  await expect(page.getByTestId('start-time')).toHaveText('0:03.4');
  await page.getByRole('button', { name: 'Start 0.1 s later' }).click();
  await expect(page.getByTestId('start-time')).toHaveText('0:03.5');
  await page.getByRole('button', { name: 'Start 0.1 s earlier' }).click();
  await page.getByRole('button', { name: 'Start 0.1 s earlier' }).click();
  await expect(page.getByTestId('start-time')).toHaveText('0:03.3');
  await page.getByRole('button', { name: 'End 0.1 s later' }).click();
  await expect(page.getByTestId('end-time')).toHaveText('0:05.7');
  await page.getByRole('slider', { name: 'Seek' }).fill('5.2');
  await page.getByRole('button', { name: 'Set end to playhead' }).click();
  await expect(page.getByTestId('end-time')).toHaveText('0:05.2');
  // Keyboard activation nudges once too.
  await page.getByRole('button', { name: 'End 0.1 s earlier' }).focus();
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('end-time')).toHaveText('0:05.1');
});

test('long-press repeats with acceleration; one undo restores the whole hold', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  const end = page.getByTestId('end-time');
  await expect(end).toHaveText('0:05.6');
  await page.getByRole('button', { name: 'End 0.1 s earlier' }).hover();
  await page.mouse.down();
  // Hold until the repeat has taken >= 7 steps (about 1.2 s locally; slower CI runners get
  // more time), so the test checks repeat-on-hold rather than runner speed.
  const endSeconds = async () => Number((await end.textContent())!.split(':')[1]);
  await expect.poll(endSeconds, { timeout: 5_000, intervals: [50] }).toBeLessThan(5.0);
  await page.mouse.up();
  await globalUndo(page).click();
  await expect(end).toHaveText('0:05.6');
});

test('split at the text cursor is word-aligned and proportional; the toast undoes it', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  await page.getByLabel('Italian').evaluate((el: HTMLTextAreaElement) => {
    el.focus();
    el.setSelectionRange(10, 10); // inside "andiamo": snaps to the word boundary after it
  });
  await page.getByRole('button', { name: 'Split', exact: true }).click();
  await expect(rows(page)).toHaveCount(5);
  await expect(page.getByLabel('Italian')).toHaveValue('Oggi andiamo');
  await expect(page.getByLabel('English')).toHaveValue("Today we're going");
  await expect(page.getByTestId('block-range')).toHaveText('0:03.0 → 0:04.0'); // 12/31 of 2.6 s
  await expect(rows(page).nth(2)).toContainText('al mercato insieme');
  await expect(rows(page).nth(2)).toContainText('to the market together');
  await expect(toast(page)).toContainText('Caption split');
  await toast(page).getByRole('button', { name: 'Undo' }).click();
  await expect(rows(page)).toHaveCount(4);
  await expect(page.getByLabel('Italian')).toHaveValue('Oggi andiamo al mercato insieme');
  await expect(toast(page)).not.toContainText('Caption split');
});

test('split without a cursor: at the playhead inside the block, else in the middle', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  await page.getByRole('button', { name: 'Split', exact: true }).click(); // playhead at start → middle
  await expect(page.getByLabel('Italian')).toHaveValue('Oggi andiamo al');
  await expect(page.getByTestId('block-range')).toHaveText('0:03.0 → 0:04.3');
  await globalUndo(page).click();
  await page.getByRole('slider', { name: 'Seek' }).fill('3.6');
  await page.getByRole('button', { name: 'Split', exact: true }).click();
  await expect(page.getByTestId('block-range')).toHaveText('0:03.0 → 0:03.6');
  await expect(page.getByLabel('Italian')).toHaveValue('Oggi'); // 23 % of the text
});

test('merge joins with the next block; undo restores', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Ciao a tutti/);
  await page.getByRole('button', { name: 'Merge', exact: true }).click();
  await expect(rows(page)).toHaveCount(3);
  await expect(page.getByLabel('Italian')).toHaveValue('Ciao a tutti, sono Marco Oggi andiamo al mercato insieme');
  await expect(page.getByTestId('block-range')).toHaveText('0:00.5 → 0:05.6');
  await toast(page).getByRole('button', { name: 'Undo' }).click();
  await expect(rows(page)).toHaveCount(4);
  await expect(page.getByLabel('Italian')).toHaveValue('Ciao a tutti, sono Marco');
  // The last block has nothing to merge with.
  await openBlock(page, /Perfetto!/);
  await expect(page.getByRole('button', { name: 'Merge', exact: true })).toBeDisabled();
});

test('More → delete, then undo; insert after and duplicate', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Ieri ho visto/);
  await page.getByText('More', { exact: true }).click();
  await page.getByRole('button', { name: 'Delete' }).click();
  await expect(rows(page)).toHaveCount(3);
  await expect(be(page)).toHaveCount(0);
  await expect(toast(page)).toContainText('Caption deleted');
  await toast(page).getByRole('button', { name: 'Undo' }).click();
  await expect(rows(page)).toHaveCount(4);
  await expect(list(page)).toContainText('Milano');

  await openBlock(page, /Perfetto!/);
  await page.getByText('More', { exact: true }).click();
  await page.getByRole('button', { name: 'Duplicate' }).click();
  await expect(rows(page)).toHaveCount(5);
  await expect(page.getByTestId('block-range')).toHaveText('0:09.2 → 0:09.8'); // no gap: halves
  await expect(page.getByLabel('Italian')).toHaveValue('Perfetto!');
  await globalUndo(page).click();
  await expect(rows(page)).toHaveCount(4);
  await expect(be(page)).toHaveCount(0); // the open block was undone away

  await openBlock(page, /Ciao a tutti/);
  await page.getByText('More', { exact: true }).click();
  await page.getByRole('button', { name: 'Insert after' }).click();
  await expect(toast(page)).toContainText('No room after this caption'); // 0.2 s gap
  await openBlock(page, /Oggi andiamo/);
  await page.getByText('More', { exact: true }).click();
  await page.getByRole('button', { name: 'Insert after' }).click();
  await expect(rows(page)).toHaveCount(5);
  await expect(page.getByTestId('block-range')).toHaveText('0:05.6 → 0:06.0');
  await expect(page.getByLabel('Italian')).toHaveValue('');
});

test('retranslate this line applies the new EN; undoable; next save has no conflict', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  await page.getByText('More', { exact: true }).click();
  const req = page.waitForRequest((r) => r.url().endsWith('/retranslate'));
  await page.getByRole('button', { name: 'Retranslate this line' }).click();
  expect((await req).postDataJSON()).toEqual({ block_ids: ['b0002'] });
  const en = page.getByLabel('English');
  await expect(en).toHaveValue('Retranslated: Oggi andiamo al mercato insieme');
  await expect(toast(page)).toContainText('Line retranslated');
  await globalUndo(page).click();
  await expect(en).toHaveValue("Today we're going to the market together");
  await page.getByRole('button', { name: 'Redo' }).click();
  await expect(en).toHaveValue('Retranslated: Oggi andiamo al mercato insieme');
  // The server bumped the version; the editor adopted it, so autosave doesn't 409.
  const put = page.waitForResponse((r) => r.url().endsWith('/captions') && r.request().method() === 'PUT');
  await page.getByLabel('Italian').fill('Oggi andiamo al mercato');
  await page.getByLabel('Italian').blur();
  expect((await put).status()).toBe(200);
});

test('editing controls are ≥ 44 px; zero CSP violations', async ({ page }) => {
  const watch = await watchErrors(page);
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  expect(await smallTargets(page)).toEqual([]);
  await page.getByText('More', { exact: true }).click();
  await expect(page.getByRole('button', { name: 'Delete' })).toBeVisible();
  expect(await smallTargets(page)).toEqual([]);
  await page.getByRole('button', { name: 'Merge', exact: true }).click();
  await expect(toast(page)).toBeVisible();
  expect(await smallTargets(page)).toEqual([]);
  await page.keyboard.press('Escape');
  await page.evaluate(() => {
    window.dispatchEvent(new WheelEvent('wheel', { deltaY: 100 }));
    window.scrollBy(0, 100);
  });
  expect(await smallTargets(page)).toEqual([]);
  expect(await watch.csp()).toEqual([]);
  expect(watch.errors).toEqual([]);
});

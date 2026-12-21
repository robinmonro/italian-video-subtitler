// Speaker editing (F10): chip → SpeakerPicker, footer [Speakers] → SpeakersSheet.
// Mock doc: A = Marco, B = Giulia; blocks b0001..b0004 are A, B, A, B.
import { expect, test, type Page } from '@playwright/test';
import { openEditor } from './editor-helpers.ts';
import { smallTargets, watchErrors } from './helpers.ts';

const list = (page: Page) => page.getByTestId('caption-list');
const rows = (page: Page) => list(page).locator(':scope > li');
const picker = (page: Page) => page.getByTestId('speaker-picker');
const sheet = (page: Page) => page.getByTestId('speakers-sheet');
const toast = (page: Page) => page.getByTestId('undo-toast');

async function openBlock(page: Page, text: RegExp) {
  await list(page).getByRole('button', { name: text }).click();
  await expect(page.getByTestId('block-editor')).toBeVisible();
}

/** Speaker name announced in each closed row (the open row reads from its chip). */
async function rowSpeakers(page: Page) {
  await expect(picker(page)).toHaveCount(0);
  return rows(page).evaluateAll((lis) =>
    lis.map((li) => {
      const chip = li.querySelector('[data-testid=speaker-chip]');
      if (chip) return /Speaker: (.*)\. Change/.exec(chip.getAttribute('aria-label') ?? '')?.[1] ?? '?';
      return li.querySelector('.visually-hidden')?.textContent?.replace(/,$/, '') ?? '?';
    }),
  );
}

async function openPicker(page: Page) {
  await page.getByTestId('speaker-chip').click();
  await expect(picker(page)).toBeVisible();
}

async function openSheet(page: Page) {
  await page.getByRole('button', { name: 'Speakers', exact: true }).click();
  await expect(sheet(page)).toBeVisible();
}

test('assign a speaker via the chip; the current one is checked', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Ciao a tutti/);
  await expect(page.getByTestId('speaker-chip')).toHaveText('M');
  await openPicker(page);
  await expect(picker(page).getByRole('button', { name: /Marco/ })).toHaveAttribute('aria-pressed', 'true');
  // Extras are hidden until "More" is opened.
  await expect(picker(page).getByLabel('Apply to following lines')).toBeHidden();
  await picker(page).getByRole('button', { name: /Giulia/ }).click();
  await expect(picker(page)).toHaveCount(0);
  await expect(page.getByTestId('speaker-chip')).toBeFocused();
  await expect(page.getByTestId('speaker-chip')).toHaveText('G');
  expect(await rowSpeakers(page)).toEqual(['Giulia', 'Giulia', 'Marco', 'Giulia']);

  // No speaker (plain note).
  await openPicker(page);
  await picker(page).getByRole('button', { name: /No speaker/ }).click();
  expect(await rowSpeakers(page)).toEqual(['none', 'Giulia', 'Marco', 'Giulia']);
  await expect(page.getByTestId('speaker-chip')).toHaveText('–');
});

test('apply to following changes later lines of the same old speaker; undo restores', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Ciao a tutti/);
  await openPicker(page);
  await picker(page).locator('summary').click();
  await picker(page).getByLabel('Apply to following lines').check();
  await picker(page).getByRole('button', { name: /Giulia/ }).click();
  expect(await rowSpeakers(page)).toEqual(['Giulia', 'Giulia', 'Giulia', 'Giulia']);
  await expect(toast(page)).toContainText('following lines');
  await toast(page).getByRole('button', { name: 'Undo' }).click();
  expect(await rowSpeakers(page)).toEqual(['Marco', 'Giulia', 'Marco', 'Giulia']);

  // Remembered for the session: the next picker opens with it on (and More open).
  await openPicker(page);
  await expect(picker(page).getByLabel('Apply to following lines')).toBeChecked();
});

test('new speaker from the picker is added with the next colour and assigned', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Oggi andiamo/);
  await openPicker(page);
  await picker(page).locator('summary').click();
  await picker(page).getByRole('button', { name: 'New speaker…' }).click();
  await expect(page.getByTestId('speaker-chip')).toHaveText('S3');
  await expect(page.getByTestId('speaker-chip')).toHaveCSS('background-color', 'rgb(106, 27, 154)');
  expect(await rowSpeakers(page)).toEqual(['Marco', 'Speaker 3', 'Marco', 'Giulia']);
  await expect(toast(page)).toContainText('New speaker added');
});

test('rename in the Speakers sheet shows up in the list and picker', async ({ page }) => {
  await openEditor(page);
  await openSheet(page);
  const name = sheet(page).getByLabel('Name of speaker 1');
  await name.fill('Roberto');
  await name.blur();
  await sheet(page).getByRole('button', { name: 'Close' }).click();
  await expect(sheet(page)).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Speakers', exact: true })).toBeFocused();
  expect(await rowSpeakers(page)).toEqual(['Roberto', 'Giulia', 'Roberto', 'Giulia']);
  await openBlock(page, /Oggi andiamo/);
  await openPicker(page);
  await expect(picker(page).getByRole('button', { name: /Roberto/ })).toBeVisible();
});

test('custom colour updates the overlay outline live; undo restores it; low contrast warns', async ({ page }) => {
  await openEditor(page);
  await openBlock(page, /Ciao a tutti/); // seeks into b0001 (Marco)
  const overlay = page.getByTestId('caption-overlay');
  await expect(overlay).toHaveAttribute('data-block', 'b0001');
  const stroke = () =>
    overlay.evaluate((el) => {
      const ink = [...el.querySelectorAll<HTMLElement>('.ink')].find(
        (s) => getComputedStyle(s).color === 'rgb(255, 255, 255)',
      );
      return ink ? getComputedStyle(ink).getPropertyValue('-webkit-text-stroke-color') : 'none';
    });
  expect(await stroke()).toBe('rgb(20, 45, 120)');

  await openSheet(page);
  const row = sheet(page).getByTestId('speaker-row').first();
  await row.getByLabel('Custom colour for Marco').fill('#123456');
  await expect.poll(stroke).toBe('rgb(18, 52, 86)');
  await expect(row.getByTestId('contrast-warning')).toHaveCount(0);

  // Preset swatch, then undo back to the custom colour.
  await row.getByRole('button', { name: 'teal' }).click();
  await expect.poll(stroke).toBe('rgb(0, 121, 107)');
  await expect(row.getByRole('button', { name: 'teal' })).toHaveAttribute('aria-pressed', 'true');
  await sheet(page).getByRole('button', { name: 'Undo' }).click();
  await expect.poll(stroke).toBe('rgb(18, 52, 86)');

  // A light colour is hard to read behind white text.
  await row.getByLabel('Custom colour for Marco').fill('#ffee88');
  await expect(row.getByTestId('contrast-warning')).toBeVisible();
});

test('max 6 speakers; remove unused directly, used via reassign', async ({ page }) => {
  await openEditor(page);
  await openSheet(page);
  const add = sheet(page).getByRole('button', { name: 'Add speaker' });
  for (let n = 3; n <= 6; n++) {
    await add.click();
    await expect(sheet(page).getByTestId('speaker-row')).toHaveCount(n);
  }
  await expect(add).toBeDisabled();
  await expect(sheet(page)).toContainText('Up to 6 speakers');
  expect(await smallTargets(page)).toEqual([]);

  // Unused: removed at once.
  await sheet(page).getByRole('button', { name: 'Remove Speaker 6' }).click();
  await expect(sheet(page).getByTestId('speaker-row')).toHaveCount(5);
  await expect(add).toBeEnabled();

  // Used: asks where its lines go.
  await sheet(page).getByRole('button', { name: 'Remove Giulia' }).click();
  await expect(sheet(page)).toContainText('2 lines use this speaker');
  await sheet(page).getByLabel('Move lines to').selectOption({ label: 'Marco' });
  expect(await smallTargets(page)).toEqual([]);
  await sheet(page).getByRole('button', { name: 'Move and remove' }).click();
  await expect(sheet(page).getByTestId('speaker-row')).toHaveCount(4);
  await sheet(page).getByRole('button', { name: 'Close' }).click();
  expect(await rowSpeakers(page)).toEqual(['Marco', 'Marco', 'Marco', 'Marco']);
});

test('picker at max speakers disables New speaker', async ({ page }) => {
  await openEditor(page);
  await openSheet(page);
  for (let n = 0; n < 4; n++) await sheet(page).getByRole('button', { name: 'Add speaker' }).click();
  await sheet(page).getByRole('button', { name: 'Close' }).click();
  await openBlock(page, /Ciao a tutti/);
  await openPicker(page);
  await picker(page).locator('summary').click();
  await expect(picker(page).getByRole('button', { name: 'New speaker…' })).toBeDisabled();
  // Escape closes only the picker, not the block editor.
  await page.keyboard.press('Escape');
  await expect(picker(page)).toHaveCount(0);
  await expect(page.getByTestId('block-editor')).toBeVisible();
});

test('speaker controls are ≥ 44 px; zero CSP violations', async ({ page }) => {
  const watch = await watchErrors(page);
  await openEditor(page);
  await openBlock(page, /Ciao a tutti/);
  await openPicker(page);
  await picker(page).locator('summary').click();
  await expect(picker(page).getByLabel('Apply to following lines')).toBeVisible();
  expect(await smallTargets(page)).toEqual([]);
  await picker(page).getByRole('button', { name: 'Close' }).click();
  await openSheet(page);
  expect(await smallTargets(page)).toEqual([]);
  await sheet(page).getByLabel('Custom colour for Marco').fill('#abcdef');
  await sheet(page).getByRole('button', { name: 'Close' }).click();
  expect(await watch.csp()).toEqual([]);
  expect(watch.errors).toEqual([]);
});

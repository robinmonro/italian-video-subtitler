// Screenshot every screen (light + dark) so an agent or a human can look at the UI.
// Not a test of behaviour: it only fails if a screen can't be reached.
// Run: `npm run shots` (all), `npm run shots -- --grep dark`, `npm run shots -- --project iphone`.
// Output: web/screenshots/<project>-<scheme>-<step>.png (git-ignored). See docs/FRONTEND_GUIDE.md §1.
import { expect, test, type Page } from '@playwright/test';
import { openEditor } from '../e2e/editor-helpers.ts';
import { signIn } from '../e2e/helpers.ts';

declare const process: { env: Record<string, string | undefined> }; // no @types/node
const OUT = process.env.SHOTS_OUT ?? 'screenshots';

/** Let transitions finish and fonts load before the capture. */
async function settle(page: Page) {
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(400);
}

for (const scheme of ['light', 'dark'] as const) {
  test(`screens ${scheme}`, async ({ page }, info) => {
    await page.emulateMedia({ colorScheme: scheme });
    const shot = async (name: string, fullPage = false) => {
      await settle(page);
      await page.screenshot({ path: `${OUT}/${info.project.name}-${scheme}-${name}.png`, fullPage });
    };

    await page.goto('/');
    await expect(page.getByLabel('Password')).toBeVisible();
    await shot('1-login');

    await signIn(page);
    await shot('2-videos-empty');

    // Fail at "translating" so the processing screen holds still, then shows its error state.
    await page.route('**/api/uploads', (r) => r.continue({ url: `${r.request().url()}?fail=translating` }));
    await page.locator('input[type=file]').setInputFiles('e2e/.media/short.mp4');
    await expect(page.locator('[data-state=current]')).toBeVisible({ timeout: 15_000 });
    await shot('3-processing');
    await expect(page.getByRole('alert')).toBeVisible({ timeout: 15_000 });
    await shot('3b-processing-failed');

    await page.getByRole('link', { name: 'Back to videos' }).click();
    await expect(page.getByTestId('video-card')).toHaveCount(1);
    await shot('4-videos-card');

    await openEditor(page);
    await shot('5-editor');

    await page.getByTestId('caption-list').locator('li').nth(1).locator('.row').click();
    await expect(page.getByTestId('block-editor')).toBeVisible();
    await shot('6-block-open', true);
    await page.getByRole('button', { name: 'Close editor' }).click();

    const speakers = page.getByRole('button', { name: /Speakers/ }).first();
    if (await speakers.isVisible()) {
      await speakers.click();
      await shot('7-speakers');
      await page.keyboard.press('Escape');
    }
    const exportBtn = page.getByRole('button', { name: /Export/ }).first();
    if (await exportBtn.isVisible()) {
      await exportBtn.click();
      await shot('8-export-sheet');
    }
  });
}

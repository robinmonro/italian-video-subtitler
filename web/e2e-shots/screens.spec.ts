// Screenshot every screen (light + dark) so an agent or a human can look at the UI.
// Not a test of behaviour: it only fails if a screen can't be reached.
// Run: `npm run shots` (all), `npm run shots -- --grep dark`, `npm run shots -- --project iphone`.
// Output: web/screenshots/<project>-<scheme>-<step>.png (git-ignored). See docs/FRONTEND_GUIDE.md §1.
// The "stress" group (`--grep stress`) adds long/empty/error states as <project>-<scheme>-s<N>-<name>.png,
// using the mock's stress fixtures and switches (web/mock/README.md).
import { expect, test, type Page } from '@playwright/test';
import { openEditor, signInApi } from '../e2e/editor-helpers.ts';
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

// ---------------------------------------------------------------- stress states

const X = { 'X-Req': '1' };

/** Open the editor for a stress fixture ('stress' = 60 blocks, 'single' = 1) once it is ready. */
async function openFixture(page: Page, id: 'stress' | 'single') {
  await page.goto(`/#/v/${id}`);
  await expect(page.getByTestId('caption-list').locator('li')).toHaveCount(id === 'stress' ? 60 : 1);
  await page.waitForFunction(() => (document.querySelector('video')?.readyState ?? 0) >= 1);
  await expect(page.getByTestId('caption-overlay')).toHaveAttribute('data-ready', 'true');
}

/** Open block `n` (0-based) of the caption list and wait for its editor. */
async function openBlock(page: Page, n: number) {
  await page.getByTestId('caption-list').locator('li').nth(n).locator('.row').click();
  await expect(page.getByTestId('block-editor')).toBeVisible();
}

for (const scheme of ['light', 'dark'] as const) {
  test.describe(`stress ${scheme}`, () => {
    const name = (n: string, info: { project: { name: string } }) =>
      `${OUT}/${info.project.name}-${scheme}-${n}.png`;

    test.beforeEach(async ({ page }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await signInApi(page);
    });

    test('videos + uploads', async ({ page }, info) => {
      const shot = async (n: string, fullPage = false) => {
        await settle(page);
        await page.screenshot({ path: name(n, info), fullPage });
      };
      expect((await page.request.post('/api/_mock/seed', { data: { set: 'many' }, headers: X })).ok()).toBe(true);
      await page.goto('/#/videos');
      await expect(page.getByTestId('video-card')).toHaveCount(9);
      await shot('s1-videos-many', true);

      // Over the 3-minute limit: refused in the browser, before any upload.
      await page.locator('input[type=file]').setInputFiles('e2e/.media/long.mp4');
      await expect(page.getByRole('alert')).toContainText('up to 3 minutes', { timeout: 15_000 });
      await shot('s2-upload-too-long');

      // Monthly cap reached: the server refuses the upload (402 budget_reached).
      await page.route('**/api/uploads', (r) => r.continue({ url: `${r.request().url()}?refuse=402` }));
      await page.locator('input[type=file]').setInputFiles('e2e/.media/short.mp4');
      await expect(page.getByRole('alert')).toContainText('budget has been reached', { timeout: 15_000 });
      await shot('s3-upload-budget');

      // A failure that can't be retried, with the long-title and no-title cards behind it.
      await page.goto('/#/v/seed-failed-hard/processing');
      await expect(page.getByRole('alert')).toBeVisible();
      await shot('s4-processing-failed-final');
      await page.goto('/#/v/seed-transcribing/processing');
      await expect(page.locator('[data-state=current]')).toBeVisible();
      await shot('s5-processing-long-title');
    });

    test('editor stress', async ({ page }, info) => {
      const shot = async (n: string, fullPage = false) => {
        await settle(page);
        await page.screenshot({ path: name(n, info), fullPage });
      };
      await openFixture(page, 'stress');
      await shot('s6-editor-stress');

      // Middle of the list (long 2–3 line rows), then one long block opened there.
      await page.getByTestId('caption-list').locator('li').nth(31).evaluate((el) => el.scrollIntoView({ block: 'center' }));
      await shot('s7-editor-stress-middle');
      await openBlock(page, 31);
      await shot('s7b-block-long-open');

      // Invalid correction markup in the open block.
      await page.getByLabel('Italian').fill('Allora {+gl oggi');
      await expect(page.getByLabel('Italian')).toHaveAttribute('aria-invalid', 'true');
      await expect(page.getByTestId('save-status')).not.toHaveAttribute('data-state', 'saving');
      await shot('s8-block-bad-markup');
      await page.getByLabel('Italian').fill('Allora oggi');
      await page.getByRole('button', { name: 'Close editor' }).click();

      const speakers = page.getByRole('button', { name: /Speakers/ }).first();
      await speakers.scrollIntoViewIfNeeded();
      await speakers.click();
      await expect(page.getByRole('dialog')).toBeVisible();
      await shot('s9-speakers-6');
      // The end of the sheet (6 = MAX_SPEAKERS, so no "Add speaker").
      await page.getByRole('dialog').evaluate((d) => {
        for (const el of [d, ...d.querySelectorAll('*')]) if (el.scrollHeight > el.clientHeight + 1) el.scrollTop = el.scrollHeight;
      });
      await shot('s9b-speakers-6-end');
    });

    test('editor single, offline, conflict', async ({ page }, info) => {
      const shot = async (n: string, fullPage = false) => {
        await settle(page);
        await page.screenshot({ path: name(n, info), fullPage });
      };
      await openFixture(page, 'single');
      await shot('s10-editor-single');

      // Offline: the edit stays on this phone and the banner explains it.
      await page.context().setOffline(true);
      await openBlock(page, 0);
      await page.getByLabel('Italian').fill('Ciao, sono offline');
      await expect(page.getByTestId('offline-banner')).toBeVisible();
      await shot('s11-editor-offline');
      await page.context().setOffline(false);
      await page.evaluate(() => window.dispatchEvent(new Event('online')));
      await expect(page.getByTestId('save-status')).toHaveText('Saved', { timeout: 10_000 });

      // Another device saved meanwhile → the next save gets a 409 → conflict dialog.
      const bump = await page.request.post('/api/_mock/projects/single/captions/bump', {
        data: { it: 'Cambiato altrove' },
        headers: X,
      });
      expect(bump.ok()).toBe(true);
      await page.getByLabel('Italian').fill('Il mio testo');
      await expect(page.getByRole('dialog', { name: 'This video was changed elsewhere' })).toBeVisible();
      await shot('s12-conflict');
    });

    test('export errors', async ({ page }, info) => {
      const shot = async (n: string, fullPage = false) => {
        await settle(page);
        await page.screenshot({ path: name(n, info), fullPage });
      };
      await openEditor(page); // demo
      await page.route('**/api/projects/demo/renders', (r) =>
        r.continue({ headers: { ...r.request().headers(), 'x-mock-fail': 'render' } }),
      );
      await page.getByRole('button', { name: /Export/ }).first().click();
      await page.getByRole('dialog').getByRole('button', { name: 'Render' }).click();
      await expect(page).toHaveURL(/#\/v\/demo\/export\/[\w-]+$/);
      await expect(page.getByRole('alert')).toBeVisible({ timeout: 10_000 });
      await shot('s13-render-failed');

      await page.goto('/#/v/demo/export/nope');
      await expect(page.getByRole('alert')).toContainText('no longer available');
      await shot('s14-export-gone');
    });
  });
}

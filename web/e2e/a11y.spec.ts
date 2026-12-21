// F14: axe (WCAG 2.2 A/AA rules) on every screen, light and dark, both device projects.
// Zero serious or critical violations.
import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { openEditor } from './editor-helpers.ts';
import { signIn } from './helpers.ts';

const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'];

/** Serious/critical axe violations on the page as it is now (one line per node). */
async function audit(page: Page, label: string): Promise<string[]> {
  // Sheets fade in: let enter transitions finish, or axe measures contrast mid-fade.
  await page.waitForFunction(() =>
    document.getAnimations().every((a) => a.playState !== 'running' || a.effect?.getTiming().iterations === Infinity),
  );
  const { violations } = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  return violations
    .filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .flatMap((v) =>
      v.nodes.map((n) => `[${label}] ${v.id} (${v.impact}): ${n.target.join(' ')} — ${n.failureSummary?.split('\n')[1] ?? ''}`),
    );
}

for (const scheme of ['light', 'dark'] as const) {
  test.describe(`${scheme} theme`, () => {
    test.use({ colorScheme: scheme });

    test('login, videos, processing', async ({ page }) => {
      const found: string[] = [];
      await page.goto('/');
      await expect(page.getByLabel('Password')).toBeVisible();
      found.push(...(await audit(page, 'login')));

      await signIn(page);
      found.push(...(await audit(page, 'videos (empty)')));

      // Fail at "translating" so the processing screen holds still long enough to audit.
      await page.route('**/api/uploads', (route) =>
        route.continue({ url: `${route.request().url()}?fail=translating` }),
      );
      await page.locator('input[type=file]').setInputFiles('e2e/.media/short.mp4');
      await expect(page).toHaveURL(/#\/v\/[\w-]+\/processing$/, { timeout: 15_000 }); // upload under parallel load
      await expect(page.locator('[data-state=current]')).toBeVisible();
      found.push(...(await audit(page, 'processing')));
      await expect(page.getByRole('alert')).toBeVisible({ timeout: 15_000 });
      found.push(...(await audit(page, 'processing (failed)')));

      await page.getByRole('link', { name: 'Back to videos' }).click();
      await expect(page.getByTestId('video-card')).toHaveCount(1);
      found.push(...(await audit(page, 'videos (card)')));
      expect(found).toEqual([]);
    });

    test('editor: default, block open, speakers sheet, export sheet, shortcuts', async ({ page }) => {
      const found: string[] = [];
      await openEditor(page);
      found.push(...(await audit(page, 'editor')));

      await page.getByTestId('caption-list').locator('li').nth(1).locator('.row').click();
      await expect(page.getByTestId('block-editor')).toBeVisible();
      await page.getByTestId('fine-timing').evaluate((d) => ((d as HTMLDetailsElement).open = true));
      await expect(page.getByTestId('fine-timing').locator('canvas')).toBeVisible();
      found.push(...(await audit(page, 'editor (block open)')));
      await page.getByRole('button', { name: 'Close editor' }).click();

      await page.getByRole('button', { name: 'Speakers' }).click();
      await expect(page.getByTestId('speakers-sheet')).toBeVisible();
      found.push(...(await audit(page, 'speakers sheet')));
      await page.getByTestId('speakers-sheet').getByRole('button', { name: 'Close' }).click();
      await expect(page.getByRole('button', { name: 'Speakers' })).toBeFocused();

      await page.getByRole('button', { name: 'Export', exact: true }).click();
      const sheet = page.getByTestId('export-sheet');
      await expect(sheet).toBeVisible();
      await sheet.getByText('More options').click();
      found.push(...(await audit(page, 'export sheet')));
      await page.keyboard.press('Escape');
      await expect(sheet).toHaveCount(0);
      await expect(page.getByRole('button', { name: 'Export', exact: true })).toBeFocused();

      await page.keyboard.press('?'); // the Keyboard shortcuts button is shown from 768 px
      await expect(page.getByTestId('shortcuts-dialog')).toBeVisible();
      found.push(...(await audit(page, 'shortcuts dialog')));
      expect(found).toEqual([]);
    });

    test('export view', async ({ page }) => {
      await openEditor(page);
      await page.getByRole('button', { name: 'Export', exact: true }).click();
      await page.getByTestId('export-sheet').getByRole('button', { name: 'Render' }).click();
      await expect(page).toHaveURL(/#\/v\/demo\/export\/[\w-]+$/);
      const found = await audit(page, 'export (rendering)');
      await expect(page.getByTestId('download')).toBeVisible({ timeout: 10_000 });
      found.push(...(await audit(page, 'export (ready)')));
      expect(found).toEqual([]);
    });
  });
}

test('portrait editor: a focused row is not hidden under the sticky video (WCAG 2.4.11)', async ({ page }) => {
  test.skip((page.viewportSize()?.width ?? 0) >= 768, 'portrait layout only');
  await openEditor(page);
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  const row = page.getByTestId('caption-list').locator('li').first().locator('.row');
  await row.focus();
  await expect
    .poll(() =>
      row.evaluate((el) => {
        const r = el.getBoundingClientRect();
        return r.top >= document.querySelector('section.sticky')!.getBoundingClientRect().bottom - 1;
      }),
    )
    .toBe(true);
});

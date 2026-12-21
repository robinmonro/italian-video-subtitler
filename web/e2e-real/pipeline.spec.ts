// Real-backend smoke (D2): login → name → upload a 10 s clip → processing → edit one line →
// export Both 9:16 → render → download. FastAPI + FAKE_PROVIDERS=1 + real ffmpeg.
import { expect, test } from '@playwright/test';

const CLIP = 'e2e-real/.media/clip10.mp4';
const PASSWORD = 'e2e-password'; // DEV_PASSWORD in playwright.real.config.ts

test('upload, edit, export Both 9:16 and download', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));

  // Login (sets the Secure `__Host-sid` cookie) and display name.
  await page.goto('/');
  await expect(page).toHaveURL(/#\/login$/);
  await page.getByLabel('Password').fill(PASSWORD);
  const [login] = await Promise.all([
    page.waitForResponse('**/api/login'),
    page.getByRole('button', { name: 'Continue' }).click(),
  ]);
  expect(login.status()).toBe(204);
  const cookies = await page.context().cookies();
  expect(cookies.find((c) => c.name === '__Host-sid')).toMatchObject({ secure: true, httpOnly: true });
  await expect(page).toHaveURL(/#\/name$/);
  await page.getByLabel('Display name').fill('Smoke');
  await page.getByRole('button', { name: 'Continue' }).click();
  await expect(page).toHaveURL(/#\/videos$/);

  // Upload → processing → editor (fake ASR + translation, real ffmpeg proxy/peaks).
  await page.locator('input[type=file]').setInputFiles(CLIP);
  await expect(page).toHaveURL(/#\/v\/[\w-]+\/processing$/, { timeout: 30_000 });
  const id = page.url().match(/#\/v\/([\w-]+)\/processing/)![1];
  await expect(page).toHaveURL(new RegExp(`#/v/${id}$`), { timeout: 90_000 });
  const rows = page.getByTestId('caption-list').locator('li');
  await expect(rows.first()).toBeVisible();

  // Edit one line and wait for the autosave PUT.
  await rows.first().getByRole('button').first().click();
  const it = page.getByLabel('Italian');
  await expect(it).toBeVisible();
  const edited = `${await it.inputValue()} modificato`;
  const [save] = await Promise.all([
    page.waitForResponse(
      (r) => r.request().method() === 'PUT' && r.url().endsWith(`/api/projects/${id}/captions`),
    ),
    it.fill(edited),
  ]);
  expect(save.status()).toBe(200);
  await expect(page.getByTestId('save-status')).toHaveAttribute('data-state', 'saved');

  // The edit is on the server.
  const doc = await page.evaluate(async (pid) => (await fetch(`/api/projects/${pid}/captions`)).json(), id);
  expect(JSON.stringify(doc)).toContain('modificato');

  // Export: Both (default) + 9:16.
  await page.getByRole('button', { name: 'Export', exact: true }).click();
  const sheet = page.getByTestId('export-sheet');
  await expect(sheet.getByRole('group', { name: 'Captions' }).getByRole('radio', { name: 'Both' })).toBeChecked();
  await sheet.getByText('More options').click();
  await sheet.getByLabel('Framing').selectOption('9:16');
  const [render] = await Promise.all([
    page.waitForResponse((r) => r.request().method() === 'POST' && r.url().endsWith(`/api/projects/${id}/renders`)),
    sheet.getByRole('button', { name: 'Render' }).click(),
  ]);
  expect(render.ok()).toBe(true);
  expect(render.request().postDataJSON()).toMatchObject({ export: { captions: 'both', aspect: '9:16' } });
  await expect(page).toHaveURL(new RegExp(`#/v/${id}/export/[\\w-]+$`));

  // Render done → Download.
  const download = page.getByTestId('download');
  await expect(download).toBeVisible({ timeout: 120_000 });
  const href = await download.getAttribute('href');
  expect(href).toMatch(/^\/api\/renders\/[\w-]+\/download$/);
  // Fetch in the page so the browser's own `__Host-sid` cookie is used.
  const res = await page.evaluate(async (url) => {
    const r = await fetch(url);
    return { status: r.status, type: r.headers.get('content-type'), size: (await r.arrayBuffer()).byteLength };
  }, href!);
  expect(res.status).toBe(200);
  expect(res.type).toBe('video/mp4');
  expect(res.size).toBeGreaterThan(0);

  expect(errors).toEqual([]);
});

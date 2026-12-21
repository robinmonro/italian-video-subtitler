import { expect, test, type Page } from '@playwright/test';

type Win = { __csp: string[] };

/** Record CSP violations and console errors for the whole page lifetime. */
async function watchErrors(page: Page) {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(`pageerror: ${e.message}`));
  page.on('console', (m) => {
    // Expected 401s (wrong password, signed-out API calls) are logged as resource errors.
    if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push(m.text());
  });
  await page.addInitScript(() => {
    const w = window as unknown as Win;
    w.__csp = [];
    document.addEventListener('securitypolicyviolation', (e) =>
      w.__csp.push(`${e.violatedDirective} ${e.blockedURI}`),
    );
  });
  return {
    errors,
    csp: () => page.evaluate(() => (window as unknown as Win).__csp),
  };
}

/** Interactive elements that are visible but shorter than 44 px. */
function smallTargets(page: Page) {
  return page.evaluate(() => {
    const sel =
      'a[href], button, input:not([type=hidden]), select, textarea, summary, [role=button], label.btn';
    const out: string[] = [];
    for (const el of document.querySelectorAll<HTMLElement>(sel)) {
      const r = el.getBoundingClientRect();
      if (r.width <= 1 || r.height <= 1 || getComputedStyle(el).visibility === 'hidden') continue;
      if (r.height < 44) out.push(`${el.outerHTML.slice(0, 80)} (${r.height}px)`);
    }
    return out;
  });
}

async function submitPassword(page: Page, password: string) {
  await page.getByLabel('Password').fill(password);
  await Promise.all([
    page.waitForResponse('**/api/login'),
    page.getByRole('button', { name: 'Continue' }).click(),
  ]);
}

async function signIn(page: Page, name = 'Yuki') {
  await page.goto('/');
  await expect(page).toHaveURL(/#\/login$/);
  await submitPassword(page, 'test');
  await expect(page).toHaveURL(/#\/name$/);
  await page.getByLabel('Display name').fill(name);
  await page.getByRole('button', { name: 'Continue' }).click();
  await expect(page).toHaveURL(/#\/videos$/);
}

const menu = (page: Page) => page.locator('header summary');

test('wrong password shows an error', async ({ page }) => {
  await page.goto('/');
  await expect(page).toHaveURL(/#\/login$/);
  await submitPassword(page, 'nope');
  await expect(page.getByRole('alert')).toHaveText(/Wrong password/);
  await expect(page).toHaveURL(/#\/login$/);
  await expect(page.getByLabel('Password')).toHaveValue('');
});

test('too many attempts shows the rate-limit message', async ({ page }) => {
  await page.goto('/');
  for (let i = 0; i < 5; i++) await submitPassword(page, `wrong${i}`);
  await submitPassword(page, 'test');
  await expect(page.getByRole('alert')).toHaveText(/Too many attempts/);
  await expect(page).toHaveURL(/#\/login$/);
});

test('right password → name → videos; name persists across reload', async ({ page }) => {
  await signIn(page, 'Yuki');
  await expect(page.getByRole('heading', { name: 'My videos' })).toBeVisible();
  await expect(menu(page)).toContainText('Yuki');

  await page.reload();
  await expect(page).toHaveURL(/#\/videos$/);
  await expect(menu(page)).toContainText('Yuki');
  expect(await page.evaluate(() => localStorage.getItem('subtitler.name'))).toBe('Yuki');
});

test('logout, then login again skips the name screen', async ({ page }) => {
  await signIn(page, 'Marco');
  await menu(page).click();
  await page.getByRole('button', { name: 'Log out' }).click();
  await expect(page).toHaveURL(/#\/login$/);
  await expect(page.getByTestId('cost-pill')).toHaveCount(0);

  await submitPassword(page, 'test');
  await expect(page).toHaveURL(/#\/videos$/);
  await expect(menu(page)).toContainText('Marco');
});

test('signed-out deep link returns to the requested page after sign-in', async ({ page }) => {
  await page.goto('/#/v/abc123');
  await expect(page).toHaveURL(/#\/login$/);
  await submitPassword(page, 'test');
  await page.getByLabel('Display name').fill('Yuki');
  await page.getByRole('button', { name: 'Continue' }).click();
  await expect(page).toHaveURL(/#\/v\/abc123$/);
});

for (const [pct, level, text] of [
  [15, 'ok', 'A$8 · 15%'],
  [80, 'warn', 'A$40 · 80%'],
  [100, 'over', 'A$50 · 100%'],
] as const) {
  test(`cost pill at ${pct}% is ${level}`, async ({ page }) => {
    await page.route('**/api/costs', (route) =>
      route.continue({ url: `${route.request().url()}?pct=${pct}` }),
    );
    await signIn(page);
    const pill = page.getByTestId('cost-pill');
    await expect(pill).toHaveAttribute('data-level', level);
    await expect(pill).toContainText(text);
  });
}

test('zero CSP violations, CSP header served, all targets ≥ 44 px', async ({ page }) => {
  const watch = await watchErrors(page);
  const res = await page.goto('/');
  expect(res?.headers()['content-security-policy']).toContain("script-src 'self'");

  await expect(page).toHaveURL(/#\/login$/);
  expect(await smallTargets(page)).toEqual([]);
  await submitPassword(page, 'nope');
  await expect(page.getByRole('alert')).toBeVisible();
  await submitPassword(page, 'test');

  await expect(page).toHaveURL(/#\/name$/);
  expect(await smallTargets(page)).toEqual([]);
  await page.getByLabel('Display name').fill('Yuki');
  await page.getByRole('button', { name: 'Continue' }).click();

  await expect(page).toHaveURL(/#\/videos$/);
  await expect(page.getByTestId('cost-pill')).toContainText('%');
  await menu(page).click();
  await expect(page.getByRole('button', { name: 'Log out' })).toBeVisible();
  expect(await smallTargets(page)).toEqual([]);

  expect(await watch.csp()).toEqual([]);
  expect(watch.errors).toEqual([]);
});

test('mock rejects non-GET requests without X-Req', async ({ request }) => {
  const res = await request.post('/api/login', { data: { password: 'test' } });
  expect(res.status()).toBe(403);
});

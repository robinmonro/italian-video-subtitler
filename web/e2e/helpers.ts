import { expect, type Page } from '@playwright/test';

type Win = { __csp: string[] };

/** Record CSP violations and page errors for the whole page lifetime. */
export async function watchErrors(page: Page) {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(`pageerror: ${e.message}`));
  page.on('console', (m) => {
    if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push(m.text());
  });
  await page.addInitScript(() => {
    const w = window as unknown as Win;
    w.__csp = [];
    document.addEventListener('securitypolicyviolation', (e) =>
      w.__csp.push(`${e.violatedDirective} ${e.blockedURI}`),
    );
  });
  return { errors, csp: () => page.evaluate(() => (window as unknown as Win).__csp) };
}

/** Interactive elements that are visible but shorter than 44 px. */
export function smallTargets(page: Page) {
  return page.evaluate(() => {
    const sel =
      'a[href], button, input:not([type=hidden]), select, textarea, summary, [role=button], label.btn';
    const out: string[] = [];
    for (const el of document.querySelectorAll<HTMLElement>(sel)) {
      // checkVisibility(): also skips content of a closed <details> (Chromium keeps it laid out
      // under content-visibility: hidden, frozen mid press-scale transition).
      if (!el.checkVisibility()) continue;
      const r = el.getBoundingClientRect();
      if (r.width <= 1 || r.height <= 1 || getComputedStyle(el).visibility === 'hidden') continue;
      if (r.height < 44) out.push(`${el.outerHTML.slice(0, 80)} (${r.height}px)`);
    }
    return out;
  });
}

/** Sign in through the UI (password, then display name) and land on My videos. */
export async function signIn(page: Page, name = 'Yuki') {
  await page.goto('/');
  await expect(page).toHaveURL(/#\/login$/);
  await page.getByLabel('Password').fill('test');
  await Promise.all([
    page.waitForResponse('**/api/login'),
    page.getByRole('button', { name: 'Continue' }).click(),
  ]);
  await expect(page).toHaveURL(/#\/name$/);
  await page.getByLabel('Display name').fill(name);
  await page.getByRole('button', { name: 'Continue' }).click();
  await expect(page).toHaveURL(/#\/videos$/);
}

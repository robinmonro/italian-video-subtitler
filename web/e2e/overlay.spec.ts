// Pixel test: the DOM caption overlay vs subtitler_core.Renderer (the burn).
// References: tests/gen_overlay_reference.py → e2e/fixtures/overlay-<block>.png (burned at
// 1080x1920, the mock proxy's burn size, over rgb(128,128,128), shrunk to 360x640). The overlay
// is shot at 360x640 CSS px, DPR 1, over the same colour and compared in-page with canvas
// getImageData (no PNG library needed).
import { expect, test } from '@playwright/test';
import { openEditor } from './editor-helpers.ts';

const W = 360;
const H = 640;
/** A pixel "differs" when any channel is off by more than this (of 255). */
const TOLERANCE = 32;
/** Budget: at most 2% of the frame's pixels differ, for every sample. */
const MAX_DIFF = 0.02;

test.use({ viewport: { width: 420, height: 1000 }, deviceScaleFactor: 1 });

const CASES = [
  ['b0001', 1.5, 'plain, speaker A'],
  ['b0002', 4.0, 'speaker B'],
  ['b0003', 7.0, 'corrections'],
] as const;

test('caption overlay matches the burn (subtitler_core.Renderer)', async ({ page }, info) => {
  await page.route('**/__ref/*.png', (route) =>
    route.fulfill({
      path: `${info.project.testDir}/fixtures/overlay-${new URL(route.request().url()).pathname.slice(7)}`,
      contentType: 'image/png',
    }),
  );
  await openEditor(page);
  const pcts: number[] = [];
  for (const [id, t, what] of CASES) {
    const overlay = page.getByTestId('caption-overlay');

    // Picture exactly 360x640 at DPR 1; hide the frame so only the caption is compared.
    await page.evaluate(
      ({ w, h }) => {
        const v = document.querySelector('video')!;
        Object.assign(v.style, { width: `${w}px`, height: `${h}px`, maxHeight: 'none', visibility: 'hidden' });
        const pane = document.querySelector<HTMLElement>('[data-testid=video-pane]')!;
        Object.assign(pane.style, { borderRadius: '0', width: `${w}px`, background: 'rgb(128, 128, 128)' });
      },
      { w: W, h: H },
    );
    await page.evaluate((s) => (document.querySelector('video')!.currentTime = s), t);
    await expect(overlay).toHaveAttribute('data-block', id);
    await page.waitForFunction(
      ({ w, h }) => {
        const o = document.querySelector<HTMLElement>('[data-testid=caption-overlay]')!;
        return o.style.width === `${w}px` && o.style.height === `${h}px` && o.style.left === '0px';
      },
      { w: W, h: H },
    );
    // Caption-list follow mode scrolls the page; Chromium element shots of a sticky element
    // then clip under the header. Shoot from the top.
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));

    const shot = await page.getByTestId('video-stage').screenshot({ animations: 'disabled', caret: 'hide' });
    const res = await page.evaluate(
      async ({ id, shot, w, h, tol }) => {
        const load = (src: string) =>
          new Promise<HTMLImageElement>((ok, bad) => {
            const i = new Image();
            i.onload = () => ok(i);
            i.onerror = () => bad(new Error(`load ${src.slice(0, 40)}`));
            i.src = src;
          });
        const [a, b] = await Promise.all([load(`data:image/png;base64,${shot}`), load(`/__ref/${id}.png`)]);
        const pixels = (img: HTMLImageElement) => {
          const c = document.createElement('canvas');
          c.width = w;
          c.height = h;
          const x = c.getContext('2d')!;
          x.drawImage(img, 0, 0);
          return x.getImageData(0, 0, w, h).data;
        };
        const pa = pixels(a);
        const pb = pixels(b);
        const out = document.createElement('canvas');
        out.width = w;
        out.height = h;
        const ox = out.getContext('2d')!;
        const diff = ox.createImageData(w, h);
        let n = 0;
        let ink = 0;
        for (let i = 0; i < pa.length; i += 4) {
          const d = Math.max(
            Math.abs(pa[i] - pb[i]),
            Math.abs(pa[i + 1] - pb[i + 1]),
            Math.abs(pa[i + 2] - pb[i + 2]),
          );
          const isInk = Math.max(Math.abs(pb[i] - 128), Math.abs(pb[i + 1] - 128), Math.abs(pb[i + 2] - 128)) > tol;
          if (isInk) ink++;
          const g = (pb[i] + pb[i + 1] + pb[i + 2]) / 12;
          if (d > tol) {
            n++;
            diff.data.set([255, 0, 0, 255], i);
          } else diff.data.set([g, g, g, 255], i);
        }
        ox.putImageData(diff, 0, 0);
        return { shotSize: [a.naturalWidth, a.naturalHeight], n, ink, png: out.toDataURL('image/png') };
      },
      { id, shot: shot.toString('base64'), w: W, h: H, tol: TOLERANCE },
    );

    const pct = res.n / (W * H);
    const msg = `${id}: ${res.n} px differ (${(pct * 100).toFixed(2)}% of frame; ${((res.n / res.ink) * 100).toFixed(1)}% of ${res.ink} caption px)`;
    console.log(`[overlay] ${info.project.name} ${what} ${msg}`);
    await info.attach(`shot-${id}.png`, { body: shot, contentType: 'image/png' });
    await info.attach(`diffmap-${id}.txt`, { body: res.png, contentType: 'text/plain' });
    expect(res.shotSize).toEqual([W, H]);
    expect.soft(pct, msg).toBeLessThanOrEqual(MAX_DIFF);
    pcts.push(pct);
  }
  const mean = pcts.reduce((a, b) => a + b, 0) / pcts.length;
  console.log(`[overlay] ${info.project.name} mean ${(mean * 100).toFixed(2)}%`);
});

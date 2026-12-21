import { defineConfig, devices } from '@playwright/test';

// E2E runs against the production bundle (`vite build` + `vite preview`) with the mock API,
// so the real CSP header applies. Vite's dev server injects <style> tags, which a strict
// `style-src 'self'` would block, so dev mode is not used here.
declare const process: { env: Record<string, string | undefined> }; // no @types/node
const PORT = Number(process.env.PW_PORT ?? 4179); // PW_PORT lets parallel runs coexist
const BASE = `http://127.0.0.1:${PORT}`;

export default defineConfig({
  testDir: './e2e',
  globalSetup: './e2e/global-setup.mjs', // ffmpeg → e2e/.media/ (synthetic test videos)
  outputDir: './test-results',
  fullyParallel: true,
  retries: 0,
  reporter: [['list'], ['html', { outputFolder: 'playwright-report', open: 'never' }]],
  use: {
    baseURL: BASE,
    trace: 'retain-on-failure',
  },
  projects: [
    { name: 'iphone', use: { ...devices['iPhone 13'] }, testIgnore: /shortcuts\.spec\.ts/ }, // WebKit
    { name: 'pixel', use: { ...devices['Pixel 7'], launchOptions: { args: ['--mute-audio'] } }, testIgnore: /shortcuts\.spec\.ts/ }, // Chromium
    // F14: keyboard shortcuts and the two-column layout, plus axe at desktop width.
    { name: 'desktop', use: { ...devices['Desktop Chrome'], launchOptions: { args: ['--mute-audio'] } }, testMatch: /(shortcuts|a11y)\.spec\.ts/ },
  ],
  webServer: {
    command: `npx vite build && npx vite preview --host 127.0.0.1 --port ${PORT} --strictPort`,
    env: { MOCK_API: '1' },
    url: `${BASE}/`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
});

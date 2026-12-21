import { defineConfig, devices } from '@playwright/test';

// `npm run shots`: screenshots of every screen against the production bundle + mock API, for the
// visual review loop in docs/FRONTEND_GUIDE.md. Separate from the E2E suite (not run in CI).
declare const process: { env: Record<string, string | undefined> }; // no @types/node
const PORT = Number(process.env.PW_PORT ?? 4191);
const BASE = `http://127.0.0.1:${PORT}`;

export default defineConfig({
  testDir: './e2e-shots',
  globalSetup: './e2e/global-setup.mjs', // ffmpeg → e2e/.media/ (synthetic test videos)
  outputDir: './test-results-shots',
  fullyParallel: true,
  retries: 0,
  reporter: 'list',
  use: { baseURL: BASE },
  projects: [
    { name: 'iphone', use: { ...devices['iPhone 13'] } }, // WebKit, 390×664
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } } },
  ],
  webServer: {
    command: `npx vite build && npx vite preview --host 127.0.0.1 --port ${PORT} --strictPort`,
    env: { MOCK_API: '1' },
    url: `${BASE}/`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
});

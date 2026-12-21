import { defineConfig, devices } from '@playwright/test';

// Real-backend smoke E2E (D2): the FastAPI app with FAKE_PROVIDERS=1 (scripts/dev_server.sh:
// offline ASR/translation stand-ins, real ffmpeg) serving the freshly built web/dist.
//   npm run test:e2e-real
// The session cookie is `__Host-sid` (Secure). Chromium treats http://localhost as a secure
// context and keeps Secure cookies there; WebKit does not, so this runs on Chromium only and
// on `localhost` (not 127.0.0.1). The production cookie is unchanged.
const PORT = 8765;
const BASE = `http://localhost:${PORT}`;

export default defineConfig({
  testDir: './e2e-real',
  globalSetup: './e2e-real/global-setup.mjs', // ffmpeg → e2e-real/.media/clip10.mp4
  outputDir: './test-results-real',
  retries: 0,
  workers: 1,
  timeout: 180_000,
  reporter: [['list'], ['html', { outputFolder: 'playwright-report-real', open: 'never' }]],
  use: {
    baseURL: BASE,
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'e2e-real', use: { ...devices['Pixel 7'], launchOptions: { args: ['--mute-audio'] } } }], // Chromium, muted
  webServer: {
    command: 'npx vite build && sh ../scripts/dev_server.sh',
    env: { PORT: String(PORT), HOST: '127.0.0.1', DEV_PASSWORD: 'e2e-password' },
    url: `http://127.0.0.1:${PORT}/healthz`,
    reuseExistingServer: false,
    timeout: 180_000,
    stdout: 'pipe',
  },
});

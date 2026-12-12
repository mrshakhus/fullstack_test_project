import { defineConfig } from '@playwright/test';

const host = '127.0.0.1';
const port = 4175;
const baseURL = `http://${host}:${port}`;

export default defineConfig({
  testDir: './tests/browser',
  outputDir: './test-results/browser-local',
  use: {
    baseURL,
    serviceWorkers: 'block',
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { browserName: 'chromium' } }],
  webServer: {
    command: `vite --config vite.browser.config.ts --host ${host} --port ${port} --strictPort`,
    url: baseURL,
    reuseExistingServer: false,
  },
});

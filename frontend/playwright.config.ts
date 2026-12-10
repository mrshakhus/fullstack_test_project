import { defineConfig } from '@playwright/test';

const host = '127.0.0.1';
const port = 4175;
const baseURL = `http://${host}:${port}`;

export default defineConfig({
  testDir: './tests/browser',
  use: {
    baseURL,
    serviceWorkers: 'block',
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { browserName: 'chromium' } }],
  webServer: {
    command: `vite --config vite.browser.config.ts --host ${host} --port ${port} --strictPort`,
    url: baseURL,
    reuseExistingServer: false,
  },
});

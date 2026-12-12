import { env } from 'node:process';
import { defineConfig } from '@playwright/test';
import browserConfig from './playwright.config';

if (env.API_PROXY_TARGET !== 'http://api:8000') {
  throw new Error('Для E2E используй изолированный стек: python3 frontend/scripts/run_playwright.py e2e');
}

export default defineConfig({
  ...browserConfig,
  testDir: './tests/e2e',
  outputDir: './test-results/e2e-local',
  webServer: {
    command: 'vite --host 127.0.0.1 --port 4175 --strictPort',
    url: 'http://127.0.0.1:4175',
    reuseExistingServer: false,
  },
});

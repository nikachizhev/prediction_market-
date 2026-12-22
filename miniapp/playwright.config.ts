import { defineConfig } from '@playwright/test';

// Interface density budgets: the built app (vite preview of dist/) on a phone screen,
// API answers replayed from e2e/fixtures. See docs/development.md, «Плотность интерфейса».
const port = process.env.BROWSER_COVERAGE === '1' ? 4178 : 4173;

export default defineConfig({
  testDir: './e2e',
  outputDir: './test-results/output',
  // One worker: the budget file is rewritten test by test with UI_BUDGET_UPDATE=1.
  workers: 1,
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [['list'], ['junit', { outputFile: 'test-results/junit.xml' }]] : 'list',
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    browserName: 'chromium',
    // A typical phone in Telegram: iPhone 12–15 width.
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
    colorScheme: 'dark',
    locale: 'ru-RU',
    timezoneId: 'Europe/Moscow',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  webServer: {
    command: `npx vite preview --host 127.0.0.1 --port ${port} --strictPort`,
    url: `http://127.0.0.1:${port}/app/`,
    reuseExistingServer: !process.env.CI,
  },
});

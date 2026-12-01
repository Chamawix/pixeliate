import { defineConfig } from '@playwright/test';

// UX-audit configuration: same real-app harness as playwright.config.ts,
// but the specs live in ./ux and are allowed much more time (the walkthrough
// opens every menu, every AI sub-tab and imports a 128-frame sprite sheet).

export default defineConfig({
  testDir: './ux',
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: 1,
  reporter: 'list',
  timeout: 300_000,
  use: {
    browserName: 'chromium',
    // WebView2 must run headed on Windows; headless is not supported.
    headless: false,
    viewport: { width: 1280, height: 900 },
    trace: 'off',
    screenshot: 'only-on-failure',
    video: 'off',
  },
  globalSetup: './globalSetup.ts',
  globalTeardown: './globalTeardown.ts',
});

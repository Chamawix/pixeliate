import { defineConfig } from '@playwright/test';

// Usage scenarios: the four profiles of the product plan, played on the real
// app. Same harness as the regression suite (real binary, CDP, fake GPU jobs),
// but the specs live in ./scenarios and are allowed much more time.

export default defineConfig({
  testDir: './scenarios',
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: 0,
  workers: 1,
  reporter: 'list',
  timeout: 300_000,
  use: {
    browserName: 'chromium',
    // WebView2 must run headed on Windows; headless is not supported.
    headless: false,
    viewport: { width: 1280, height: 800 },
    // A click that cannot happen must fail fast: the step is then recorded
    // as a failure instead of hanging until the end of the test.
    actionTimeout: 20_000,
    trace: 'off',
    screenshot: 'only-on-failure',
    video: 'off',
  },
  globalSetup: './globalSetup.ts',
  globalTeardown: './globalTeardown.ts',
});

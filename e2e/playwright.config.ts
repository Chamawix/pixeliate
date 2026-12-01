import { defineConfig } from '@playwright/test';

// Pixeliate E2E test configuration.
// Tests connect directly to the running Tauri/WebView2 app via the Chrome
// DevTools Protocol (CDP). The app is launched in globalSetup with
// --remote-debugging-port=9222 so Playwright can attach to the real UI.

export default defineConfig({
  testDir: './tests',
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: 1,
  reporter: 'list',
  timeout: 120_000,
  use: {
    browserName: 'chromium',
    // WebView2 must run headed on Windows; headless is not supported.
    headless: false,
    viewport: { width: 1280, height: 900 },
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
  },
  globalSetup: './globalSetup.ts',
  globalTeardown: './globalTeardown.ts',
});

import { defineConfig } from '@playwright/test';

// The legacy torch sidecar tests only: real generation on the GPU. `npm run test:e2e:legacy`.
export default defineConfig({
  testDir: './tests',
  testMatch: ['**/seamless-tile.spec.ts'],
  fullyParallel: false,
  workers: 1,
  reporter: 'list',
  timeout: 300_000,
  use: { browserName: 'chromium', headless: false, viewport: { width: 1280, height: 900 } },
  globalSetup: './globalSetup.ts',
  globalTeardown: './globalTeardown.ts',
});

import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject } from '../helpers';

// E2E regression tests for zoom controls.

test.describe('Zoom', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });

  test('zoom in increases PIXEL_SIZE and canvas display size', async ({ tauriPage: page }) => {
    const initial = await page.evaluate(() => (window as any).__PIXEL_SIZE__);
    const initialBox = await page.locator('#pixel-canvas').boundingBox();

    await page.locator('#btn-zoom-in').click();

    const after = await page.evaluate(() => (window as any).__PIXEL_SIZE__);
    expect(after).toBe(initial + 1);

    const afterBox = await page.locator('#pixel-canvas').boundingBox();
    expect(afterBox!.width).toBeGreaterThan(initialBox!.width);
  });

  test('zoom out decreases PIXEL_SIZE (minimum 1)', async ({ tauriPage: page }) => {
    // Zoom out several times
    for (let i = 0; i < 5; i++) {
      await page.locator('#btn-zoom-out').click();
    }

    const after = await page.evaluate(() => (window as any).__PIXEL_SIZE__);
    expect(after).toBeGreaterThanOrEqual(1);
  });

  test('canvas info label updates with zoom level', async ({ tauriPage: page }) => {
    await page.locator('#btn-zoom-in').click();
    await page.locator('#btn-zoom-in').click();

    const info = await page.locator('#canvas-info').textContent();
    const pixelSize = await page.evaluate(() => (window as any).__PIXEL_SIZE__);
    expect(info).toContain(`${pixelSize}x`);
  });

  test('zoom fit sets PIXEL_SIZE to a reasonable value', async ({ tauriPage: page }) => {
    // First zoom in a lot to change the state
    for (let i = 0; i < 10; i++) {
      await page.locator('#btn-zoom-in').click();
    }

    await page.locator('#btn-zoom-fit').click();

    const after = await page.evaluate(() => (window as any).__PIXEL_SIZE__);
    expect(after).toBeGreaterThanOrEqual(1);
    expect(after).toBeLessThanOrEqual(32);
  });
});

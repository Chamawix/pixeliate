import { test } from '../fixtures';
import { expect } from '@playwright/test';
import {
  waitForAppReady,
  drawPixel,
  resetProject,
} from '../helpers';

// E2E tests for seamless tile 2×2/3×3 preview.
// Core behavior: a toggle button shows the active layer tiled in a grid
// so the user can visually verify seamlessness.

test.describe('Tile Preview', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });

  test('tile preview button exists and toggles preview on/off', async ({ tauriPage: page }) => {
    // Button should exist
    const btn = page.locator('#btn-tile-preview');
    await btn.waitFor({ state: 'visible' });

    // Initially off — no tile preview canvas visible
    const preview = page.locator('#tile-preview-canvas');
    await expect(preview).not.toBeVisible();

    // Click to enable
    await btn.click();
    await expect(preview).toBeVisible();

    // Click again to disable
    await btn.click();
    await expect(preview).not.toBeVisible();
  });

  test('tile preview canvas is 3× the main canvas dimensions', async ({ tauriPage: page }) => {
    // Enable tile preview
    await page.locator('#btn-tile-preview').click();

    // Check the preview canvas dimensions
    const dims = await page.evaluate(() => {
      const tc = document.getElementById('tile-preview-canvas') as HTMLCanvasElement;
      const pc = document.getElementById('pixel-canvas') as HTMLCanvasElement;
      return {
        tileW: tc?.width,
        tileH: tc?.height,
        mainW: pc?.width,
        mainH: pc?.height,
      };
    });

    // Tile preview should be 3× the main canvas
    expect(dims.tileW).toBe(dims.mainW * 3);
    expect(dims.tileH).toBe(dims.mainH * 3);
  });

  test('tile preview shows tiled pattern when pixels are drawn', async ({ tauriPage: page }) => {
    // Draw a distinctive pixel at corner
    await drawPixel(page, 0, 0, '#ff0000');

    // Enable tile preview
    await page.locator('#btn-tile-preview').click();

    // Give it a frame to render
    await page.waitForTimeout(100);

    // The tile preview canvas should have non-transparent pixels
    const hasPixels = await page.evaluate(() => {
      const tc = document.getElementById('tile-preview-canvas') as HTMLCanvasElement;
      const ctx = tc.getContext('2d')!;
      const img = ctx.getImageData(0, 0, tc.width, tc.height);
      for (let i = 3; i < img.data.length; i += 4) {
        if (img.data[i] > 0) return true;
      }
      return false;
    });

    expect(hasPixels).toBe(true);
  });
});

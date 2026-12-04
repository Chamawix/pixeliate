import { test } from '../fixtures';
import { expect } from '@playwright/test';
import {
  waitForAppReady,
  resetProject,
  aiGenerate,
} from '../helpers';

// E2E tests for seamless tile generation. LEGACY torch sidecar: real generation on the GPU (a few minutes), so
// locally the card must be free; `npm run test:e2e:legacy` runs only this file.
//
// The seamless tile feature has two parts:
// 1. Circular padding during SD generation (helps the model produce tileable output)
// 2. Post-process offset + feather-blend (_make_seamless) that GUARANTEES
//    edge matching by mathematically wrapping the image
//
// Tests use LCM-LoRA with 4 steps for coherent images (1-step is pure noise
// where the offset technique can't produce matching edges).

test.describe('Seamless Tile Generation', () => {
  test.setTimeout(300_000); // 5 min — first gen may be slow due to CUDA warm-up

  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
    // Clear tile checkbox before each test
    await page.evaluate(() => {
      const cb = document.getElementById('tile-checkbox') as HTMLInputElement;
      if (cb) cb.checked = false;
    });
  });

  test('tile=true produces image with matching horizontal edges', async ({ tauriPage: page }) => {
    // Generate with tile checkbox ON, using LCM for coherent 4-step generation
    await page.evaluate(() => {
      (document.getElementById('tile-checkbox') as HTMLInputElement).checked = true;
    });
    const result = await aiGenerate(page, 'pixel art grass texture', 4, true);
    expect(result.ok).toBe(true);

    // Read all pixels from the active layer
    const pixels = await page.evaluate(() => {
      const px = [];
      for (let y = 0; y < 64; y++) {
        for (let x = 0; x < 64; x++) {
          px.push((window as any).__getPixel__(x, y));
        }
      }
      return px;
    });

    // Check horizontal seam: left column should be close to right column
    let mismatches = 0;
    const tolerance = 30;
    for (let y = 0; y < 64; y++) {
      const left = pixels[y * 64 + 0];
      const right = pixels[y * 64 + 63];
      if (left.a !== right.a) mismatches++;
      else if (Math.abs(left.r - right.r) > tolerance ||
               Math.abs(left.g - right.g) > tolerance ||
               Math.abs(left.b - right.b) > tolerance) {
        mismatches++;
      }
    }

    // At least 80% of rows should have matching edges
    const matchRate = (64 - mismatches) / 64;
    expect(matchRate).toBeGreaterThanOrEqual(0.8);
  });

  test('tile=true produces image with matching vertical edges', async ({ tauriPage: page }) => {
    await page.evaluate(() => {
      (document.getElementById('tile-checkbox') as HTMLInputElement).checked = true;
    });
    const result = await aiGenerate(page, 'pixel art stone wall texture', 4, true);
    expect(result.ok).toBe(true);

    const pixels = await page.evaluate(() => {
      const px = [];
      for (let y = 0; y < 64; y++) {
        for (let x = 0; x < 64; x++) {
          px.push((window as any).__getPixel__(x, y));
        }
      }
      return px;
    });

    // Check vertical seam: top row should match bottom row
    let mismatches = 0;
    const tolerance = 30;
    for (let x = 0; x < 64; x++) {
      const top = pixels[0 * 64 + x];
      const bottom = pixels[63 * 64 + x];
      if (top.a !== bottom.a) mismatches++;
      else if (Math.abs(top.r - bottom.r) > tolerance ||
               Math.abs(top.g - bottom.g) > tolerance ||
               Math.abs(top.b - bottom.b) > tolerance) {
        mismatches++;
      }
    }

    const matchRate = (64 - mismatches) / 64;
    expect(matchRate).toBeGreaterThanOrEqual(0.8);
  });

  test('tile=true result has non-transparent pixels', async ({ tauriPage: page }) => {
    await page.evaluate(() => {
      (document.getElementById('tile-checkbox') as HTMLInputElement).checked = true;
    });
    const result = await aiGenerate(page, 'pixel art water texture', 4, true);
    expect(result.ok).toBe(true);

    const hasContent = await page.evaluate(() => {
      for (let y = 0; y < 64; y++) {
        for (let x = 0; x < 64; x++) {
          if ((window as any).__getPixel__(x, y).a > 0) return true;
        }
      }
      return false;
    });
    expect(hasContent).toBe(true);
  });
});

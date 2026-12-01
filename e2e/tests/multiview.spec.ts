import { test } from '../fixtures';
import { expect } from '@playwright/test';
import {
  waitForAppReady,
  resetProject,
  getFrameState,
  getPixelAtFrame,
} from '../helpers';

// E2E tests for AI Multiview generation.
//
// Multiview generates multiple character views (front, side, back, etc.)
// and creates one new frame per view. The existing spritesheet export
// handles multi-frame output.
//
// Tests use LCM-LoRA with 4 steps for coherent images.

// Skipped: window.__AI__.multiview does not exist in src/main.js any more, so these calls throw. Kept for reference.
test.describe.skip('AI Multiview', () => {
  test.setTimeout(300_000);

  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });

  test('multiview generates 4 views as 4 new frames', async ({ tauriPage: page }) => {
    // Initially: 1 frame
    const before = await getFrameState(page);
    expect(before.frameCount).toBe(1);

    // Run multiview with 4 views (front, back, left, right)
    const result = await page.evaluate(async () => {
      return await (window as any).__AI__.multiview('pixel art knight character', 4, true);
    });

    expect(result.ok).toBe(true);
    expect(result.frameCount).toBe(5); // 1 original + 4 new frames
  });

  test('multiview frames have non-transparent pixels', async ({ tauriPage: page }) => {
    const result = await page.evaluate(async () => {
      return await (window as any).__AI__.multiview('pixel art warrior', 4, true);
    });

    expect(result.ok).toBe(true);

    // Check each generated frame has content
    // Frames are appended after the original (indices 1..4)
    for (let f = 1; f <= 4; f++) {
      const hasContent = await page.evaluate(({ f }) => {
        for (let y = 0; y < 64; y++) {
          for (let x = 0; x < 64; x++) {
            if ((window as any).__FRAME_STATE__.getPixelAtFrame(x, y, f).a > 0) return true;
          }
        }
        return false;
      }, { f });
      expect(hasContent).toBe(true);
    }
  });

  test('multiview frames are different from each other', async ({ tauriPage: page }) => {
    const result = await page.evaluate(async () => {
      return await (window as any).__AI__.multiview('pixel art wizard', 4, true);
    });

    expect(result.ok).toBe(true);

    // Compare frame 1 (front) and frame 2 (back) — they should differ
    // because they use different view prompt modifiers
    const frame1Pixel = await getPixelAtFrame(page, 32, 32, 1);
    const frame2Pixel = await getPixelAtFrame(page, 32, 32, 2);

    // At least one channel should differ significantly
    const diff = Math.abs(frame1Pixel.r - frame2Pixel.r) +
                 Math.abs(frame1Pixel.g - frame2Pixel.g) +
                 Math.abs(frame1Pixel.b - frame2Pixel.b);
    expect(diff).toBeGreaterThan(10);
  });
});

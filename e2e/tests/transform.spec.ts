import { test } from '../fixtures';
import { expect } from '@playwright/test';
import {
  waitForAppReady,
  drawPixel,
  getPixel,
  transform,
  resetProject,
} from '../helpers';

// E2E regression tests for transform operations (flip, rotate, shift).

test.describe('Transform', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });

  test('flip horizontal mirrors pixels left-to-right', async ({ tauriPage: page }) => {
    // Draw a pixel at (10, 20) — after flip it should move to (53, 20)
    await drawPixel(page, 10, 20, '#ff0000');

    await transform(page, 'flipH');

    const flipped = await getPixel(page, 53, 20);
    expect(flipped.r).toBe(255);
    expect(flipped.a).toBe(255);

    // Original position should now be empty
    const original = await getPixel(page, 10, 20);
    expect(original.a).toBe(0);
  });

  test('flip vertical mirrors pixels top-to-bottom', async ({ tauriPage: page }) => {
    await drawPixel(page, 20, 10, '#00ff00');

    await transform(page, 'flipV');

    const flipped = await getPixel(page, 20, 53);
    expect(flipped.g).toBe(255);
    expect(flipped.a).toBe(255);

    const original = await getPixel(page, 20, 10);
    expect(original.a).toBe(0);
  });

  test('flip horizontal then flip again restores original', async ({ tauriPage: page }) => {
    await drawPixel(page, 15, 25, '#0000ff');

    await transform(page, 'flipH');
    await transform(page, 'flipH');

    const restored = await getPixel(page, 15, 25);
    expect(restored.b).toBe(255);
    expect(restored.a).toBe(255);
  });

  test('rotate 90° CW moves pixels correctly on a square canvas', async ({ tauriPage: page }) => {
    // 64x64 is square: (x, y) -> (CANVAS_W-1-y... actually rotate90CW:
    // new[x][y] = old[y][W-1-x]  i.e. dest (newX, newY) = (oldY, W-1-oldX)
    // A pixel at (10, 5) should end up at (5, 53).
    await drawPixel(page, 10, 5, '#ff00ff');

    await transform(page, 'rotate');

    // After 90° CW: (x,y) -> (y, H-1-x) = (5, 53) for 64-high canvas
    const rotated = await getPixel(page, 5, 53);
    expect(rotated.r).toBe(255);
    expect(rotated.b).toBe(255);
    expect(rotated.a).toBe(255);
    const original = await getPixel(page, 10, 5);
    expect(original.a).toBe(0);
  });

  test('rotate 4 times returns to original position', async ({ tauriPage: page }) => {
    await drawPixel(page, 20, 30, '#ffff00');

    for (let i = 0; i < 4; i++) {
      await transform(page, 'rotate');
    }

    const restored = await getPixel(page, 20, 30);
    expect(restored.r).toBe(255);
    expect(restored.g).toBe(255);
    expect(restored.a).toBe(255);
  });

  test('shift content moves pixels by (dx, dy)', async ({ tauriPage: page }) => {
    await drawPixel(page, 10, 10, '#ff0000');

    await transform(page, 'shift', 5, 0, false, false);

    // Pixel should move from (10,10) to (15,10)
    const moved = await getPixel(page, 15, 10);
    expect(moved.r).toBe(255);
    expect(moved.a).toBe(255);

    const original = await getPixel(page, 10, 10);
    expect(original.a).toBe(0);
  });

  test('shift with wrap wraps pixels around the canvas', async ({ tauriPage: page }) => {
    // Pixel at the right edge (63, 10)
    await drawPixel(page, 63, 10, '#00ff00');

    // Shift right by 1 with wrap — pixel should appear at (0, 10)
    await transform(page, 'shift', 1, 0, true, false);

    const wrapped = await getPixel(page, 0, 10);
    expect(wrapped.g).toBe(255);
    expect(wrapped.a).toBe(255);
  });
});

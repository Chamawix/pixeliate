import { test } from '../fixtures';
import { expect } from '@playwright/test';
import {
  waitForAppReady,
  drawPixel,
  getPixel,
  resetProject,
  aiInpaint,
  hasInpaintTarget,
  getMaskPixelCount,
  setTool,
  dragOnCanvas,
  getSelectionState,
} from '../helpers';

// E2E tests for using rect-select as inpaint mask.
// Core behavior: if the user has a selection but no painted mask,
// inpaint should auto-convert the selection into a mask.

test.describe('Inpaint from Selection', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });

  test('rect selection provides inpaint target when no mask is painted', async ({ tauriPage: page }) => {
    // Initially: no mask, no selection
    expect(await hasInpaintTarget(page)).toBe(false);

    // Draw some pixels so the canvas isn't empty
    await drawPixel(page, 20, 20, '#ff0000');
    await drawPixel(page, 30, 30, '#00ff00');

    // Use rect-select to select a region
    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 40, y: 40 });

    // Selection should exist
    const sel = await getSelectionState(page);
    expect(sel.hasSelection).toBe(true);
    expect(sel.selectedCount).toBeGreaterThan(0);

    // Now there should be an inpaint target (selection acts as mask)
    expect(await hasInpaintTarget(page)).toBe(true);
  });

  test('mask pixel count matches selection area after rect-select', async ({ tauriPage: page }) => {
    await setTool(page, 'rect-select');
    // Select a 10x10 region (pixels 5..14 inclusive = 10x10 = 100 pixels)
    await dragOnCanvas(page, { x: 5, y: 5 }, { x: 14, y: 14 });

    // The mask should now have exactly 100 pixels (from the selection)
    const maskCount = await getMaskPixelCount(page);
    expect(maskCount).toBe(100);
  });

  test('clearing selection removes inpaint target when no mask painted', async ({ tauriPage: page }) => {
    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 30, y: 30 });
    expect(await hasInpaintTarget(page)).toBe(true);

    // Switch to pencil tool — this clears the selection
    await setTool(page, 'pencil');

    // No mask was painted, so there should be no inpaint target
    expect(await hasInpaintTarget(page)).toBe(false);
  });

  test('inpaint with rect selection generates result on active layer', async ({ tauriPage: page }) => {
    // Draw some base art
    await drawPixel(page, 25, 25, '#ff0000');
    await drawPixel(page, 26, 26, '#00ff00');

    // Select a region covering the art
    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 20, y: 20 }, { x: 35, y: 35 });

    // Run inpaint — should use selection as mask (doInpaint auto-loads model)
    const result = await aiInpaint(page, 'pixel art sword', 1);
    expect(result.ok).toBe(true);

    // The inpainted region should have some non-transparent pixels
    const pixel = await getPixel(page, 25, 25);
    expect(pixel.a).toBe(255);
  });

  test('inpaint preserves pixels outside the mask', async ({ tauriPage: page }) => {
    // Draw distinctive base art OUTSIDE the soon-to-be-mask region
    await drawPixel(page, 5, 5, '#0000ff');
    await drawPixel(page, 6, 5, '#0000ff');
    await drawPixel(page, 7, 5, '#0000ff');

    // Select a region that does NOT include those pixels
    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 30, y: 30 }, { x: 45, y: 45 });

    // Snapshot the blue pixels before inpaint
    const before = await getPixel(page, 5, 5);
    expect(before.r).toBe(0);
    expect(before.g).toBe(0);
    expect(before.b).toBe(255);

    // Run inpaint
    const result = await aiInpaint(page, 'pixel art sword', 1);
    expect(result.ok).toBe(true);

    // The pixels OUTSIDE the mask should be unchanged (still blue)
    const after = await getPixel(page, 5, 5);
    expect(after.r).toBe(0);
    expect(after.g).toBe(0);
    expect(after.b).toBe(255);
  });
});

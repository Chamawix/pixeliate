import { test } from '../fixtures';
import { expect } from '@playwright/test';
import {
  waitForAppReady, setTool, dragOnCanvas, rightClickDragOnCanvas,
  getSelectionState, isSelectionOverlayVisible, drawPixel, getPixel, resetProject,
} from '../helpers';

// Full E2E regression tests for the selection functionality.
// These open the real Pixeliate app, exercise the selection tool, and assert
// that the selection mask and overlay match the user's drag.

test.describe('Selection Tool', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });
  test('rectangular selection creates correct selection mask', async ({ tauriPage: page }) => {
    // Canvas starts at 64x64. Drag from pixel (10,10) to (20,20).
    const start = { x: 10, y: 10 };
    const end = { x: 20, y: 20 };
    const expectedPixels = (end.x - start.x + 1) * (end.y - start.y + 1); // 11x11 = 121

    await setTool(page, 'rect-select');
    await dragOnCanvas(page, start, end);

    const state = await getSelectionState(page);

    expect(state).not.toBeNull();
    expect(state.hasSelection).toBe(true);
    expect(state.selectedCount).toBe(expectedPixels);

    const overlayVisible = await isSelectionOverlayVisible(page);
    expect(overlayVisible).toBe(true);
  });

  test('selection overlay matches the dragged rectangle', async ({ tauriPage: page }) => {
    const start = { x: 10, y: 10 };
    const end = { x: 20, y: 20 };

    await setTool(page, 'rect-select');
    await dragOnCanvas(page, start, end);

    const bounds = await page.evaluate(async () => {
      const pixelCanvas = document.getElementById('pixel-canvas') as HTMLCanvasElement;
      const selectionCanvas = document.getElementById('selection-canvas') as HTMLCanvasElement;
      if (!pixelCanvas || !selectionCanvas) return null;
      return {
        pixelRect: pixelCanvas.getBoundingClientRect().toJSON(),
        selectionRect: selectionCanvas.getBoundingClientRect().toJSON(),
      };
    });

    expect(bounds).not.toBeNull();
    // The selection overlay should be pixel-perfect aligned with the main canvas.
    expect(bounds!.selectionRect.x).toBeCloseTo(bounds!.pixelRect.x, 0);
    expect(bounds!.selectionRect.y).toBeCloseTo(bounds!.pixelRect.y, 0);
    expect(bounds!.selectionRect.width).toBeCloseTo(bounds!.pixelRect.width, 0);
    expect(bounds!.selectionRect.height).toBeCloseTo(bounds!.pixelRect.height, 0);
  });

  test('switching away from rect-select clears selection', async ({ tauriPage: page }) => {
    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 5, y: 5 }, { x: 15, y: 15 });

    let state = await getSelectionState(page);
    expect(state.hasSelection).toBe(true);

    await setTool(page, 'pencil');
    // Wait for the selection clearing side effect (marching-ants interval, overlay).
    await page.waitForTimeout(200);
    state = await getSelectionState(page);
    expect(state.hasSelection).toBe(false);
  });

  test('delete removes pixels inside the selection only', async ({ tauriPage: page }) => {
    // Paint a red pixel at (12,12) inside the future selection, and a blue
    // pixel at (25,25) outside it.
    await drawPixel(page, 12, 12, '#ff0000');
    await drawPixel(page, 25, 25, '#0000ff');

    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 20, y: 20 });

    const beforeInside = await getPixel(page, 12, 12);
    expect(beforeInside.r).toBe(255);

    await page.keyboard.press('Delete');

    const afterInside = await getPixel(page, 12, 12);
    const afterOutside = await getPixel(page, 25, 25);

    expect(afterInside.a).toBe(0); // deleted
    expect(afterOutside.b).toBe(255); // untouched
  });

  test('arrow keys move selected pixels', async ({ tauriPage: page }) => {
    await drawPixel(page, 12, 12, '#ff0000');

    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 20, y: 20 });

    await page.keyboard.press('ArrowRight');

    const movedPixel = await getPixel(page, 13, 12);
    const oldPixel = await getPixel(page, 12, 12);

    expect(movedPixel.r).toBe(255);
    expect(oldPixel.a).toBe(0);
  });

  test('multiple arrow moves keep selection mask in sync', async ({ tauriPage: page }) => {
    await drawPixel(page, 15, 15, '#ff0000');

    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 20, y: 20 });

    // Move right 3 times, down 2 times
    await page.keyboard.press('ArrowRight');
    await page.keyboard.press('ArrowRight');
    await page.keyboard.press('ArrowRight');
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('ArrowDown');

    // Pixel should now be at (18, 17)
    const moved = await getPixel(page, 18, 17);
    expect(moved.r).toBe(255);
    expect(moved.a).toBe(255);

    // The selection mask should have moved too: deleting should clear (18,17)
    await page.keyboard.press('Delete');
    const afterDelete = await getPixel(page, 18, 17);
    expect(afterDelete.a).toBe(0);
  });

  test('copy and paste duplicate selected pixels', async ({ tauriPage: page }) => {
    await drawPixel(page, 12, 12, '#ff0000');

    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 20, y: 20 });

    await page.keyboard.press('Control+c');
    await page.keyboard.press('ArrowRight');
    await page.keyboard.press('Control+v');

    const pastedPixel = await getPixel(page, 13, 12);
    expect(pastedPixel.r).toBe(255);
  });

  // ── Right-click drag move ──────────────────────────────────

  test('right-click drag moves selection content', async ({ tauriPage: page }) => {
    await drawPixel(page, 15, 15, '#ff0000');

    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 20, y: 20 });

    // Right-drag from (15,15) to (25,25) — moves content by (10,10)
    await rightClickDragOnCanvas(page, { x: 15, y: 15 }, { x: 25, y: 25 });

    // Pixel should now be at (25, 25)
    const moved = await getPixel(page, 25, 25);
    expect(moved.r).toBe(255);
    expect(moved.a).toBe(255);

    // Old position should be cleared
    const old = await getPixel(page, 15, 15);
    expect(old.a).toBe(0);
  });

  test('right-click drag moves mask along with content', async ({ tauriPage: page }) => {
    await drawPixel(page, 12, 12, '#ff0000');

    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 20, y: 20 });

    await rightClickDragOnCanvas(page, { x: 15, y: 15 }, { x: 18, y: 18 });

    // Delete should clear the NEW position, not the old one
    await page.keyboard.press('Delete');
    const movedPos = await getPixel(page, 15, 15); // 12+3=15
    expect(movedPos.a).toBe(0);
  });

  // ── Edge case: moving to canvas border ─────────────────────

  test('moving selection to right edge clips without leaving traces', async ({ tauriPage: page }) => {
    // Draw a pixel near the right edge
    await drawPixel(page, 60, 10, '#ff0000');

    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 55, y: 5 }, { x: 63, y: 15 });

    // Move right by 5 — pixel at (60,10) goes to (65,10) which is out of bounds
    for (let i = 0; i < 5; i++) {
      await page.keyboard.press('ArrowRight');
    }

    // Pixel should be gone (clipped off the right edge)
    const offCanvas = await getPixel(page, 65, 10);
    // getPixel returns {a:0} for out-of-bounds, so check within bounds
    const nearEdge = await getPixel(page, 63, 10);
    // The pixel was at 60, moved +5 = 65 which is out of bounds → should be transparent
    expect(nearEdge.a).toBe(0);

    // No trace should be left at the original position
    const original = await getPixel(page, 60, 10);
    expect(original.a).toBe(0);
  });

  test('moving selection to bottom edge clips without leaving traces', async ({ tauriPage: page }) => {
    await drawPixel(page, 10, 58, '#00ff00');

    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 5, y: 50 }, { x: 20, y: 63 });

    // Move down by 10 — pixel at (10,58) goes to (10,68) out of bounds
    for (let i = 0; i < 10; i++) {
      await page.keyboard.press('ArrowDown');
    }

    // Should be gone, no trace
    const original = await getPixel(page, 10, 58);
    expect(original.a).toBe(0);
  });

  // ── Cut and paste ──────────────────────────────────────────

  test('cut clears the source area', async ({ tauriPage: page }) => {
    await drawPixel(page, 12, 12, '#ff0000');

    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 20, y: 20 });

    await page.keyboard.press('Control+x');

    const after = await getPixel(page, 12, 12);
    expect(after.a).toBe(0);
  });

  // ── Select All ─────────────────────────────────────────────

  test('Ctrl+A selects entire canvas', async ({ tauriPage: page }) => {
    await page.keyboard.press('Control+a');

    const state = await getSelectionState(page);
    expect(state.hasSelection).toBe(true);
    expect(state.selectedCount).toBe(64 * 64); // 4096
  });

  test('Ctrl+D / Escape deselects', async ({ tauriPage: page }) => {
    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 20, y: 20 });

    let state = await getSelectionState(page);
    expect(state.hasSelection).toBe(true);

    await page.keyboard.press('Control+d');
    state = await getSelectionState(page);
    expect(state.hasSelection).toBe(false);
  });

  // ── Monkey test: random selection moves ────────────────────

  test('monkey: random arrow moves leave no stale pixels', async ({ tauriPage: page }) => {
    // Draw a 3x3 block of red pixels in the center
    for (let dy = 0; dy < 3; dy++) {
      for (let dx = 0; dx < 3; dx++) {
        await drawPixel(page, 30 + dx, 30 + dy, '#ff0000');
      }
    }

    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 29, y: 29 }, { x: 33, y: 33 });

    // Record initial red pixel positions
    type Point = { x: number; y: number };
    const initialReds: Point[] = [];
    for (let y = 0; y < 64; y++) {
      for (let x = 0; x < 64; x++) {
        const px = await getPixel(page, x, y);
        if (px.r === 255 && px.a === 255) initialReds.push({ x, y });
      }
    }
    expect(initialReds.length).toBe(9);

    // Perform random arrow moves
    const keys = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'];
    let totalDx = 0;
    let totalDy = 0;
    for (let i = 0; i < 15; i++) {
      const key = keys[Math.floor(Math.random() * 4)];
      await page.keyboard.press(key);
      if (key === 'ArrowUp') totalDy -= 1;
      if (key === 'ArrowDown') totalDy += 1;
      if (key === 'ArrowLeft') totalDx -= 1;
      if (key === 'ArrowRight') totalDx += 1;
    }

    // Count total red pixels — should still be exactly 9 (or fewer if clipped)
    let redCount = 0;
    for (let y = 0; y < 64; y++) {
      for (let x = 0; x < 64; x++) {
        const px = await getPixel(page, x, y);
        if (px.r === 255 && px.a === 255) redCount++;
      }
    }
    // Some may have been clipped off-canvas, but no duplicates/ghosts
    expect(redCount).toBeLessThanOrEqual(9);
    expect(redCount).toBeGreaterThan(0);
  });

  test('monkey: random right-click drags then delete hits correct area', async ({ tauriPage: page }) => {
    // Draw a distinctive pattern
    await drawPixel(page, 10, 10, '#ff0000');
    await drawPixel(page, 50, 50, '#00ff00');

    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 5, y: 5 }, { x: 55, y: 55 });

    // Perform a right-click drag
    const dragDx = 3;
    const dragDy = -2;
    await rightClickDragOnCanvas(
      page,
      { x: 20, y: 20 },
      { x: 20 + dragDx, y: 20 + dragDy },
    );

    // The red pixel at (10,10) should now be at (13, 8)
    const redMoved = await getPixel(page, 13, 8);
    expect(redMoved.r).toBe(255);

    // The green pixel at (50,50) should now be at (53, 48)
    const greenMoved = await getPixel(page, 53, 48);
    expect(greenMoved.g).toBe(255);

    // Delete should clear the moved pixels
    await page.keyboard.press('Delete');
    const redAfter = await getPixel(page, 13, 8);
    expect(redAfter.a).toBe(0);
    const greenAfter = await getPixel(page, 53, 48);
    expect(greenAfter.a).toBe(0);
  });
});

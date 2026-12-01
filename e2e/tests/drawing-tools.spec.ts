import { test } from '../fixtures';
import { expect } from '@playwright/test';
import {
  waitForAppReady,
  setTool,
  dragOnCanvas,
  drawPixel,
  getPixel,
  getRenderedPixel,
  setActiveColor,
  resetProject,
} from '../helpers';

// E2E regression tests for the drawing tools (pencil, eraser, fill, line,
// rect, ellipse, eyedropper). These exercise the real canvas via mouse
// drag events dispatched directly on the canvas element.

test.describe('Drawing Tools', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });

  test('pencil tool draws a single pixel on click', async ({ tauriPage: page }) => {
    await setActiveColor(page, '#ff0000');
    await setTool(page, 'pencil');

    // Single mousedown should paint one pixel
    await page.evaluate(() => {
      const canvas = document.getElementById('pixel-canvas') as HTMLCanvasElement;
      const pixelSize = (window as any).__PIXEL_SIZE__;
      const rect = canvas.getBoundingClientRect();
      const x = rect.left + 10 * pixelSize + pixelSize / 2;
      const y = rect.top + 10 * pixelSize + pixelSize / 2;
      canvas.dispatchEvent(new MouseEvent('mousedown', {
        bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0, buttons: 1,
      }));
      canvas.dispatchEvent(new MouseEvent('mouseup', {
        bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0, buttons: 0,
      }));
    });

    const px = await getPixel(page, 10, 10);
    expect(px.r).toBe(255);
    expect(px.g).toBe(0);
    expect(px.b).toBe(0);
    expect(px.a).toBe(255);
  });

  test('pencil tool draws a continuous line on drag', async ({ tauriPage: page }) => {
    await setActiveColor(page, '#00ff00');
    await setTool(page, 'pencil');
    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 20, y: 10 });

    // Every pixel along the horizontal line should be green
    for (let x = 10; x <= 20; x++) {
      const px = await getPixel(page, x, 10);
      expect(px.g).toBe(255);
      expect(px.a).toBe(255);
    }
    // A pixel off the line should still be transparent
    const off = await getPixel(page, 10, 11);
    expect(off.a).toBe(0);
  });

  test('eraser tool removes pixels on drag', async ({ tauriPage: page }) => {
    // Paint a red row
    for (let x = 10; x <= 20; x++) {
      await drawPixel(page, x, 10, '#ff0000');
    }
    const before = await getPixel(page, 15, 10);
    expect(before.r).toBe(255);

    await setTool(page, 'eraser');
    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 20, y: 10 });

    for (let x = 10; x <= 20; x++) {
      const px = await getPixel(page, x, 10);
      expect(px.a).toBe(0);
    }
  });

  test('fill tool floods a small bounded region', async ({ tauriPage: page }) => {
    // Build a small enclosed region: draw a red box around (10,10)..(20,20),
    // then fill the interior. This keeps the BFS fast and deterministic.
    await setActiveColor(page, '#ff0000');
    await setTool(page, 'pencil');
    for (let x = 10; x <= 20; x++) {
      await drawPixel(page, x, 10, '#ff0000');
      await drawPixel(page, x, 20, '#ff0000');
    }
    for (let y = 10; y <= 20; y++) {
      await drawPixel(page, 10, y, '#ff0000');
      await drawPixel(page, 20, y, '#ff0000');
    }

    await setActiveColor(page, '#ff00ff');
    await setTool(page, 'fill');
    await page.evaluate(() => {
      const canvas = document.getElementById('pixel-canvas') as HTMLCanvasElement;
      const pixelSize = (window as any).__PIXEL_SIZE__;
      const rect = canvas.getBoundingClientRect();
      const x = rect.left + 15 * pixelSize + pixelSize / 2;
      const y = rect.top + 15 * pixelSize + pixelSize / 2;
      canvas.dispatchEvent(new MouseEvent('mousedown', {
        bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0, buttons: 1,
      }));
      canvas.dispatchEvent(new MouseEvent('mouseup', {
        bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0, buttons: 0,
      }));
    });

    // Interior pixels should be magenta
    const center = await getPixel(page, 15, 15);
    expect(center.r).toBe(255);
    expect(center.b).toBe(255);

    // Border pixels should still be red
    const border = await getPixel(page, 10, 10);
    expect(border.r).toBe(255);
    expect(border.b).toBe(0);
  });

  test('fill tool does not leak through existing colored pixels', async ({ tauriPage: page }) => {
    // Draw a fully-enclosed red box from (10,10) to (20,20) so the fill
    // cannot escape around the edges.
    await setActiveColor(page, '#ff0000');
    await setTool(page, 'pencil');
    for (let x = 10; x <= 20; x++) {
      await drawPixel(page, x, 10, '#ff0000');
      await drawPixel(page, x, 20, '#ff0000');
    }
    for (let y = 10; y <= 20; y++) {
      await drawPixel(page, 10, y, '#ff0000');
      await drawPixel(page, 20, y, '#ff0000');
    }

    // Fill the interior with blue
    await setActiveColor(page, '#0000ff');
    await setTool(page, 'fill');
    await page.evaluate(() => {
      const canvas = document.getElementById('pixel-canvas') as HTMLCanvasElement;
      const pixelSize = (window as any).__PIXEL_SIZE__;
      const rect = canvas.getBoundingClientRect();
      const x = rect.left + 15 * pixelSize + pixelSize / 2;
      const y = rect.top + 15 * pixelSize + pixelSize / 2;
      canvas.dispatchEvent(new MouseEvent('mousedown', {
        bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0, buttons: 1,
      }));
      canvas.dispatchEvent(new MouseEvent('mouseup', {
        bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0, buttons: 0,
      }));
    });

    // Interior: blue
    const interior = await getPixel(page, 15, 15);
    expect(interior.b).toBe(255);

    // Outside the box: still transparent (fill was bounded by the walls)
    const outside = await getPixel(page, 5, 5);
    expect(outside.a).toBe(0);
  });

  test('line tool draws a diagonal line between two points', async ({ tauriPage: page }) => {
    await setActiveColor(page, '#ffff00');
    await setTool(page, 'line');
    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 20, y: 20 });

    // Endpoints must be yellow
    const start = await getPixel(page, 10, 10);
    expect(start.r).toBe(255);
    expect(start.g).toBe(255);
    expect(start.b).toBe(0);

    const end = await getPixel(page, 20, 20);
    expect(end.r).toBe(255);
    expect(end.g).toBe(255);

    // Midpoint (15,15) on a 45° diagonal must be yellow
    const mid = await getPixel(page, 15, 15);
    expect(mid.r).toBe(255);
    expect(mid.g).toBe(255);

    // A pixel far off the line should be transparent
    const off = await getPixel(page, 10, 20);
    expect(off.a).toBe(0);
  });

  test('rect tool outline draws only the border', async ({ tauriPage: page }) => {
    await setActiveColor(page, '#00ffff');
    await setTool(page, 'rect');
    // Ensure outline mode (unchecked)
    const checkbox = page.locator('#fill-shape');
    if (await checkbox.isChecked()) await checkbox.uncheck();

    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 20, y: 20 });

    // Corners
    const tl = await getPixel(page, 10, 10);
    expect(tl.g).toBe(255);
    expect(tl.b).toBe(255);
    const br = await getPixel(page, 20, 20);
    expect(br.g).toBe(255);
    expect(br.b).toBe(255);

    // Interior should be transparent (outline only)
    const interior = await getPixel(page, 15, 15);
    expect(interior.a).toBe(0);
  });

  test('rect tool filled draws the full rectangle', async ({ tauriPage: page }) => {
    await setActiveColor(page, '#ff8000');
    await setTool(page, 'rect');
    await page.locator('#fill-shape').check();

    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 20, y: 20 });

    // Every pixel in the rect should be orange
    for (let y = 10; y <= 20; y++) {
      for (let x = 10; x <= 20; x++) {
        const px = await getPixel(page, x, y);
        expect(px.r).toBe(255);
        expect(px.g).toBe(128);
        expect(px.a).toBe(255);
      }
    }
  });

  test('ellipse tool draws an elliptical outline', async ({ tauriPage: page }) => {
    await setActiveColor(page, '#8000ff');
    await setTool(page, 'ellipse');
    const checkbox = page.locator('#fill-shape');
    if (await checkbox.isChecked()) await checkbox.uncheck();

    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 30, y: 20 });

    // Center of the ellipse (20, 15) should be transparent (outline only)
    const center = await getPixel(page, 20, 15);
    expect(center.a).toBe(0);

    // Pixels on the boundary (extremes) should be colored.
    // Top of the ellipse: y=10, x≈20
    const top = await getPixel(page, 20, 10);
    expect(top.r).toBeGreaterThan(0);
    expect(top.a).toBe(255);
    // Left edge: x=10, y≈15
    const left = await getPixel(page, 10, 15);
    expect(left.r).toBeGreaterThan(0);
    expect(left.a).toBe(255);
  });

  test('eyedropper picks the color of a drawn pixel', async ({ tauriPage: page }) => {
    // Paint a red pixel
    await drawPixel(page, 10, 10, '#ff0000');

    // Switch to eyedropper and click the red pixel
    await setTool(page, 'eyedropper');
    await page.evaluate(() => {
      const canvas = document.getElementById('pixel-canvas') as HTMLCanvasElement;
      const pixelSize = (window as any).__PIXEL_SIZE__;
      const rect = canvas.getBoundingClientRect();
      const x = rect.left + 10 * pixelSize + pixelSize / 2;
      const y = rect.top + 10 * pixelSize + pixelSize / 2;
      canvas.dispatchEvent(new MouseEvent('mousedown', {
        bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0, buttons: 1,
      }));
      canvas.dispatchEvent(new MouseEvent('mouseup', {
        bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0, buttons: 0,
      }));
    });

    // Hex input should now read #FF0000
    const hex = await page.evaluate(() =>
      (document.getElementById('hex-input') as HTMLInputElement).value
    );
    expect(hex.toUpperCase()).toBe('#FF0000');
  });
});
import type { Page } from '@playwright/test';

// Shared helpers for Pixeliate E2E tests.

export async function waitForAppReady(page: Page, timeout = 30_000) {
  await page.waitForSelector('#pixel-canvas', { state: 'visible', timeout });
}

export async function setTool(page: Page, toolName: string) {
  const btn = page.locator(`#btn-${toolName}`);
  await btn.waitFor({ state: 'visible' });
  await btn.click();
  await expectTool(page, toolName);
  // Give the app a frame to flush any tool-change side effects (e.g. selection clearing).
  await page.waitForTimeout(50);
}

export async function expectTool(page: Page, toolName: string) {
  const btn = page.locator(`#btn-${toolName}`);
  await btn.waitFor({ state: 'visible' });
  await btn.waitFor({ state: 'attached' });
  await page.waitForFunction(
    (name) => document.getElementById(`btn-${name}`)?.classList.contains('active'),
    toolName,
    { timeout: 5_000 }
  );
}

export async function getCanvasBounds(page: Page) {
  return page.locator('#pixel-canvas').boundingBox();
}

export async function dragOnCanvas(
  page: Page,
  startPixel: { x: number; y: number },
  endPixel: { x: number; y: number }
) {
  // Dispatch mouse events directly on the canvas element rather than using
  // page.mouse (which goes through viewport hit-testing and can be intercepted
  // by overlapping toolbars/menus when the canvas is larger than the viewport).
  await page.evaluate(({ startPixel, endPixel }) => {
    const canvas = document.getElementById('pixel-canvas') as HTMLCanvasElement;
    const pixelSize = (window as any).__PIXEL_SIZE__;
    const rect = canvas.getBoundingClientRect();

    function dispatch(type: string, px: number, py: number) {
      const e = new MouseEvent(type, {
        bubbles: true,
        cancelable: true,
        clientX: rect.left + px * pixelSize + pixelSize / 2,
        clientY: rect.top + py * pixelSize + pixelSize / 2,
        button: 0,
        buttons: type === 'mouseup' ? 0 : 1,
      });
      canvas.dispatchEvent(e);
    }

    dispatch('mousedown', startPixel.x, startPixel.y);
    const steps = 5;
    for (let i = 1; i <= steps; i++) {
      const x = startPixel.x + (endPixel.x - startPixel.x) * (i / steps);
      const y = startPixel.y + (endPixel.y - startPixel.y) * (i / steps);
      dispatch('mousemove', x, y);
    }
    dispatch('mouseup', endPixel.x, endPixel.y);
  }, { startPixel, endPixel });
}

export async function rightClickDragOnCanvas(
  page: Page,
  startPixel: { x: number; y: number },
  endPixel: { x: number; y: number }
) {
  // Right-click drag: button=2, buttons=2
  await page.evaluate(({ startPixel, endPixel }) => {
    const canvas = document.getElementById('pixel-canvas') as HTMLCanvasElement;
    const pixelSize = (window as any).__PIXEL_SIZE__;
    const rect = canvas.getBoundingClientRect();

    function dispatch(type: string, px: number, py: number) {
      const e = new MouseEvent(type, {
        bubbles: true,
        cancelable: true,
        clientX: rect.left + px * pixelSize + pixelSize / 2,
        clientY: rect.top + py * pixelSize + pixelSize / 2,
        button: 2,
        buttons: 2,
      });
      canvas.dispatchEvent(e);
    }

    dispatch('mousedown', startPixel.x, startPixel.y);
    const steps = 5;
    for (let i = 1; i <= steps; i++) {
      const x = startPixel.x + (endPixel.x - startPixel.x) * (i / steps);
      const y = startPixel.y + (endPixel.y - startPixel.y) * (i / steps);
      dispatch('mousemove', x, y);
    }
    dispatch('mouseup', endPixel.x, endPixel.y);
  }, { startPixel, endPixel });
}

export async function getSelectionState(page: Page) {
  return page.evaluate(() => (window as any).__SELECTION_STATE__);
}

export async function isSelectionOverlayVisible(page: Page) {
  return page.evaluate(() => {
    const el = document.getElementById('selection-canvas');
    if (!el) return false;
    const style = window.getComputedStyle(el);
    return style.display !== 'none' && style.visibility !== 'hidden';
  });
}

export async function drawPixel(page: Page, x: number, y: number, colorHex: string) {
  const result = await page.evaluate(
    ({ x, y, color }) => {
      if (typeof (window as any).executeCommand !== 'function') {
        return { status: 'error', message: 'executeCommand not available' };
      }
      return (window as any).executeCommand('set_pixel', { x, y, color });
    },
    { x, y, color: colorHex }
  );
  if (result?.status !== 'ok') {
    throw new Error(`drawPixel failed: ${result?.message || JSON.stringify(result)}`);
  }
}

export async function getPixel(page: Page, x: number, y: number) {
  return page.evaluate(({ x, y }) => {
    if (typeof (window as any).__getPixel__ !== 'function') {
      return { r: 0, g: 0, b: 0, a: 0 };
    }
    return (window as any).__getPixel__(x, y);
  }, { x, y });
}

export async function getRenderedPixel(page: Page, x: number, y: number) {
  return page.evaluate(({ x, y }) => {
    if (typeof (window as any).__getCompositedPixel__ !== 'function') {
      return { r: 0, g: 0, b: 0, a: 0 };
    }
    return (window as any).__getCompositedPixel__(x, y);
  }, { x, y });
}

// ── Layer helpers ─────────────────────────────────────────────

export async function getLayerState(page: Page) {
  return page.evaluate(() => (window as any).__LAYER_STATE__.get());
}

export async function getPixelAtLayer(
  page: Page,
  x: number,
  y: number,
  layerIndex: number
) {
  return page.evaluate(
    ({ x, y, layerIndex }) => (window as any).__LAYER_STATE__.getPixelAtLayer(x, y, layerIndex),
    { x, y, layerIndex }
  );
}

export async function setActiveLayer(page: Page, layerIndex: number) {
  await page.evaluate(
    (idx) => (window as any).__LAYER_STATE__.setActiveLayer(idx),
    layerIndex
  );
}

export async function resetProject(page: Page) {
  await page.evaluate(() => {
    if (typeof (window as any).__resetProject__ === 'function') {
      (window as any).__resetProject__();
    }
    // The reset clears the fakes: the suite's default is the full app (research tree here, ComfyUI found).
    // tests/standalone.spec.ts overrides it with research=false.
    const creer = (window as any).__CREER__;
    if (creer && typeof creer.setFakeJob === 'function') {
      creer.setFakeJob('capabilities', {
        research: true,
        research_dir: 'e2e',
        comfy: { root: 'e2e' },
        comfy_up: false,
        gallery: 1,
      });
    }
  });
}

export async function clickLayerButton(page: Page, action: 'add' | 'dup' | 'del' | 'up' | 'down' | 'merge') {
  const btn = page.locator(`#btn-layer-${action}`);
  await btn.waitFor({ state: 'visible' });
  await btn.click();
}

export async function clickLayerItem(page: Page, index: number) {
  const items = page.locator('#layer-list .layer-item');
  await items.nth(index).waitFor({ state: 'visible' });
  await items.nth(index).click();
}

// ── Color / tool state helpers ───────────────────────────────

export async function setActiveColor(page: Page, hex: string) {
  await page.evaluate((color) => {
    const input = document.getElementById('hex-input') as HTMLInputElement;
    input.value = color;
    input.dispatchEvent(new Event('change', { bubbles: true }));
  }, hex);
}

export async function clickUndo(page: Page) {
  await page.locator('#btn-undo').click();
}

export async function clickRedo(page: Page) {
  await page.locator('#btn-redo').click();
}

// ── Transform / Frame helpers ────────────────────────────────

export async function getFrameState(page: Page) {
  return page.evaluate(() => (window as any).__FRAME_STATE__.get());
}

export async function getPixelAtFrame(
  page: Page,
  x: number,
  y: number,
  frameIdx: number,
  layerIdx?: number,
) {
  return page.evaluate(
    ({ x, y, frameIdx, layerIdx }) =>
      (window as any).__FRAME_STATE__.getPixelAtFrame(x, y, frameIdx, layerIdx),
    { x, y, frameIdx, layerIdx },
  );
}

export async function transform(page: Page, action: 'flipH' | 'flipV' | 'rotate' | 'shift', ...args: any[]) {
  await page.evaluate(
    ({ action, args }) => (window as any).__TRANSFORM__[action](...args),
    { action, args },
  );
}

// ── Palette helpers ─────────────────────────────────────────

export async function getPaletteColors(page: Page): Promise<string[]> {
  return page.evaluate(() => (window as any).__PALETTE__.getColors());
}

export async function setPaletteColors(page: Page, hexes: string[]) {
  await page.evaluate(
    (colors) => (window as any).__PALETTE__.setColors(colors),
    hexes,
  );
}

export async function resetPalette(page: Page) {
  await page.evaluate(() => (window as any).__PALETTE__.resetPalette());
}

export async function getActiveColorHex(page: Page): Promise<string> {
  return page.evaluate(() => (window as any).__PALETTE__.getActiveColor());
}

export async function quantizeToPalette(page: Page) {
  await page.evaluate(() => (window as any).__PALETTE__.quantize());
}

export async function clickPaletteSwatch(page: Page, index: number) {
  const swatches = page.locator('#color-grid .color-swatch');
  await swatches.nth(index).waitFor({ state: 'visible' });
  await swatches.nth(index).click();
}

export async function getPaletteSwatchCount(page: Page): Promise<number> {
  return page.locator('#color-grid .color-swatch').count();
}

// ── Export helpers ───────────────────────────────────────────

export async function exportPngDataUrl(page: Page): Promise<string> {
  return page.evaluate(() => (window as any).__EXPORT__.png());
}

export async function getGifExportInfo(page: Page) {
  return page.evaluate(() => (window as any).__EXPORT__.gif());
}

export async function getSheetExportInfo(page: Page) {
  return page.evaluate(() => (window as any).__EXPORT__.sheet());
}

// ── AI helpers ───────────────────────────────────────────────

export async function isModelLoaded(page: Page): Promise<boolean> {
  return page.evaluate(() => (window as any).__AI__.isModelLoaded());
}

export async function aiGenerate(
  page: Page,
  prompt = 'test pixel art',
  steps = 1,
  useLCM = false,
): Promise<{ ok: boolean; error?: string; layerCount?: number; activeLayer?: number; layerName?: string; seed?: number }> {
  return page.evaluate(
    ({ prompt, steps, useLCM }) => (window as any).__AI__.generate(prompt, steps, useLCM),
    { prompt, steps, useLCM },
  );
}

export async function aiInpaint(
  page: Page,
  prompt = 'test pixel art',
  steps = 1,
): Promise<{ ok: boolean; error?: string }> {
  return page.evaluate(
    ({ prompt, steps }) => (window as any).__AI__.inpaint(prompt, steps),
    { prompt, steps },
  );
}

export async function hasInpaintTarget(page: Page): Promise<boolean> {
  return page.evaluate(() => (window as any).__AI__.hasInpaintTarget());
}

export async function getMaskPixelCount(page: Page): Promise<number> {
  return page.evaluate(() => (window as any).__AI__.maskPixelCount());
}

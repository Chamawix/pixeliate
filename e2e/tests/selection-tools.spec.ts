import { test } from '../fixtures';
import { expect } from '@playwright/test';
import {
  waitForAppReady,
  resetProject,
  setTool,
  dragOnCanvas,
  hasInpaintTarget,
  getMaskPixelCount,
  getSelectionState,
} from '../helpers';

// Tests for the new Selection tab: shape, size, mode, and action buttons.

test.describe('Selection tools', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
    // Reset selection tab controls to defaults so tests don't inherit state
    await page.evaluate(() => {
      const m = document.getElementById('sel-mode') as HTMLSelectElement;
      const s = document.getElementById('sel-shape') as HTMLSelectElement;
      const w = document.getElementById('sel-w') as HTMLInputElement;
      const h = document.getElementById('sel-h') as HTMLInputElement;
      if (m) { m.value = 'drag'; m.dispatchEvent(new Event('change', { bubbles: true })); }
      if (s) { s.value = 'rect'; s.dispatchEvent(new Event('change', { bubbles: true })); }
      if (w) { w.value = '16'; w.dispatchEvent(new Event('input', { bubbles: true })); }
      if (h) { h.value = '16'; h.dispatchEvent(new Event('input', { bubbles: true })); }
    });
  });

  test('rect-select with elliptical shape produces a circular mask', async ({ tauriPage: page }) => {
    await page.evaluate(() => {
      const sel = document.getElementById('sel-shape') as HTMLSelectElement;
      if (sel) {
        sel.value = 'ellipse';
        sel.dispatchEvent(new Event('change', { bubbles: true }));
      }
    });
    await setTool(page, 'rect-select');
    // Drag a 20x20 region
    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 29, y: 29 });
    const sel = await getSelectionState(page);
    expect(sel.hasSelection).toBe(true);
    // Ellipse inscribed in 20x20: area = π * 10 * 10 ≈ 314
    // (rect would be 400)
    expect(sel.selectedCount).toBeGreaterThan(250);
    expect(sel.selectedCount).toBeLessThan(380);
  });

  test('fixed-size mode creates selection on click without dragging', async ({ tauriPage: page }) => {
    // Switch to fixed mode + 12x8 size, rect shape
    await page.evaluate(() => {
      const m = document.getElementById('sel-mode') as HTMLSelectElement;
      const s = document.getElementById('sel-shape') as HTMLSelectElement;
      const w = document.getElementById('sel-w') as HTMLInputElement;
      const h = document.getElementById('sel-h') as HTMLInputElement;
      if (m) { m.value = 'fixed'; m.dispatchEvent(new Event('change', { bubbles: true })); }
      if (s) { s.value = 'rect';  s.dispatchEvent(new Event('change', { bubbles: true })); }
      if (w) { w.value = '12'; w.dispatchEvent(new Event('input', { bubbles: true })); }
      if (h) { h.value = '8';  h.dispatchEvent(new Event('input', { bubbles: true })); }
    });
    await setTool(page, 'rect-select');
    // Dispatch a single mousedown directly on the canvas at (32, 32)
    await page.evaluate(() => {
      const canvas = document.getElementById('pixel-canvas') as HTMLCanvasElement;
      const pixelSize = (window as any).__PIXEL_SIZE__;
      const rect = canvas.getBoundingClientRect();
      const ev = new MouseEvent('mousedown', {
        bubbles: true, cancelable: true,
        clientX: rect.left + 32 * pixelSize + pixelSize / 2,
        clientY: rect.top  + 32 * pixelSize + pixelSize / 2,
        button: 0, buttons: 1,
      });
      canvas.dispatchEvent(ev);
    });
    await page.waitForTimeout(100);
    const sel = await getSelectionState(page);
    expect(sel.hasSelection).toBe(true);
    // 12 * 8 = 96 expected (rect fixed)
    expect(sel.selectedCount).toBe(96);
  });

  test('fixed-size elliptical selection has correct area', async ({ tauriPage: page }) => {
    await page.evaluate(() => {
      const m = document.getElementById('sel-mode') as HTMLSelectElement;
      const s = document.getElementById('sel-shape') as HTMLSelectElement;
      const w = document.getElementById('sel-w') as HTMLInputElement;
      const h = document.getElementById('sel-h') as HTMLInputElement;
      if (m) { m.value = 'fixed'; m.dispatchEvent(new Event('change', { bubbles: true })); }
      if (s) { s.value = 'ellipse'; s.dispatchEvent(new Event('change', { bubbles: true })); }
      if (w) { w.value = '20'; w.dispatchEvent(new Event('input', { bubbles: true })); }
      if (h) { h.value = '20'; h.dispatchEvent(new Event('input', { bubbles: true })); }
    });
    await setTool(page, 'rect-select');
    await page.evaluate(() => {
      const canvas = document.getElementById('pixel-canvas') as HTMLCanvasElement;
      const pixelSize = (window as any).__PIXEL_SIZE__;
      const rect = canvas.getBoundingClientRect();
      const ev = new MouseEvent('mousedown', {
        bubbles: true, cancelable: true,
        clientX: rect.left + 32 * pixelSize + pixelSize / 2,
        clientY: rect.top  + 32 * pixelSize + pixelSize / 2,
        button: 0, buttons: 1,
      });
      canvas.dispatchEvent(ev);
    });
    await page.waitForTimeout(100);
    const sel = await getSelectionState(page);
    expect(sel.hasSelection).toBe(true);
    // Ellipse area ≈ π * 10 * 10 ≈ 314
    expect(sel.selectedCount).toBeGreaterThan(280);
    expect(sel.selectedCount).toBeLessThan(360);
  });

  test('Select All button selects all pixels', async ({ tauriPage: page }) => {
    // Click the Select tab first so the button is visible
    await page.locator('.panel-tab[data-tab="select"]').click();
    await page.locator('#btn-sel-all').click();
    const sel = await getSelectionState(page);
    expect(sel.hasSelection).toBe(true);
    expect(sel.selectedCount).toBe(64 * 64);
  });

  test('Deselect button clears the selection', async ({ tauriPage: page }) => {
    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 5, y: 5 }, { x: 20, y: 20 });
    let sel = await getSelectionState(page);
    expect(sel.hasSelection).toBe(true);
    // Click the Select tab to make the deselect button visible
    await page.locator('.panel-tab[data-tab="select"]').click();
    await page.locator('#btn-sel-none').click();
    sel = await getSelectionState(page);
    expect(sel.hasSelection).toBe(false);
  });

  test('Invert button toggles selection', async ({ tauriPage: page }) => {
    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 0, y: 0 }, { x: 9, y: 9 });
    let sel = await getSelectionState(page);
    const before = sel.selectedCount;
    expect(before).toBeGreaterThan(0);
    await page.locator('.panel-tab[data-tab="select"]').click();
    await page.locator('#btn-sel-invert').click();
    sel = await getSelectionState(page);
    expect(sel.selectedCount).toBe(64 * 64 - before);
  });

  test('Grow button increases selection size', async ({ tauriPage: page }) => {
    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 19, y: 19 });
    let sel = await getSelectionState(page);
    const before = sel.selectedCount;
    expect(before).toBe(100);
    await page.locator('.panel-tab[data-tab="select"]').click();
    await page.locator('#btn-sel-grow').click();
    sel = await getSelectionState(page);
    expect(sel.selectedCount).toBeGreaterThan(before);
  });

  test('Shrink button decreases selection size', async ({ tauriPage: page }) => {
    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 29, y: 29 });
    let sel = await getSelectionState(page);
    const before = sel.selectedCount;
    expect(before).toBe(400);
    await page.locator('.panel-tab[data-tab="select"]').click();
    await page.locator('#btn-sel-shrink').click();
    sel = await getSelectionState(page);
    expect(sel.selectedCount).toBeLessThan(before);
  });

  test('AI subtab switching: clicking the Inpaint sub-tab shows the inpaint panel', async ({ tauriPage: page }) => {
    // The legacy AI panel stays in the DOM but is hidden (the "Créer" tab replaced it):
    // show it to exercise the sub-tab switching.
    await page.evaluate(() => {
      const tab = document.getElementById('tab-ai');
      if (tab) tab.style.display = 'block';
    });
    await page.locator('.ai-subtab[data-aisubtab="inpaint"]').click();
    await expect(page.locator('#aisub-inpaint')).toBeVisible();
    await expect(page.locator('#aisub-character')).toBeHidden();
  });
});

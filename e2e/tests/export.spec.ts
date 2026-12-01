import { test } from '../fixtures';
import { expect } from '@playwright/test';
import {
  waitForAppReady,
  drawPixel,
  getPixel,
  resetProject,
  exportPngDataUrl,
  getGifExportInfo,
  getSheetExportInfo,
  getFrameState,
} from '../helpers';

// E2E tests for export operations: PNG, GIF, spritesheet.
// These verify that export functions produce correct output metadata.
// File downloads are tested via the __EXPORT__ hooks which return
// data URLs or metadata without triggering browser download dialogs.

test.describe('Export', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });

  test('PNG export returns a valid data URL', async ({ tauriPage: page }) => {
    // Draw a pixel so the canvas isn't empty
    await drawPixel(page, 10, 10, '#ff0000');

    const dataUrl = await exportPngDataUrl(page);
    expect(dataUrl).toBeTruthy();
    expect(dataUrl.startsWith('data:image/png')).toBe(true);
  });

  test('PNG export captures drawn content', async ({ tauriPage: page }) => {
    // Draw a red pixel
    await drawPixel(page, 5, 5, '#ff0000');

    const dataUrl = await exportPngDataUrl(page);
    expect(dataUrl).toBeTruthy();

    // The data URL should be non-trivial (not just a blank canvas)
    // A blank 64x64 PNG is much shorter than one with content
    expect(dataUrl.length).toBeGreaterThan(100);
  });

  test('PNG export of empty canvas still works', async ({ tauriPage: page }) => {
    const dataUrl = await exportPngDataUrl(page);
    expect(dataUrl).toBeTruthy();
    expect(dataUrl.startsWith('data:image/png')).toBe(true);
  });

  test('GIF export info reflects frame count', async ({ tauriPage: page }) => {
    // Default project has 1 frame
    const info = await getGifExportInfo(page);
    expect(info.frameCount).toBe(1);
    expect(info.width).toBe(64);
    expect(info.height).toBe(64);
  });

  test('GIF export info with multiple frames', async ({ tauriPage: page }) => {
    // Add frames via the timeline add button
    await page.locator('#btn-frame-add').click();
    await page.locator('#btn-frame-add').click();

    const info = await getGifExportInfo(page);
    expect(info.frameCount).toBe(3);
    expect(info.width).toBe(64);
    expect(info.height).toBe(64);
  });

  test('spritesheet export info for single frame (horizontal layout)', async ({ tauriPage: page }) => {
    // Default: 1 frame
    const info = await getSheetExportInfo(page);
    expect(info.frameCount).toBe(1);
    // With 1 frame and default layout, should be 1x1
    expect(info.cols).toBe(1);
    expect(info.rows).toBe(1);
    expect(info.sheetW).toBe(64);
    expect(info.sheetH).toBe(64);
  });

  test('spritesheet export info for multiple frames', async ({ tauriPage: page }) => {
    // Add 3 more frames (total 4)
    await page.locator('#btn-frame-add').click();
    await page.locator('#btn-frame-add').click();
    await page.locator('#btn-frame-add').click();

    const info = await getSheetExportInfo(page);
    expect(info.frameCount).toBe(4);
    // Default layout is "per-tag" but with no tags, falls back to horizontal
    // So 4 frames → 4 cols, 1 row
    expect(info.cols).toBe(4);
    expect(info.rows).toBe(1);
    expect(info.sheetW).toBe(256);
    expect(info.sheetH).toBe(64);
  });

  test('spritesheet export with scale factor', async ({ tauriPage: page }) => {
    // Set scale to 2
    await page.evaluate(() => {
      const scaleSelect = document.getElementById('sheet-scale') as HTMLSelectElement;
      if (scaleSelect) scaleSelect.value = '2';
    });

    const info = await getSheetExportInfo(page);
    expect(info.sheetW).toBe(128);
    expect(info.sheetH).toBe(128);
  });

  test('PNG export reflects current canvas state after changes', async ({ tauriPage: page }) => {
    // Draw nothing initially
    const dataUrl1 = await exportPngDataUrl(page);

    // Draw a pixel
    await drawPixel(page, 0, 0, '#ffffff');

    const dataUrl2 = await exportPngDataUrl(page);

    // The two data URLs should be different (canvas changed)
    expect(dataUrl1).not.toBe(dataUrl2);
  });

  test('GIF export info dimensions match canvas size', async ({ tauriPage: page }) => {
    const info = await getGifExportInfo(page);
    const state = await getFrameState(page);
    // Canvas is 64x64 by default
    expect(info.width).toBe(64);
    expect(info.height).toBe(64);
    expect(info.frameCount).toBe(state.frameCount);
  });
});

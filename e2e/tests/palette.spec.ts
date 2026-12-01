import { test } from '../fixtures';
import { expect } from '@playwright/test';
import {
  waitForAppReady,
  drawPixel,
  getPixel,
  resetProject,
  setActiveColor,
  getActiveColorHex,
  getPaletteColors,
  setPaletteColors,
  resetPalette,
  clickPaletteSwatch,
  getPaletteSwatchCount,
  quantizeToPalette,
  clickUndo,
} from '../helpers';

// E2E tests for palette operations: swatch interaction, save/load, quantize.
// These verify that palette UI and color management work correctly.

test.describe('Palette', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
    await resetPalette(page);
  });

  test('default palette has swatches loaded', async ({ tauriPage: page }) => {
    const count = await getPaletteSwatchCount(page);
    expect(count).toBeGreaterThan(0);
    // The default PALETTE array has 24 colors
    expect(count).toBe(24);
  });

  test('clicking a swatch sets the active color', async ({ tauriPage: page }) => {
    // Click the first swatch (index 0) — should be #000000
    await clickPaletteSwatch(page, 0);
    const hex = await getActiveColorHex(page);
    expect(hex).toBe('#000000');
  });

  test('clicking different swatches changes active color', async ({ tauriPage: page }) => {
    // Click swatch at index 7 — should be #fff1e8
    await clickPaletteSwatch(page, 7);
    let hex = await getActiveColorHex(page);
    expect(hex).toBe('#FFF1E8');

    // Click swatch at index 12 — should be #29adff
    await clickPaletteSwatch(page, 12);
    hex = await getActiveColorHex(page);
    expect(hex).toBe('#29ADFF');
  });

  test('setPaletteColors replaces the palette grid', async ({ tauriPage: page }) => {
    const customColors = ['#ff0000', '#00ff00', '#0000ff'];
    await setPaletteColors(page, customColors);

    const count = await getPaletteSwatchCount(page);
    expect(count).toBe(3);

    const colors = await getPaletteColors(page);
    expect(colors).toEqual(customColors);
  });

  test('setPaletteColors creates clickable swatches that set active color', async ({ tauriPage: page }) => {
    const customColors = ['#aabbcc', '#112233', '#ff00ff'];
    await setPaletteColors(page, customColors);

    // Click the second swatch
    await clickPaletteSwatch(page, 1);
    const hex = await getActiveColorHex(page);
    expect(hex).toBe('#112233');
  });

  test('quantize snaps pixels to nearest palette color', async ({ tauriPage: page }) => {
    // Set a 2-color palette: pure red and pure blue
    await setPaletteColors(page, ['#ff0000', '#0000ff']);

    // Draw a pixel that's close to red but not exact (e.g. #ff0a0a)
    await drawPixel(page, 10, 10, '#ff0a0a');

    // Verify the pixel was drawn with the exact color
    const before = await getPixel(page, 10, 10);
    expect(before.r).toBe(255);
    expect(before.g).toBe(10);
    expect(before.b).toBe(10);

    // Quantize to palette
    await quantizeToPalette(page);

    // The pixel should now be snapped to the nearest palette color (#ff0000)
    const after = await getPixel(page, 10, 10);
    expect(after.r).toBe(255);
    expect(after.g).toBe(0);
    expect(after.b).toBe(0);
  });

  test('quantize with multiple colors snaps to nearest', async ({ tauriPage: page }) => {
    // Set a palette with red, green, blue
    await setPaletteColors(page, ['#ff0000', '#00ff00', '#0000ff']);

    // Draw pixels near each color
    await drawPixel(page, 5, 5, '#f00000');   // near red
    await drawPixel(page, 10, 10, '#00f000');  // near green
    await drawPixel(page, 15, 15, '#0000f0');  // near blue

    // Quantize
    await quantizeToPalette(page);

    // Each should snap to the nearest palette color
    const p1 = await getPixel(page, 5, 5);
    expect(p1.r).toBe(255);
    expect(p1.g).toBe(0);
    expect(p1.b).toBe(0);

    const p2 = await getPixel(page, 10, 10);
    expect(p2.r).toBe(0);
    expect(p2.g).toBe(255);
    expect(p2.b).toBe(0);

    const p3 = await getPixel(page, 15, 15);
    expect(p3.r).toBe(0);
    expect(p3.g).toBe(0);
    expect(p3.b).toBe(255);
  });

  test('quantize is undoable', async ({ tauriPage: page }) => {
    // Set a 2-color palette
    await setPaletteColors(page, ['#ff0000', '#0000ff']);

    // Draw a non-palette color
    await drawPixel(page, 10, 10, '#ff0a0a');
    const before = await getPixel(page, 10, 10);
    expect(before.g).toBe(10);

    // Quantize
    await quantizeToPalette(page);
    const after = await getPixel(page, 10, 10);
    expect(after.g).toBe(0);

    // Undo should restore the pre-quantize state
    await clickUndo(page);
    const restored = await getPixel(page, 10, 10);
    expect(restored.g).toBe(10);
  });

  test('transparent pixels are not affected by quantize', async ({ tauriPage: page }) => {
    // Set a palette
    await setPaletteColors(page, ['#ff0000', '#00ff00', '#0000ff']);

    // Draw one opaque pixel and leave another transparent
    await drawPixel(page, 5, 5, '#ff0000');
    // Pixel at (6,6) is transparent (never drawn)

    // Quantize
    await quantizeToPalette(page);

    // The drawn pixel should still be red
    const drawn = await getPixel(page, 5, 5);
    expect(drawn.r).toBe(255);
    expect(drawn.a).toBe(255);

    // The transparent pixel should still be transparent
    const transparent = await getPixel(page, 6, 6);
    expect(transparent.a).toBe(0);
  });

  test('custom palette persists across project reset', async ({ tauriPage: page }) => {
    // Set a custom palette
    const customColors = ['#123456', '#789abc', '#ffffff'];
    await setPaletteColors(page, customColors);

    // Reset project (initProject does NOT rebuild the palette grid)
    await resetProject(page);

    // Palette should still be the custom one (resetProject doesn't touch the palette grid)
    const colors = await getPaletteColors(page);
    expect(colors).toEqual(customColors);
  });

  test('setActiveColor via hex input updates active color', async ({ tauriPage: page }) => {
    await setActiveColor(page, '#abcdef');
    const hex = await getActiveColorHex(page);
    expect(hex).toBe('#ABCDEF');
  });

  test('palette swatch click and then draw uses that color', async ({ tauriPage: page }) => {
    // Click swatch index 10 — should be #ffec27
    await clickPaletteSwatch(page, 10);
    const hex = await getActiveColorHex(page);
    expect(hex).toBe('#FFEC27');

    // Draw a pixel — it should use the swatch color
    await drawPixel(page, 20, 20, hex);
    const px = await getPixel(page, 20, 20);
    expect(px.r).toBe(255);
    expect(px.g).toBe(236);
    expect(px.b).toBe(39);
  });
});

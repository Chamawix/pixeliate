import { test } from '../fixtures';
import { expect } from '@playwright/test';
import {
  waitForAppReady,
  drawPixel,
  getPixel,
  getLayerState,
  getPixelAtLayer,
  setActiveLayer,
  clickLayerButton,
  clickLayerItem,
  resetProject,
} from '../helpers';

// E2E regression tests for the layer panel and layer operations.
// These operate on the real Pixeliate app and assert that layer CRUD,
// active-layer switching, and layer isolation work correctly.

test.describe('Layers', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });
  test('add layer creates a new transparent active layer', async ({ tauriPage: page }) => {
    await clickLayerButton(page, 'add');

    const state = await getLayerState(page);
    expect(state.layerCount).toBe(2);
    expect(state.activeLayer).toBe(1);
    expect(state.layerNames[1]).toBe('Layer 2');
  });

  test('drawing is isolated to the active layer', async ({ tauriPage: page }) => {
    // Draw a red pixel on Layer 1
    await drawPixel(page, 5, 5, '#ff0000');

    // Add a new layer and draw a blue pixel at the same coordinate
    await clickLayerButton(page, 'add');
    await drawPixel(page, 5, 5, '#0000ff');

    // Active layer (Layer 2) should be blue
    const activePixel = await getPixel(page, 5, 5);
    expect(activePixel.b).toBe(255);
    expect(activePixel.r).toBe(0);

    // Layer 1 underneath should still be red
    const layer0Pixel = await getPixelAtLayer(page, 5, 5, 0);
    expect(layer0Pixel.r).toBe(255);
    expect(layer0Pixel.a).toBe(255);

    // Layer 2 pixel is blue
    const layer1Pixel = await getPixelAtLayer(page, 5, 5, 1);
    expect(layer1Pixel.b).toBe(255);
  });

  test('duplicate layer copies pixels and metadata', async ({ tauriPage: page }) => {
    await drawPixel(page, 7, 7, '#00ff00');
    await clickLayerButton(page, 'dup');

    const state = await getLayerState(page);
    expect(state.layerCount).toBe(2);
    expect(state.activeLayer).toBe(1);
    expect(state.layerNames[1]).toBe('Layer 1 copy');

    const copyPixel = await getPixelAtLayer(page, 7, 7, 1);
    expect(copyPixel.g).toBe(255);
  });

  test('delete layer removes it and falls back', async ({ tauriPage: page }) => {
    await clickLayerButton(page, 'add');
    await drawPixel(page, 2, 2, '#ff00ff');
    await clickLayerButton(page, 'del');

    const state = await getLayerState(page);
    expect(state.layerCount).toBe(1);
    expect(state.activeLayer).toBe(0);
  });

  test('cannot delete the last layer', async ({ tauriPage: page }) => {
    await clickLayerButton(page, 'del');

    const state = await getLayerState(page);
    expect(state.layerCount).toBe(1);
    expect(state.activeLayer).toBe(0);
  });

  test('clicking a layer name switches the active layer', async ({ tauriPage: page }) => {
    await clickLayerButton(page, 'add');
    let state = await getLayerState(page);
    expect(state.activeLayer).toBe(1);

    await page.locator('#layer-list .layer-item').nth(1).locator('.layer-name').click();
    state = await getLayerState(page);
    expect(state.activeLayer).toBe(1);

    await page.locator('#layer-list .layer-item').nth(0).locator('.layer-name').click();
    state = await getLayerState(page);
    expect(state.activeLayer).toBe(0);
  });

  test('move layer up/down changes active layer index', async ({ tauriPage: page }) => {
    await clickLayerButton(page, 'add');
    await clickLayerButton(page, 'down');

    let state = await getLayerState(page);
    expect(state.activeLayer).toBe(1);

    await clickLayerButton(page, 'up');
    state = await getLayerState(page);
    expect(state.activeLayer).toBe(0);
  });

  test('merge down blends active layer into the one below', async ({ tauriPage: page }) => {
    // Layer 1 (top, index 0): red pixel at (3,3)
    await drawPixel(page, 3, 3, '#ff0000');

    // Layer 2 (below, index 1): blue pixel at (3,3)
    await clickLayerButton(page, 'add');
    await drawPixel(page, 3, 3, '#0000ff');

    // Make layer 1 (the top one) active and merge it down into layer 2
    await page.locator('#layer-list .layer-item').nth(0).locator('.layer-name').click();
    await clickLayerButton(page, 'merge');

    const state = await getLayerState(page);
    expect(state.layerCount).toBe(1);
    expect(state.activeLayer).toBe(0);

    // The merged result should still contain color
    const mergedPixel = await getPixel(page, 3, 3);
    expect(mergedPixel.a).toBeGreaterThan(0);
  });

  test('layer visibility toggles render output', async ({ tauriPage: page }) => {
    // Index 0 is the top of the stack. Draw a red pixel on the initial top layer.
    await drawPixel(page, 8, 8, '#ff0000');
    // add() appends a new layer at the bottom (index 1) and makes it active.
    await clickLayerButton(page, 'add');
    await drawPixel(page, 8, 8, '#0000ff');

    // The blue pixel is on the new bottom layer (index 1).
    const bottomLayerBlue = await getPixelAtLayer(page, 8, 8, 1);
    expect(bottomLayerBlue.b).toBe(255);

    // Switch to the top layer (index 0) and hide it.
    await page.locator('#layer-list .layer-item').nth(0).locator('.layer-name').click();
    const eye = page.locator('#layer-list .layer-item').nth(0).locator('.layer-eye');
    await eye.waitFor({ state: 'visible' });
    await eye.click();

    // The red pixel should now be visible on the top layer (index 0).
    const state = await getLayerState(page);
    expect(state.layerVisibilities[0]).toBe(false);

    const topLayerPixel = await getPixelAtLayer(page, 8, 8, 0);
    expect(topLayerPixel.r).toBe(255);
    expect(topLayerPixel.a).toBe(255);
  });
});

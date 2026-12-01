import { test } from '../fixtures';
import { expect } from '@playwright/test';
import {
  waitForAppReady,
  drawPixel,
  getPixel,
  getLayerState,
  resetProject,
  isModelLoaded,
  aiGenerate,
} from '../helpers';

// E2E tests for AI Generate functionality.
// These use a 1-step generation to keep tests fast (quality is irrelevant).
// The key behavior tested: generate creates a NEW layer (not overwriting).
// Tests run with PIXELIATE_FAST=1 (256x256 gen) and fp16 for speed.

test.describe('AI Generate', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });

  test('generate creates a new layer instead of overwriting active layer', async ({ tauriPage: page }) => {
    // Draw a pixel on Layer 1 so we have existing artwork
    await drawPixel(page, 10, 10, '#ff0000');

    // Verify the pixel exists on the active layer
    const before = await getPixel(page, 10, 10);
    expect(before.r).toBe(255);
    expect(before.a).toBe(255);

    // Check layer count before generate
    const stateBefore = await getLayerState(page);
    expect(stateBefore.layerCount).toBe(1);
    expect(stateBefore.activeLayer).toBe(0);

    // Generate AI art (1 step for speed)
    const result = await aiGenerate(page, 'pixel art knight', 1);
    expect(result.ok).toBe(true);

    // After generate: should have 2 layers (original + new AI layer)
    const stateAfter = await getLayerState(page);
    expect(stateAfter.layerCount).toBe(2);

    // The new layer should be active
    expect(stateAfter.activeLayer).toBe(1);

    // The new layer should be named "AI Gen 1"
    expect(stateAfter.layerNames[1]).toBe('AI Gen 1');
  });

  test('generate does not overwrite existing layer pixels', async ({ tauriPage: page }) => {
    // Draw a distinctive pattern on Layer 1
    await drawPixel(page, 5, 5, '#00ff00');
    await drawPixel(page, 10, 10, '#0000ff');

    // Generate AI art
    const result = await aiGenerate(page, 'pixel art tree', 1);
    expect(result.ok).toBe(true);

    // Switch back to Layer 1 (index 0) and verify pixels are untouched
    const state = await getLayerState(page);
    expect(state.layerCount).toBe(2);

    // The AI layer is now active (index 1). Switch to layer 0.
    await page.evaluate(() => (window as any).__LAYER_STATE__.setActiveLayer(0));

    // Original pixels should still be there
    const p1 = await getPixel(page, 5, 5);
    expect(p1.g).toBe(255);
    expect(p1.a).toBe(255);

    const p2 = await getPixel(page, 10, 10);
    expect(p2.b).toBe(255);
    expect(p2.a).toBe(255);
  });

  test('second generate creates "AI Gen 2" layer', async ({ tauriPage: page }) => {
    // First generation
    const r1 = await aiGenerate(page, 'pixel art knight', 1);
    expect(r1.ok).toBe(true);
    expect(r1.layerName).toBe('AI Gen 1');

    const state1 = await getLayerState(page);
    expect(state1.layerCount).toBe(2);

    // Second generation
    const r2 = await aiGenerate(page, 'pixel art dragon', 1);
    expect(r2.ok).toBe(true);
    expect(r2.layerName).toBe('AI Gen 2');

    const state2 = await getLayerState(page);
    expect(state2.layerCount).toBe(3);
    expect(state2.layerNames[2]).toBe('AI Gen 2');
  });

  test('generated layer has non-transparent pixels', async ({ tauriPage: page }) => {
    const result = await aiGenerate(page, 'pixel art sword', 1);
    expect(result.ok).toBe(true);

    // The new AI layer should be active. Check that at least some pixels are non-transparent.
    // We sample a few pixels — the AI should produce *something* even at 1 step.
    let nonTransparentCount = 0;
    for (let y = 0; y < 64; y += 8) {
      for (let x = 0; x < 64; x += 8) {
        const px = await getPixel(page, x, y);
        if (px.a > 0) nonTransparentCount++;
      }
    }
    // Even at 1 step, the model should produce some non-transparent pixels
    expect(nonTransparentCount).toBeGreaterThan(0);
  });

  test('generate reports a seed for reproducibility', async ({ tauriPage: page }) => {
    const result = await aiGenerate(page, 'pixel art castle', 1);
    expect(result.ok).toBe(true);
    expect(result.seed).toBeDefined();
    expect(result.seed).toBeGreaterThanOrEqual(0);
  });
});

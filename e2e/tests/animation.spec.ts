import { test } from '../fixtures';
import { expect } from '@playwright/test';
import {
  waitForAppReady,
  drawPixel,
  getPixel,
  getFrameState,
  getPixelAtFrame,
  resetProject,
} from '../helpers';

// E2E regression tests for animation (frames, playback, onion skin).

test.describe('Animation', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });

  test('project starts with one frame', async ({ tauriPage: page }) => {
    const state = await getFrameState(page);
    expect(state.frameCount).toBe(1);
    expect(state.activeFrame).toBe(0);
  });

  test('add frame creates a copy of the current frame', async ({ tauriPage: page }) => {
    // Draw a pixel on frame 0
    await drawPixel(page, 10, 10, '#ff0000');

    // Add a frame
    await page.locator('#btn-frame-add').click();

    const state = await getFrameState(page);
    expect(state.frameCount).toBe(2);
    expect(state.activeFrame).toBe(1);

    // Frame 1 should have the same pixel (copied from frame 0)
    const frame1Pixel = await getPixelAtFrame(page, 10, 10, 1);
    expect(frame1Pixel.r).toBe(255);
  });

  test('drawing on frame 1 does not affect frame 0', async ({ tauriPage: page }) => {
    await drawPixel(page, 10, 10, '#ff0000');

    await page.locator('#btn-frame-add').click();
    // Draw a different pixel on frame 1
    await drawPixel(page, 20, 20, '#0000ff');

    // Frame 0 should only have the red pixel
    const f0_red = await getPixelAtFrame(page, 10, 10, 0);
    expect(f0_red.r).toBe(255);

    const f0_blue = await getPixelAtFrame(page, 20, 20, 0);
    expect(f0_blue.a).toBe(0);

    // Frame 1 should have both pixels (copied red + new blue)
    const f1_red = await getPixelAtFrame(page, 10, 10, 1);
    expect(f1_red.r).toBe(255);

    const f1_blue = await getPixelAtFrame(page, 20, 20, 1);
    expect(f1_blue.b).toBe(255);
  });

  test('delete frame removes it and falls back', async ({ tauriPage: page }) => {
    await page.locator('#btn-frame-add').click();
    let state = await getFrameState(page);
    expect(state.frameCount).toBe(2);

    await page.locator('#btn-frame-del').click();
    state = await getFrameState(page);
    expect(state.frameCount).toBe(1);
  });

  test('cannot delete the last frame', async ({ tauriPage: page }) => {
    await page.locator('#btn-frame-del').click();

    const state = await getFrameState(page);
    expect(state.frameCount).toBe(1);
  });

  test('navigating frames changes active frame index', async ({ tauriPage: page }) => {
    await page.locator('#btn-frame-add').click();
    await page.locator('#btn-frame-add').click();

    // Start at frame 2
    let state = await getFrameState(page);
    expect(state.activeFrame).toBe(2);

    // Move left
    await page.locator('#btn-frame-left').click();
    state = await getFrameState(page);
    expect(state.activeFrame).toBe(1);

    // Move left again
    await page.locator('#btn-frame-left').click();
    state = await getFrameState(page);
    expect(state.activeFrame).toBe(0);

    // Move left at frame 0 — should stay at 0
    await page.locator('#btn-frame-left').click();
    state = await getFrameState(page);
    expect(state.activeFrame).toBe(0);

    // Move right
    await page.locator('#btn-frame-right').click();
    state = await getFrameState(page);
    expect(state.activeFrame).toBe(1);
  });

  test('onion skin toggle changes state', async ({ tauriPage: page }) => {
    let state = await getFrameState(page);
    expect(state.onionSkin).toBe(false);

    await page.locator('#btn-onion').click();
    state = await getFrameState(page);
    expect(state.onionSkin).toBe(true);

    await page.locator('#btn-onion').click();
    state = await getFrameState(page);
    expect(state.onionSkin).toBe(false);
  });
});

import { test } from '../fixtures';
import { expect } from '@playwright/test';
import {
  waitForAppReady,
  drawPixel,
  getPixel,
  clickUndo,
  clickRedo,
  resetProject,
} from '../helpers';

// E2E regression tests for undo/redo functionality.

test.describe('Undo/Redo', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });

  test('undo restores the previous pixel state', async ({ tauriPage: page }) => {
    await drawPixel(page, 5, 5, '#ff0000');
    const drawn = await getPixel(page, 5, 5);
    expect(drawn.r).toBe(255);

    await clickUndo(page);

    const restored = await getPixel(page, 5, 5);
    expect(restored.a).toBe(0);
  });

  test('redo re-applies an undone change', async ({ tauriPage: page }) => {
    await drawPixel(page, 6, 6, '#00ff00');
    await clickUndo(page);

    const afterUndo = await getPixel(page, 6, 6);
    expect(afterUndo.a).toBe(0);

    await clickRedo(page);

    const afterRedo = await getPixel(page, 6, 6);
    expect(afterRedo.g).toBe(255);
    expect(afterRedo.a).toBe(255);
  });

  test('undo button is disabled when stack is empty', async ({ tauriPage: page }) => {
    // Fresh project — nothing to undo
    const disabled = await page.locator('#btn-undo').isDisabled();
    expect(disabled).toBe(true);
  });

  test('undo button enables after a draw', async ({ tauriPage: page }) => {
    await drawPixel(page, 1, 1, '#ffffff');
    const disabled = await page.locator('#btn-undo').isDisabled();
    expect(disabled).toBe(false);
  });

  test('undo/redo handles multiple sequential draws', async ({ tauriPage: page }) => {
    // Draw three distinct colored pixels
    await drawPixel(page, 10, 10, '#ff0000');
    await drawPixel(page, 20, 20, '#00ff00');
    await drawPixel(page, 30, 30, '#0000ff');

    // Undo twice — last two pixels should be transparent, first still red
    await clickUndo(page);
    await clickUndo(page);

    const p1 = await getPixel(page, 10, 10);
    expect(p1.r).toBe(255);

    const p2 = await getPixel(page, 20, 20);
    expect(p2.a).toBe(0);

    const p3 = await getPixel(page, 30, 30);
    expect(p3.a).toBe(0);

    // Redo twice — blue and green restored
    await clickRedo(page);
    await clickRedo(page);

    const p2Redone = await getPixel(page, 20, 20);
    expect(p2Redone.g).toBe(255);

    const p3Redone = await getPixel(page, 30, 30);
    expect(p3Redone.b).toBe(255);
  });

  test('undo restores a pixel erased by an overdraw', async ({ tauriPage: page }) => {
    await drawPixel(page, 15, 15, '#ff0000');
    // Overdraw with a different color — pushes a new undo entry
    await drawPixel(page, 15, 15, '#0000ff');
    const overdrawn = await getPixel(page, 15, 15);
    expect(overdrawn.b).toBe(255);

    await clickUndo(page);
    const restored = await getPixel(page, 15, 15);
    expect(restored.r).toBe(255);
    expect(restored.a).toBe(255);
  });
});
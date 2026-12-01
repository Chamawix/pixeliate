import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject } from '../helpers';

// Export: ONE universal spritesheet (PNG grid + the standard Aseprite / TexturePacker JSON-Array), no engine-specific
// format. The native save dialog cannot be driven, so the JSON builder is checked through window.__EXPORT__.sheetJson.

test.describe('Universal sheet export', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });
  test.afterEach(async ({ tauriPage: page }) => {
    await resetProject(page);
    await page.locator('.panel-tab[data-tab="layers"]').click();
  });

  async function twoTagsSprite(page: any) {
    // 6 frames of 64 px: tag "idle S" = frames 0-2, tag "hop S" = frames 3-5
    await page.evaluate(() => {
      const w: any = window;
      for (let i = 0; i < 5; i++) (document.getElementById('btn-frame-add') as HTMLElement).click();
      w.project.tags.push({ name: 'idle S', start: 0, end: 2, color: '#a6e3a1', fps: 8 });
      w.project.tags.push({ name: 'hop S', start: 3, end: 5, color: '#fab387', fps: 12 });
      w.project.frames[3].duration = 200;   // a frame's own duration wins over the tag's fps
    });
  }

  test('the dialog offers one universal sheet and always writes the JSON', async ({ tauriPage: page }) => {
    await page.locator('.menu-item[data-menu="file"]').click();
    await page.locator('#menu-dropdown .dd-item[data-i18n-key="menu.file.export_spritesheet"]').click();
    await expect(page.locator('#sheet-dialog')).toBeVisible();
    await expect(page.locator('#sheet-dialog')).toContainText('Universal sheet');
    // no engine-specific option: the hint may name the engines that read the standard JSON, nothing more
    await expect(page.locator('#sheet-dialog')).not.toContainText('SpriteFrames');
    await expect(page.locator('#sheet-dialog')).not.toContainText('.tres');
    await expect(page.locator('#sheet-json')).toBeChecked();
    await expect(page.locator('#sheet-json')).toBeDisabled();
    await page.locator('#sheet-cancel').click();
    await expect(page.locator('#sheet-dialog')).toBeHidden();
  });

  test('per-tag layout: one row per tag, the standard JSON-Array shape', async ({ tauriPage: page }) => {
    await twoTagsSprite(page);
    const j = await page.evaluate(() =>
      (window as any).__EXPORT__.sheetJson({
        usePerTag: true, cols: 3, fw: 64, fh: 64, scale: 1, sheetW: 192, sheetH: 128, fname: 'sheet',
      }),
    );
    expect(Array.isArray(j.frames)).toBe(true);
    expect(j.frames).toHaveLength(6);
    for (const f of j.frames) {
      expect(f).toEqual(
        expect.objectContaining({
          filename: expect.any(String),
          frame: expect.objectContaining({ x: expect.any(Number), y: expect.any(Number), w: 64, h: 64 }),
          rotated: false,
          trimmed: false,
          spriteSourceSize: { x: 0, y: 0, w: 64, h: 64 },
          sourceSize: { w: 64, h: 64 },
          duration: expect.any(Number),
        }),
      );
      expect(f.duration).toBeGreaterThan(0);
    }
    // row 0 = idle S (y 0), row 1 = hop S (y 64)
    expect(j.frames.slice(0, 3).map((f: any) => f.frame.y)).toEqual([0, 0, 0]);
    expect(j.frames.slice(3).map((f: any) => f.frame.y)).toEqual([64, 64, 64]);
    expect(j.frames.slice(0, 3).map((f: any) => f.frame.x)).toEqual([0, 64, 128]);
    expect(j.meta).toEqual(
      expect.objectContaining({ app: 'Pixeliate', image: 'sheet.png', format: 'RGBA8888', size: { w: 192, h: 128 }, scale: '1' }),
    );
    expect(j.meta.frameTags).toEqual([
      { name: 'idle S', from: 0, to: 2, direction: 'forward' },
      { name: 'hop S', from: 3, to: 5, direction: 'forward' },
    ]);
    // a frame's own duration, else the tag's fps (8 fps = 125 ms)
    expect(j.frames[0].duration).toBe(125);
    expect(j.frames[3].duration).toBe(200);
  });

  test('the JSON is also written for the grid layout (not only per-tag rows)', async ({ tauriPage: page }) => {
    await twoTagsSprite(page);
    const j = await page.evaluate(() =>
      (window as any).__EXPORT__.sheetJson({
        usePerTag: false, cols: 3, fw: 64, fh: 64, scale: 1, sheetW: 192, sheetH: 128, fname: 'grid',
      }),
    );
    expect(j.frames).toHaveLength(6);
    expect(j.frames[4].frame).toEqual({ x: 64, y: 64, w: 64, h: 64 });
    expect(j.meta.frameTags.map((t: any) => [t.name, t.from, t.to])).toEqual([
      ['idle S', 0, 2],
      ['hop S', 3, 5],
    ]);
  });

  test('the scale multiplies positions and sizes', async ({ tauriPage: page }) => {
    await twoTagsSprite(page);
    const j = await page.evaluate(() =>
      (window as any).__EXPORT__.sheetJson({
        usePerTag: true, cols: 3, fw: 64, fh: 64, scale: 2, sheetW: 384, sheetH: 256, fname: 's2',
      }),
    );
    expect(j.frames[1].frame).toEqual({ x: 128, y: 0, w: 128, h: 128 });
    expect(j.frames[1].sourceSize).toEqual({ w: 128, h: 128 });
    expect(j.meta.size).toEqual({ w: 384, h: 256 });
  });
});

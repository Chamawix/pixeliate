import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject } from '../helpers';
import path from 'path';
import { fileURLToPath } from 'url';

// E2E tests for the sprite-sequence importer and the blob outputs (the Créer tab is tested in creer.spec.ts). GPU-free: the interpret job runs with the "rules" engine (no
// llama-server, no model), the guide job only reads a PNG, and load_sprites
// only reads PNG files. The blob_monster chain (Krea2) is NEVER started here.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(__dirname, '../../..'); // pixeliate/e2e/tests -> repo root
const BLOB_IDLE_SPRITES = path.join(
  REPO,
  'experiments/pixel_readability/out/idol_probe/blob_acid/final_v2/idle/sprites',
);

type SpriteState = {
  width: number;
  height: number;
  frames: number;
  tags: string[];
  layers: string[];
};

async function readSpriteState(page: any): Promise<SpriteState> {
  return page.evaluate(() => ({
    width: (window as any).CANVAS_W,
    height: (window as any).CANVAS_H,
    frames: (window as any).project.frames.length,
    tags: (window as any).project.tags.map((t: any) => t.name),
    layers: (window as any).project.layers.map((l: any) => l.name),
  }));
}

test.describe('Creature tab', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });

  // Leave the right panel on Layers: later spec files click the layer buttons.
  test.afterEach(async ({ tauriPage: page }) => {
    await resetProject(page);
    await page.locator('.panel-tab[data-tab="layers"]').click();
  });

  test('the File menu opens the sprite-sequence importer', async ({ tauriPage: page }) => {
    await page.locator('.menu-item[data-menu="file"]').click();
    const item = page.locator('#menu-dropdown .dd-item[data-i18n-key="menu.file.import_sequence"]');
    await expect(item).toBeVisible();
    await item.click();

    await expect(page.locator('#import-seq-dialog')).toBeVisible();
    await expect(page.locator('#import-seq-path')).toBeVisible();
    await expect(page.locator('#import-seq-clip')).toBeVisible();

    // Close it again: an open overlay would block every later spec.
    await page.locator('#import-seq-cancel').click();
    await expect(page.locator('#import-seq-dialog')).toBeHidden();
  });
});

test.describe('Creature pipeline (CPU only)', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });

  // The imports leave a 128 px document with up to 256 frames: put a small
  // empty project back so the next spec files start from their usual state.
  test.afterEach(async ({ tauriPage: page }) => {
    await resetProject(page);
    await page.locator('.panel-tab[data-tab="layers"]').click();
  });

  test('importing an existing output gives 128 frames, 8 tags and one shared layer', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(180_000);

    const res = await page.evaluate(
      (p) => (window as any).executeCommand('import_sprites', { path: p, clip: 'idle' }),
      BLOB_IDLE_SPRITES,
    );
    expect(res.status).toBe('ok');
    expect(res.frames).toBe(128);
    expect(res.tags.length).toBe(8);

    const state = await readSpriteState(page);
    expect(state.width).toBe(128);
    expect(state.height).toBe(128);
    expect(state.frames).toBe(128);
    expect(state.tags).toEqual([
      'idle S',
      'idle SE',
      'idle E',
      'idle NE',
      'idle N',
      'idle NW',
      'idle W',
      'idle SW',
    ]);
    // ONE shared layer for the 128 frames — never one layer per frame.
    expect(state.layers).toContain('Sprites idle');
    expect(state.layers.length).toBe(2); // "Layer 1" + "Sprites idle"
  });

  test('the imported frames are editable pixels, not a flat picture', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(180_000);

    await page.evaluate(
      (p) => (window as any).executeCommand('import_sprites', { path: p, clip: 'idle' }),
      BLOB_IDLE_SPRITES,
    );

    // Frame 1 (direction S, frame 0) must carry real pixels, and the other
    // directions must live in their own frames — one shared layer.
    const painted = await page.evaluate(() => {
      const project = (window as any).project;
      const layer = project.layers.findIndex((l: any) => l.name === 'Sprites idle');
      const count = (frameIdx: number) => {
        const buf = project.frames[frameIdx].layerPixels[layer];
        let n = 0;
        for (let i = 3; i < buf.length; i += 4) if (buf[i] !== 0) n++;
        return n;
      };
      return {
        layer,
        frame0: count(0),
        frame1: count(1),
        last: count(project.frames.length - 1),
        layerCount: project.layers.length,
        layerPixelCount: project.frames[0].layerPixels.length,
      };
    });

    expect(painted.layer).toBeGreaterThanOrEqual(0);
    expect(painted.frame0).toBeGreaterThan(0); // the blob is actually drawn
    expect(painted.frame1).toBeGreaterThan(0);
    expect(painted.last).toBeGreaterThan(0);
    expect(painted.layerCount).toBe(2);
    // Every frame keeps one buffer per layer — the layer is shared.
    expect(painted.layerPixelCount).toBe(2);
  });

  test('the second clip is appended next to the first one', async ({ tauriPage: page }) => {
    test.setTimeout(180_000);

    const hop = path.join(
      REPO,
      'experiments/pixel_readability/out/idol_probe/blob_acid/final_v2/hop/sprites',
    );
    await page.evaluate(
      (p) => (window as any).executeCommand('import_sprites', { path: p, clip: 'idle' }),
      BLOB_IDLE_SPRITES,
    );
    await page.evaluate(
      (p) => (window as any).executeCommand('import_sprites', { path: p, clip: 'hop' }),
      hop,
    );

    const state = await readSpriteState(page);
    expect(state.frames).toBe(256);
    expect(state.tags.length).toBe(16);
    expect(state.tags[0]).toBe('idle S');
    expect(state.tags[8]).toBe('hop S');
    expect(state.layers).toContain('Sprites idle');
    expect(state.layers).toContain('Sprites hop');
  });

  test('pipeline_status answers through the command bus', async ({ tauriPage: page }) => {
    const res = await page.evaluate(() => (window as any).executeCommand('pipeline_status', {}));
    expect(res.status).toBe('ok');
    expect(Array.isArray(res.jobs)).toBe(true);
  });

  test('list_outputs lists the real outputs on disk', async ({ tauriPage: page }) => {
    test.setTimeout(120_000);
    const outputs = await page.evaluate(() => (window as any).__CREATURE__.listOutputs());

    expect(Array.isArray(outputs)).toBe(true);
    expect(outputs.length).toBeGreaterThan(0);
    const names: string[] = outputs.map((o: any) => o.name);
    expect(names.some((n) => n.includes('blob acide'))).toBe(true);

    // Each clip points at a real sprites folder.
    const blob = outputs.find((o: any) => o.name.includes('blob acide'));
    expect(blob.clips.length).toBeGreaterThan(0);
    expect(blob.clips[0].dirs.length).toBe(8);
    expect(blob.clips[0].frames).toBe(16);
  });
});

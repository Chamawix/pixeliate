import { test } from '../fixtures';
import { expect } from '@playwright/test';
import {
  waitForAppReady,
  resetProject,
  drawPixel,
  dragOnCanvas,
  setTool,
  getLayerState,
  getPixelAtLayer,
  clickUndo,
} from '../helpers';
import path from 'path';
import fs from 'fs';
import { fileURLToPath } from 'url';

// E2E tests for the RETOUCH archetype (docs/pixeliate-workflow-standard.md, archetype « retouch »):
//   • each AI button of the editor (inpaint, enlarge, remove background) sends the right engine, the picture
//     and the mask to run_archetype, as a job of the queue;
//   • the result lands in a NEW layer (the original layer is not overwritten), and one undo removes it;
//   • with « Outils IA hérités (torch) » off (the default) the old AI panel and the model manager are hidden;
//   • Mes créations shows the Retouche card: one select per tool, each one listing its workflows.
//
// GPU-free: the job is faked with __CREER__.setFakeJob('run_archetype', …); the fake draws its picture in the page.
// Screenshots (1280 × 650) go to docs/integration-2026-11-27/retouch/.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(__dirname, '../../..');
const OUT_DIR = path.join(REPO, 'docs/integration-2026-11-27/retouch');

const RETOUCH_ENGINES = [
  {
    id: 'krea2_q2', archetype: 'image',
    label: { en: 'Krea2 Q2_K (local)', fr: 'Krea2 Q2_K (local)', es: 'Krea2 Q2_K (local)' },
    source: 'builtin', status: 'installed', missing: [], models: [], minutes: 5, params: [], notes: {},
  },
  {
    id: 'retouch_inpaint_sd15', archetype: 'retouch', tool: 'inpaint',
    label: { en: 'Inpaint, SD1.5 (retouch)', fr: 'Remplir une zone, SD1.5 (retouche)', es: 'Rellenar una zona, SD1.5 (retoque)' },
    source: 'builtin', status: 'installed', missing: [], models: [], minutes: 1, params: [],
    notes: { en: 'Repaints the white area.', fr: 'Repeint la zone blanche.', es: 'Repinta la zona blanca.' },
  },
  {
    id: 'user_fill', archetype: 'retouch', tool: 'inpaint',
    label: { en: 'My fill', fr: 'Mon remplissage', es: 'Mi relleno' },
    source: 'user', status: 'installed', missing: [], models: [], minutes: 3, params: [], notes: {},
  },
  {
    id: 'retouch_upscale_nearest', archetype: 'retouch', tool: 'upscale',
    label: { en: 'Enlarge, nearest (retouch)', fr: 'Agrandir, nearest (retouche)', es: 'Ampliar, nearest (retoque)' },
    source: 'builtin', status: 'installed', missing: [], models: [], minutes: 0.1, params: [],
    notes: { en: 'No model.', fr: 'Sans modèle.', es: 'Sin modelo.' },
  },
  {
    id: 'retouch_remove_bg', archetype: 'retouch', tool: 'remove_background',
    label: { en: 'Remove background (retouch)', fr: 'Retirer le fond (retouche)', es: 'Quitar el fondo (retoque)' },
    source: 'builtin', status: 'installed', missing: [], models: [], minutes: 0.1, params: [],
    notes: { en: 'No model.', fr: 'Sans modèle.', es: 'Sin modelo.' },
  },
];

const ARCHETYPES = ['image', 'views', 'animation', 'creature', 'retouch'];

const FLOWS = {
  image: { draw: 'krea2_q2' },
  monster: { draw: 'krea2_q2' },
  character: { draw: 'krea2_q2' },
  animate: { animate: null },
  archetypes: { image: 'krea2_q2', views: null, animation: null, creature: null, retouch: null },
  retouch: { inpaint: 'retouch_inpaint_sd15', upscale: 'retouch_upscale_nearest', remove_background: 'retouch_remove_bg' },
};

/** The registry of the retouch tools, and the recorded saves of the flows. */
async function fakeRegistry(page: any) {
  await page.evaluate(
    ({ engines, archetypes, flows }: { engines: any[]; archetypes: string[]; flows: any }) => {
      const w = window as any;
      w.__SAVED_FLOWS__ = [];
      w.__CREER__.setFakeJob('engines_list', { engines, archetypes });
      w.__CREER__.setFakeJob('flows_get', { flows, archetypes });
      w.__CREER__.setFakeJob('flows_save', (params: any) => {
        w.__SAVED_FLOWS__.push(params);
        return { saved: true, flows: params.flows };
      });
    },
    { engines: RETOUCH_ENGINES, archetypes: ARCHETYPES, flows: FLOWS },
  );
  await page.evaluate(() => (window as any).__CREER__.reloadEngines());
}

/** The fake run_archetype: it records what it was sent, and answers with a picture of its own. */
async function fakeRetouchJob(page: any, picture: { w: number; h: number; colour: string; clearCorner?: boolean }) {
  await page.evaluate((spec: any) => {
    const w = window as any;
    w.__RT__ = [];
    w.__CREER__.setFakeJob('run_archetype', (params: any) => {
      w.__RT__.push({
        engine: params.engine,
        hasPng: typeof params.png_b64 === 'string' && params.png_b64.length > 0,
        hasMask: typeof params.mask_b64 === 'string' && params.mask_b64.length > 0,
        params: params.params || null,
      });
      const c = document.createElement('canvas');
      c.width = spec.w;
      c.height = spec.h;
      const g = c.getContext('2d') as CanvasRenderingContext2D;
      g.fillStyle = spec.colour;
      g.fillRect(0, 0, spec.w, spec.h);
      if (spec.clearCorner) g.clearRect(0, 0, 1, 1);
      return { status: 'ok', png_b64: c.toDataURL('image/png').split(',')[1], width: spec.w, height: spec.h };
    });
  }, picture);
}

/** The AI menu, the item of the editor's tool (the same clicks as a user). */
async function runFromAiMenu(page: any, itemKey: string) {
  await page.locator('[data-menu="ai"]').click();
  await page.locator(`#menu-dropdown .dd-item[data-i18n-key="${itemKey}"]`).click();
}

const canvasWidth = (page: any) =>
  page.evaluate(() => (document.getElementById('pixel-canvas') as HTMLCanvasElement).width);

async function shot(page: any, name: string) {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  await page.screenshot({ path: path.join(OUT_DIR, name), clip: { x: 0, y: 0, width: 1280, height: 650 } });
}

test.describe('Retouch (archetype « retouch »)', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
    // the setting is off by default: the tests start from it
    await page.evaluate(() => { try { localStorage.removeItem('pixeliate.legacyTools'); } catch (e) { /* no storage */ } });
  });

  test('inpaint sends the engine, the picture and the mask; the result is a new layer; undo removes it', async ({ tauriPage: page }) => {
    await drawPixel(page, 20, 20, '#ff0000');
    await setTool(page, 'rect-select');
    await dragOnCanvas(page, { x: 10, y: 10 }, { x: 40, y: 40 });   // the selection is the mask
    const before = await getLayerState(page);
    await fakeRetouchJob(page, { w: 64, h: 64, colour: '#0000ff' });

    await runFromAiMenu(page, 'menu.ai.inpaint_area');

    await expect.poll(async () => (await getLayerState(page)).layerCount, { timeout: 30_000 }).toBe(before.layerCount + 1);
    const sent = await page.evaluate(() => (window as any).__RT__);
    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({ engine: 'retouch_inpaint_sd15', hasPng: true, hasMask: true });

    const after = await getLayerState(page);
    const fresh = after.activeLayer;
    expect(fresh).toBe(before.layerCount);                     // the new layer is the active one, on top
    expect(after.layerNames[fresh]).toContain('Retouch');
    // inside the mask: the new picture; outside it: nothing is written in the new layer
    expect(await getPixelAtLayer(page, 20, 20, fresh)).toMatchObject({ r: 0, g: 0, b: 255, a: 255 });
    expect((await getPixelAtLayer(page, 50, 50, fresh)).a).toBe(0);
    // the original layer is untouched
    expect(await getPixelAtLayer(page, 20, 20, 0)).toMatchObject({ r: 255, g: 0, b: 0, a: 255 });

    await shot(page, 'inpaint-result-layer.png');

    await clickUndo(page);
    await expect.poll(async () => (await getLayerState(page)).layerCount, { timeout: 10_000 }).toBe(before.layerCount);
    expect(await getPixelAtLayer(page, 20, 20, 0)).toMatchObject({ r: 255, g: 0, b: 0, a: 255 });
  });

  test('inpaint without any painted area asks for one and sends nothing', async ({ tauriPage: page }) => {
    await fakeRetouchJob(page, { w: 64, h: 64, colour: '#0000ff' });
    const before = await getLayerState(page);
    await runFromAiMenu(page, 'menu.ai.inpaint_area');
    await page.waitForTimeout(800);
    expect((await page.evaluate(() => (window as any).__RT__)) || []).toHaveLength(0);
    expect((await getLayerState(page)).layerCount).toBe(before.layerCount);
  });

  test('enlarge sends the factor, the canvas grows, the enlarged picture is a new layer; undo gives the size back', async ({ tauriPage: page }) => {
    await drawPixel(page, 5, 5, '#00ff00');
    const before = await getLayerState(page);
    await fakeRetouchJob(page, { w: 128, h: 128, colour: '#ffaa00' });

    await runFromAiMenu(page, 'menu.ai.upscale');

    await expect.poll(() => canvasWidth(page), { timeout: 30_000 }).toBe(128);
    const sent = await page.evaluate(() => (window as any).__RT__);
    expect(sent[0]).toMatchObject({ engine: 'retouch_upscale_nearest', hasPng: true, hasMask: false });
    expect(sent[0].params).toEqual({ factor: 2 });
    const after = await getLayerState(page);
    expect(after.layerCount).toBe(before.layerCount + 1);
    expect(after.layerNames[after.activeLayer]).toContain('Enlarge');
    expect(await getPixelAtLayer(page, 100, 100, after.activeLayer)).toMatchObject({ r: 255, g: 170, b: 0, a: 255 });

    await clickUndo(page);
    await expect.poll(() => canvasWidth(page), { timeout: 10_000 }).toBe(64);
    expect((await getLayerState(page)).layerCount).toBe(before.layerCount);
  });

  test('remove background: the new layer has its corner transparent', async ({ tauriPage: page }) => {
    const before = await getLayerState(page);
    await fakeRetouchJob(page, { w: 64, h: 64, colour: '#3c8c3c', clearCorner: true });

    await runFromAiMenu(page, 'menu.ai.remove_bg');

    await expect.poll(async () => (await getLayerState(page)).layerCount, { timeout: 30_000 }).toBe(before.layerCount + 1);
    const sent = await page.evaluate(() => (window as any).__RT__);
    expect(sent[0]).toMatchObject({ engine: 'retouch_remove_bg', hasPng: true, hasMask: false });
    const fresh = (await getLayerState(page)).activeLayer;
    expect((await getPixelAtLayer(page, 0, 0, fresh)).a).toBe(0);
    expect((await getPixelAtLayer(page, 30, 30, fresh)).a).toBe(255);
  });

  test('with the legacy setting off the old AI panel and the model manager are hidden; the setting brings them back', async ({ tauriPage: page }) => {
    await expect(page.locator('#tab-ai-btn')).toBeHidden();
    await expect(page.locator('#tab-ai')).toBeHidden();
    await expect(page.locator('#btn-model-manager')).toBeHidden();
    await expect(page.locator('#setup-wizard')).toBeHidden();
    await expect(page.locator('body')).not.toHaveClass(/legacy-tools-on/);

    await page.locator('#btn-preferences').click();
    await page.locator('.prefs-tab[data-tab="general"]').click();
    await page.locator('#prefs-legacy').check();
    await expect(page.locator('#tab-ai-btn')).toBeVisible();
    await expect(page.locator('#btn-model-manager')).toBeVisible();

    // back to the default, so the other tests start clean
    await page.locator('#prefs-legacy').uncheck();
    await expect(page.locator('#tab-ai-btn')).toBeHidden();
    await expect(page.locator('#btn-model-manager')).toBeHidden();
    await page.locator('#prefs-close').click();
    await expect(page.locator('#prefs-modal')).toBeHidden();
  });

  test('Mes créations shows the Retouche card: one select per tool, its workflows only; a choice is saved', async ({ tauriPage: page }) => {
    await fakeRegistry(page);
    await page.locator('#btn-preferences').click();
    await page.locator('.prefs-tab[data-tab="creations"]').click();

    const card = page.locator('.creation-card[data-archetype="retouch"]');
    await expect(card).toBeVisible();
    await expect(card.locator('.retouch-tool-select')).toHaveCount(3);
    await expect(page.locator('.prefs-creations .creation-card')).toHaveCount(5);
    const values = (tool: string) => card.locator(`select[data-tool="${tool}"] option`).evaluateAll((o: any[]) => o.map((x) => x.value));
    expect(await values('inpaint')).toEqual(['retouch_inpaint_sd15', 'user_fill']);
    expect(await values('upscale')).toEqual(['retouch_upscale_nearest']);
    expect(await values('remove_background')).toEqual(['retouch_remove_bg']);
    await expect(card.locator('select[data-tool="inpaint"]')).toHaveValue('retouch_inpaint_sd15');

    await card.locator('select[data-tool="inpaint"]').selectOption('user_fill');
    await expect.poll(() => page.evaluate(() => (window as any).__SAVED_FLOWS__.length), { timeout: 15_000 }).toBeGreaterThan(0);
    const saved = await page.evaluate(() => (window as any).__SAVED_FLOWS__.slice(-1)[0]);
    expect(saved.flows.retouch).toEqual({
      inpaint: 'user_fill', upscale: 'retouch_upscale_nearest', remove_background: 'retouch_remove_bg',
    });
    expect(saved.flows.archetypes.image).toBe('krea2_q2');

    fs.mkdirSync(OUT_DIR, { recursive: true });
    await card.scrollIntoViewIfNeeded();
    await shot(page, 'mes-creations-retouche.png');
  });
});

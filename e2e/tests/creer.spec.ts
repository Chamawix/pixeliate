import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject } from '../helpers';
import path from 'path';
import { fileURLToPath } from 'url';

// E2E tests for the chat-first "Créer" tab, its plan card, the job queue and the generation jobs.
// GPU-free: interpret runs with the "rules" engine (the fixtures pin it), `guide` only reads a PNG, and the
// generation jobs run for real in PIXELIATE_FAKE_GPU_JOBS=1 mode (globalSetup): the painting step answers with
// an existing result, everything around it (body choice, pixelisation, import) is the real code.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(__dirname, '../../..');
const BLOB_IDLE_SPRITES = path.join(
  REPO,
  'experiments/pixel_readability/out/idol_probe/blob_acid/final_v2/idle/sprites',
);
const DIRS = ['S', 'SE', 'E', 'NE', 'N', 'NW', 'W', 'SW'];

async function sprite(page: any) {
  return page.evaluate(() => ({
    frames: (window as any).project.frames.length,
    tags: (window as any).project.tags.map((t: any) => t.name),
    layers: (window as any).project.layers.map((l: any) => l.name),
    w: (window as any).CANVAS_W,
  }));
}

const jobStatuses = (page: any) =>
  page.evaluate(() => (window as any).__CREER__.jobs.map((j: any) => j.status));

async function ask(page: any, text: string) {
  await page.locator('.panel-tab[data-tab="creer"]').click();
  await page.fill('#creer-input', text);
  await page.locator('#creer-send').click();
  await expect(page.locator('#plan-card')).toBeVisible({ timeout: 60_000 });
}

async function hasGeneratedLayer(page: any) {
  return (await sprite(page)).layers.some((n: string) => n.includes('✨'));
}

test.describe('Créer tab', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });
  test.afterEach(async ({ tauriPage: page }) => {
    await resetProject(page);
    await page.locator('.panel-tab[data-tab="layers"]').click();
  });

  test('the tab exposes the flow list, the Simple/Avancé switch and the chat', async ({ tauriPage: page }) => {
    await page.locator('.panel-tab[data-tab="creer"]').click();
    await expect(page.locator('#creer-flow')).toBeVisible();
    const flows = await page.locator('#creer-flow option').evaluateAll((o: any[]) => o.map((x) => x.value));
    expect(flows).toEqual(['monster', 'character', 'image', 'animate', 'variant', 'tileset']);
    await expect(page.locator('#creer-input')).toBeVisible();
    await expect(page.locator('#creer-send')).toBeVisible();
    // Avancé exists only in this tab: it shows the engines, Simple hides them.
    await expect(page.locator('#creer-advanced')).toBeHidden();
    await page.locator('#creer-mode [data-mode="advanced"]').click();
    await expect(page.locator('#creer-advanced')).toBeVisible();
    await page.locator('#creer-mode [data-mode="simple"]').click();
    await expect(page.locator('#creer-advanced')).toBeHidden();
  });

  test('a blob request gets a plan card and nothing is launched before Lancer', async ({ tauriPage: page }) => {
    test.setTimeout(120_000);
    await ask(page, 'un blob acide');
    await expect(page.locator('#creer-log')).toContainText('slime');
    await expect(page.locator('#creer-log')).toContainText('acide');
    await expect(page.locator('#creer-flow')).toHaveValue('monster');
    await expect(page.locator('#plan-launch')).toBeEnabled();
    await expect(page.locator('#plan-night')).toBeEnabled();
    expect(await page.evaluate(() => (window as any).__CREER__.jobs.length)).toBe(0);
  });

  test('a species with no animated chain is told so and gets a still image', async ({ tauriPage: page }) => {
    test.setTimeout(120_000);
    await ask(page, 'un rat de glace');
    await expect(page.locator('#creer-log')).toContainText('no animated chain');
    await expect(page.locator('#creer-flow')).toHaveValue('image');
  });

  test('two subjects in one message: the second is announced and offered next, never dropped', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(180_000);
    await ask(page, 'un rat de glace et une épée de feu');
    await expect(page.locator('#creer-log')).toContainText('2 subjects');
    const next = page.locator('.plan-next-btn').last();
    await expect(next).toContainText('une épée de feu');
    await next.click();
    await expect(page.locator('#creer-log .plan-card')).toHaveCount(2, { timeout: 60_000 });
    // a description with "et" inside one subject is NOT split
    await ask(page, 'une magicienne en robe bleue et blanche');
    await expect(page.locator('.plan-next-btn')).toHaveCount(1);
  });

  test('the animate flow asks for a drawing on the active layer before it plans anything', async ({
    tauriPage: page,
  }) => {
    await page.locator('.panel-tab[data-tab="creer"]').click();
    await page.evaluate(() => (window as any).__CREER__.setFlow('animate'));
    await page.fill('#creer-input', 'fais-le marcher');
    await page.locator('#creer-send').click();
    await expect(page.locator('#creer-log')).toContainText('active layer is empty', { timeout: 60_000 });
    // no plan, no job: there is nothing to animate yet
    await expect(page.locator('#plan-card')).toHaveCount(0);
    expect(await page.evaluate(() => (window as any).__CREER__.jobs.length)).toBe(0);
  });

  test('a still image is generated, pixelised and imported as a ✨ layer (real job, GPU step faked)', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(180_000);
    await page.locator('.panel-tab[data-tab="creer"]').click();
    await page.evaluate(() => (window as any).__CREER__.setFlow('image'));
    await ask(page, 'une magicienne en robe bleue');
    await page.locator('#plan-launch').click();

    await expect.poll(() => hasGeneratedLayer(page), { timeout: 120_000 }).toBe(true);
    const st = await sprite(page);
    expect(st.w).toBe(128);
    expect(st.tags.some((t: string) => t.startsWith('image'))).toBe(true);
    // imported once: one frame for the picture (the preview must not add a second copy)
    expect(st.frames).toBe(1);
    await expect.poll(() => jobStatuses(page), { timeout: 30_000 }).toContain('done');
  });

  test('a character: the clay guide is shown in the chat, Oui paints the 8 directions', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(240_000);
    await page.locator('.panel-tab[data-tab="creer"]').click();
    await page.evaluate(() => (window as any).__CREER__.setFlow('character'));
    await ask(page, 'un chevalier en armure');
    await page.locator('#plan-launch').click();

    const card = page.locator('.plan-shape').last();
    await expect(card.locator('img')).toBeVisible({ timeout: 120_000 });
    await card.locator('[data-shape="yes"]').click();

    await expect.poll(() => hasGeneratedLayer(page), { timeout: 180_000 }).toBe(true);
    const st = await sprite(page);
    expect(st.frames).toBeGreaterThanOrEqual(8);
    for (const d of DIRS) {
      expect(st.tags, `direction ${d}`).toContain(`vues ${d}`);
    }
  });

  test('"Refaire la forme" stops the run before any painting', async ({ tauriPage: page }) => {
    test.setTimeout(240_000);
    await page.locator('.panel-tab[data-tab="creer"]').click();
    await page.evaluate(() => (window as any).__CREER__.setFlow('character'));
    await ask(page, 'un chevalier en armure');
    await page.locator('#plan-launch').click();
    const card = page.locator('.plan-shape').last();
    await expect(card.locator('img')).toBeVisible({ timeout: 120_000 });
    await card.locator('[data-shape="no"]').click();
    await page.waitForTimeout(1500);
    expect(await hasGeneratedLayer(page)).toBe(false);
  });

  test('the night queue keeps a job waiting and it can be cancelled from the popover', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(120_000);
    await page.locator('.panel-tab[data-tab="creer"]').click();
    await page.evaluate(() => (window as any).__CREER__.setFlow('image'));
    await ask(page, 'un rat de glace');
    await page.locator('#plan-night').click();
    await expect.poll(() => jobStatuses(page), { timeout: 10_000 }).toContain('night');

    await page.locator('#status-jobs').click();
    await expect(page.locator('#jobs-popover')).toBeVisible();
    await page.locator('#jobs-list .job-cancel').first().click();
    await expect.poll(() => jobStatuses(page), { timeout: 10_000 }).toContain('cancel');
  });

  test('Qualité measures a real animation', async ({ tauriPage: page }) => {
    test.setTimeout(180_000);
    await page.evaluate(
      (p) => (window as any).executeCommand('import_sprites', { path: p, clip: 'idle' }),
      BLOB_IDLE_SPRITES,
    );
    await page.locator('.panel-tab[data-tab="quality"]').click();
    await expect(page.locator('#quality-body .qm-value').first()).toBeVisible();
    const colours = Number((await page.locator('#quality-body .qm-value').first().innerText()).trim());
    expect(colours).toBeGreaterThan(1);
    await expect(page.locator('#quality-scope')).toBeVisible();
    await expect(page.locator('#quality-clean')).toBeVisible();
  });
});

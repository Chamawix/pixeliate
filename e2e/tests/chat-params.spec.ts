import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject } from '../helpers';

// E2E tests for the NUMBERS OF THE REQUEST that set the params of the engine
// (standard v2 §4: "a knight, 16 colours, 8 frames"):
//   • « 16 couleurs » / « 16 colours » set `colours`, « 8 frames » / « 8 images » set `frames`,
//     when the chosen workflow has those params (int / float only),
//   • the plan card says so in one line ("From your request: …"),
//   • a number outside the bounds is refused with its reason, the default is sent,
//   • the request wins over the values remembered in Créer › Avancé,
//   • a request without numbers changes nothing.
//
// GPU-free: the interpreter and the job are faked (__CREER__.setFakeJob).

const SPRITE = {
  id: 'user_sprite',
  archetype: 'creature',
  label: { en: 'Sprite maker', fr: 'Fabrique de sprites', es: 'Fabricante de sprites' },
  source: 'user',
  status: 'installed',
  missing: [],
  models: [],
  minutes: 9,
  notes: {},
  params: [
    { id: 'colours', label: { en: 'Colours', fr: 'Couleurs', es: 'Colores' }, type: 'int', min: 4, max: 64, default: 32, input: 'value' },
    { id: 'frames', label: { en: 'Frames', fr: 'Images', es: 'Fotogramas' }, type: 'int', min: 4, max: 24, default: 16, input: 'value' },
  ],
};

const FLOWS = {
  monster: { draw: 'user_sprite' },
  character: { draw: 'user_sprite' },
  image: { draw: 'user_sprite' },
  animate: { animate: 'user_sprite' },
  archetypes: { image: null, views: null, animation: null, creature: 'user_sprite' },
};

/** The registry the tests run on: the sprite maker is the creature workflow. */
async function fakeRegistry(page: any) {
  await page.evaluate(
    ({ engines, flows }: { engines: any[]; flows: any }) => {
      const w = window as any;
      w.__CREER__.setFakeJob('engines_list', { engines, archetypes: ['image', 'views', 'animation', 'creature'] });
      w.__CREER__.setFakeJob('flows_get', { flows, archetypes: ['image', 'views', 'animation', 'creature'] });
      w.__CREER__.setFakeJob('flows_save', (params: any) => ({ saved: true, flows: params.flows }));
      w.__CREER__.setFakeJob('run_archetype', (params: any) => {
        w.__RUN__ = params;
        return { out_dir: 'C:/fake/sprite', archetype: 'creature', clips: [], engine: params.engine };
      });
      w.__RUN__ = null;
    },
    { engines: [SPRITE], flows: FLOWS },
  );
  await page.evaluate(() => (window as any).__CREER__.reloadEngines());
}

/** Ask Créer for a monster (the creature archetype), then wait for its plan card. */
async function askMonster(page: any, text: string) {
  await page.evaluate(() => {
    (window as any).__CREER__.setFakeJob('interpret', { kind: 'monstre', species: 'slime', element: 'none' });
  });
  await page.locator('.panel-tab[data-tab="creer"]').click();
  await page.evaluate(() => (window as any).__CREER__.setFlow('monster'));
  await page.fill('#creer-input', text);
  await page.locator('#creer-send').click();
  await expect(page.locator('#plan-card')).toContainText(text, { timeout: 60_000 });
}

async function launchAndReadRun(page: any) {
  await page.locator('#plan-launch').click();
  await expect.poll(() => page.evaluate(() => (window as any).__RUN__?.engine ?? null)).toBe('user_sprite');
  return page.evaluate(() => (window as any).__RUN__);
}

test.describe('The numbers of the request set the params of the workflow', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
    await page.evaluate(() => {
      try { localStorage.removeItem('pixeliate.params.user_sprite'); } catch (e) { /* no storage */ }
    });
    await fakeRegistry(page);
  });

  test.afterEach(async ({ tauriPage: page }) => {
    await resetProject(page);
    await page.locator('.panel-tab[data-tab="layers"]').click();
  });

  test('« 16 couleurs, 8 frames » sets colours and frames, the plan says so, and the run sends them', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(120_000);
    await askMonster(page, 'un chevalier, 16 couleurs, 8 frames');

    // one line says where the numbers come from, and the summary shows them
    await expect(page.locator('#plan-card .plan-request')).toContainText('From your request: Colours 16 · Frames 8');
    await expect(page.locator('#plan-card .plan-params').first()).toContainText('16 colours');
    await expect(page.locator('#plan-card .plan-params').first()).toContainText('8 frames');

    const run = await launchAndReadRun(page);
    expect(run.description).toBe('un chevalier, 16 couleurs, 8 frames');
    expect(run.params).toEqual({ colours: 16, frames: 8 });
  });

  test('English numbers work too: « a knight, 16 colours, 8 frames »', async ({ tauriPage: page }) => {
    test.setTimeout(120_000);
    await askMonster(page, 'a knight, 16 colours, 8 frames');
    await expect(page.locator('#plan-card .plan-request')).toContainText('Colours 16');
    const run = await launchAndReadRun(page);
    expect(run.params).toEqual({ colours: 16, frames: 8 });
  });

  test('a number outside the bounds is not applied: the plan says why, the default is sent', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(120_000);
    await askMonster(page, 'un chevalier, 100 couleurs');
    await expect(page.locator('#plan-card .plan-request')).toContainText('Not applied:');
    await expect(page.locator('#plan-card .plan-request')).toContainText('between 4 and 64');
    // the summary keeps the default
    await expect(page.locator('#plan-card .plan-params').first()).toContainText('32 colours');

    const run = await launchAndReadRun(page);
    expect(run.params).toEqual({ colours: 32, frames: 16 });
  });

  test('a request without numbers changes nothing', async ({ tauriPage: page }) => {
    test.setTimeout(120_000);
    await askMonster(page, 'un chevalier en armure');
    await expect(page.locator('#plan-card .plan-request')).toHaveCount(0);
    const run = await launchAndReadRun(page);
    expect(run.params).toEqual({ colours: 32, frames: 16 });
  });

  test('the request wins over the values remembered in Créer › Avancé', async ({ tauriPage: page }) => {
    test.setTimeout(120_000);
    await page.evaluate(() => {
      localStorage.setItem('pixeliate.params.user_sprite', JSON.stringify({ colours: 8, frames: 12 }));
    });
    await page.locator('.panel-tab[data-tab="creer"]').click();
    await page.evaluate(() => (window as any).__CREER__.setMode('advanced'));
    await askMonster(page, 'un chevalier, 16 couleurs');

    // the request gives colours; the remembered frames (12) still apply
    await expect(page.locator('#plan-card .plan-request')).toContainText('Colours 16');
    await expect(page.locator('#plan-card .plan-request')).not.toContainText('Frames');
    const run = await launchAndReadRun(page);
    expect(run.params).toEqual({ colours: 16, frames: 12 });
  });
});

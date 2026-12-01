import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject } from '../helpers';

// E2E tests for the STANDALONE install (2026-11-30): the app as a clone of pixeliate/ runs it, with NO research
// tree (experiments/…) and ComfyUI found or not. The built-in 3D chains are not offered; a type with no workflow
// says so in one line; a workflow whose ComfyUI is missing explains it instead of failing; Image seule keeps working.
//
// GPU-free: every job is faked through __CREER__.setFakeJob (capabilities included). The default fake set by
// helpers.resetProject is research=true; each test here overrides it.

const ENGINES = [
  {
    id: 'krea2_q2', archetype: 'image',
    label: { en: 'Krea2 (local)', fr: 'Krea2 (local)', es: 'Krea2 (local)' },
    source: 'builtin', status: 'installed', missing: [], models: [], minutes: 5, params: [],
    notes: { en: 'The default.', fr: 'Le défaut.', es: 'El predeterminado.' },
  },
];

const FLOWS = {
  monster: { draw: 'krea2_q2' },
  character: { draw: 'krea2_q2' },
  image: { draw: 'krea2_q2' },
  animate: { animate: 'wan22_i2v_14b' },
  // no workflow for views or creature: the built-in chain is the only thing that could fill them
  archetypes: { image: 'krea2_q2', views: null, animation: null, creature: null },
};

const RESEARCH_OFF = { research: false, research_dir: null, comfy: { root: 'C:/ComfyUI' }, comfy_up: false, gallery: 1 };
const COMFY_MISSING = { research: true, research_dir: 'e2e', comfy: null, comfy_up: false, gallery: 1 };

/** The capabilities and the registry of this test, then the Créer state reloaded from them. */
async function standalone(page: any, caps: any) {
  await page.evaluate(
    ({ caps, engines, flows }: { caps: any; engines: any[]; flows: any }) => {
      const w = window as any;
      w.__SAVED_FLOWS__ = [];
      w.__CREER__.setFakeJob('capabilities', caps);
      w.__CREER__.setFakeJob('engines_list', { engines, archetypes: ['image', 'views', 'animation', 'creature'] });
      w.__CREER__.setFakeJob('flows_get', { flows, archetypes: ['image', 'views', 'animation', 'creature'] });
      w.__CREER__.setFakeJob('flows_save', (params: any) => {
        w.__SAVED_FLOWS__.push(params);
        return { saved: true, flows: params.flows };
      });
    },
    { caps, engines: ENGINES, flows: FLOWS },
  );
  await page.evaluate(() => (window as any).__CREER__.reloadEngines());
}

/** The text of the options of one archetype select in Mes créations. */
const optionTexts = (page: any, archetype: string) =>
  page
    .locator(`.creation-card[data-archetype="${archetype}"] .flow-engine-select option`)
    .evaluateAll((o: any[]) => o.map((x) => x.textContent || ''));

/** The values of the flow select of the Créer tab. */
const flowValues = (page: any) =>
  page.locator('#creer-flow option').evaluateAll((o: any[]) => o.map((x) => x.value));

async function openCreationsPrefs(page: any) {
  await page.locator('#btn-preferences').click();
  await page.locator('.prefs-tab[data-tab="creations"]').click();
  await expect(page.locator('.prefs-creations .creation-card')).toHaveCount(5);
}

/** Send a request in the chat and wait for its plan card (the flow is the one the request follows). */
async function askInCreer(page: any, text: string, interpretation: any, flow?: string) {
  await page.evaluate(
    ({ interpretation }: { interpretation: any }) => {
      (window as any).__CREER__.setFakeJob('interpret', interpretation);
    },
    { interpretation },
  );
  await page.locator('.panel-tab[data-tab="creer"]').click();
  if (flow) await page.evaluate((f: string) => (window as any).__CREER__.setFlow(f), flow);
  await page.fill('#creer-input', text);
  await page.locator('#creer-send').click();
  await expect(page.locator('#plan-card')).toContainText(text, { timeout: 60_000 });
}

test.describe('Standalone install (no research tree, ComfyUI optional)', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });

  test.afterEach(async ({ tauriPage: page }) => {
    await resetProject(page);
    await page.locator('.panel-tab[data-tab="layers"]').click();
  });

  test('without the research tree, the built-in chains are not offered anywhere', async ({ tauriPage: page }) => {
    await standalone(page, RESEARCH_OFF);
    await page.locator('.panel-tab[data-tab="creer"]').click();

    // the Créer list: Image seule is there, the two chains are not
    const values = await flowValues(page);
    expect(values).toContain('image');
    expect(values).not.toContain('monster');
    expect(values).not.toContain('character');

    // Mes créations: views and creature have no built-in entry, one line says what to do
    await openCreationsPrefs(page);
    for (const archetype of ['views', 'creature']) {
      const texts = await optionTexts(page, archetype);
      expect(texts.join(' | ')).not.toContain('3D chain');
      await expect(
        page.locator(`.creation-card[data-archetype="${archetype}"] [data-no-workflow="${archetype}"]`),
      ).toContainText('No workflow installed for this type');
    }
    // image keeps its workflow and has no such line
    await expect(page.locator('.creation-card[data-archetype="image"] [data-no-workflow]')).toHaveCount(0);
    await page.locator('#prefs-close').click();
  });

  test('a request for a chain with no workflow shows the one-line card in its plan, and Lancer stays off', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(120_000);
    await standalone(page, RESEARCH_OFF);
    // a blob request: the plan would be the built-in chain (the shipped guide says so); without the research tree
    // it is the card, not a plan that fails in the queue
    await askInCreer(page, 'un monstre de glace', { kind: 'monstre', species: 'slime', element: 'glace' });
    await expect(page.locator('#plan-card')).toContainText('No workflow installed for this type');
    await expect(page.locator('#plan-card #plan-add-workflow')).toBeVisible();
    await expect(page.locator('#plan-card #plan-launch')).toBeDisabled();
    expect(await page.evaluate(() => (window as any).__CREER__.jobs.length)).toBe(0);
  });

  test('Image seule still plans and launches without the research tree', async ({ tauriPage: page }) => {
    test.setTimeout(120_000);
    await standalone(page, RESEARCH_OFF);
    await page.evaluate(() => {
      const w = window as any;
      w.__RUN__ = null;
      w.__CREER__.setFakeJob('run_archetype', (params: any) => {
        w.__RUN__ = params;
        return {
          out_dir: 'C:/fake/image',
          archetype: 'image',
          clips: [{ clip: 'image', path: 'C:/fake/image/image/sprites', dirs: ['S'], frames: 1, mirrored: [] }],
          engine: params.engine,
          engine_label: 'Krea2 (local)',
          params: params.params,
          description: params.description,
        };
      });
      w.__CREER__.setFakeJob('load_sprites', () => {
        const c = document.createElement('canvas');
        c.width = 128;
        c.height = 128;
        const g = c.getContext('2d') as CanvasRenderingContext2D;
        g.fillStyle = '#ff0000';
        g.fillRect(40, 40, 48, 48);
        return { width: 128, height: 128, directions: [{ dir: 'S', frames: [c.toDataURL('image/png').split(',')[1]] }] };
      });
    });
    // an object request: the flow follows it to Image seule (no setFlow: the default flow stays untouched)
    await askInCreer(page, 'un chevalier en armure', { kind: 'personnage', species: 'none', element: 'none' }, 'image');
    await expect(page.locator('#plan-card .plan-engine')).toContainText('Krea2 (local)');
    await expect(page.locator('#plan-launch')).toBeEnabled();
    await page.locator('#plan-launch').click();
    await expect.poll(() => page.evaluate(() => (window as any).__RUN__?.engine ?? null)).toBe('krea2_q2');
    const run = await page.evaluate(() => (window as any).__RUN__);
    expect(run.description).toBe('un chevalier en armure');
  });

  test('ComfyUI missing: Mes créations asks for its folder, and a good folder makes the card go', async ({
    tauriPage: page,
  }) => {
    await standalone(page, COMFY_MISSING);
    await page.evaluate(() => {
      const w = window as any;
      w.__COMFY_SET__ = null;
      w.__CREER__.setFakeJob('comfy_set_root', (params: any) => {
        w.__COMFY_SET__ = params;
        return { ok: true, comfy: { root: params.path, python: null, main_py: params.path + '/ComfyUI/main.py' } };
      });
    });
    await openCreationsPrefs(page);
    await expect(page.locator('.comfy-card')).toContainText('ComfyUI not found: give its folder');
    await page.locator('#comfy-root-input').fill('C:/Games/ComfyUI_windows_portable');
    await page.locator('#comfy-root-check').click();
    await expect(page.locator('.comfy-card')).toHaveCount(0);
    expect(await page.evaluate(() => (window as any).__COMFY_SET__?.path)).toBe('C:/Games/ComfyUI_windows_portable');
    await page.locator('#prefs-close').click();
  });

  test('ComfyUI missing: a folder that is not ComfyUI keeps the card and says why', async ({ tauriPage: page }) => {
    await standalone(page, COMFY_MISSING);
    await page.evaluate(() => {
      (window as any).__CREER__.setFakeJob('comfy_set_root', () => {
        throw new Error("Ce dossier n'est pas un dossier ComfyUI : il faut celui qui contient ComfyUI/main.py.");
      });
    });
    await openCreationsPrefs(page);
    await page.locator('#comfy-root-input').fill('C:/Users/someone/Documents');
    await page.locator('#comfy-root-check').click();
    await expect(page.locator('.comfy-error')).toContainText("n'est pas un dossier ComfyUI");
    await expect(page.locator('.comfy-card')).toHaveCount(1);
    await page.locator('#prefs-close').click();
  });

  test('ComfyUI missing: Lancer on a ComfyUI workflow explains instead of failing', async ({ tauriPage: page }) => {
    test.setTimeout(120_000);
    await standalone(page, COMFY_MISSING);
    await askInCreer(page, 'un chevalier en armure', { kind: 'personnage', species: 'none', element: 'none' }, 'image');
    await expect(page.locator('#plan-card')).toContainText('ComfyUI not found: give its folder in My creations');
    await expect(page.locator('#plan-launch')).toBeDisabled();
    expect(await page.evaluate(() => (window as any).__CREER__.jobs.length)).toBe(0);
  });

  test('screenshot: the Créer tab without the research tree, 1280 x 650', async ({ tauriPage: page }) => {
    test.setTimeout(120_000);
    await standalone(page, RESEARCH_OFF);
    await page.setViewportSize({ width: 1280, height: 650 });
    // a personnage request: the built-in chain it would follow is not here, so the plan shows the one-line card
    await page.locator('.panel-tab[data-tab="creer"]').click();
    await page.fill('#creer-input', 'un chevalier en armure');
    await page.evaluate(() => {
      (window as any).__CREER__.setFakeJob('interpret', { kind: 'personnage', species: 'none', element: 'none' });
    });
    await page.locator('#creer-send').click();
    await expect(page.locator('#plan-card')).toContainText('No workflow installed for this type', { timeout: 60_000 });
    await page.screenshot({ path: test.info().outputPath('creer-research-off-1280x650.png') });
    await page.setViewportSize({ width: 1280, height: 900 });
  });
});

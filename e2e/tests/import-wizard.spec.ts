import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject } from '../helpers';

// E2E tests for the "+ Ajouter mon workflow ComfyUI" wizard (three short
// steps in one dialog):
//   (a) the .json file, read with a dry run,
//   (b) what the workflow is (the slot) and what it holds (the roles),
//   (c) its name and where to use it.
//
// GPU-free: the import job is faked.

const BARE_API_JSON = JSON.stringify({
  '6': { class_type: 'CLIPTextEncode', inputs: { text: 'a knight' }, _meta: { title: 'px:prompt' } },
  '9': { class_type: 'SaveImage', inputs: { images: ['8', 0] }, _meta: { title: 'px:output' } },
});

const PACKAGE_JSON = JSON.stringify({
  pixeliate: {
    standard: 1,
    slot: 'animation',
    name: { en: 'My pixel video', fr: 'Ma video pixel', es: 'Mi video pixel' },
    notes: { en: 'Wan + LoRA', fr: 'Wan + LoRA', es: 'Wan + LoRA' },
    models: [{ file: 'wan.safetensors', folder: 'diffusion_models', licence: 'Apache-2.0' }],
    vram_gb: 6,
    minutes: { gtx1660_6gb: 15 },
    cloud: null,
  },
  workflow: {
    '6': { class_type: 'CLIPTextEncode', inputs: { text: '' }, _meta: { title: 'px:prompt' } },
    '12': { class_type: 'LoadImage', inputs: { image: 'start.png' }, _meta: { title: 'px:image' } },
    '9': { class_type: 'SaveAnimatedWEBP', inputs: {}, _meta: { title: 'px:output' } },
  },
});

const ENGINE = {
  id: 'user_my_flow',
  slot: 'image',
  label: { en: 'My flow', fr: 'Mon flow', es: 'Mi flow' },
  source: 'user',
  status: 'installed',
  missing: [],
  models: [],
  minutes: 3,
  notes: {},
};

async function fakeImport(page: any, result: any) {
  await page.evaluate((res: any) => {
    (window as any).__IMPORT_CALLS__ = [];
    (window as any).__SAVED_FLOWS__ = [];
    (window as any).__CREER__.setFakeJob('engines_list', { engines: [], wired_flows: ['image', 'animate'] });
    (window as any).__CREER__.setFakeJob('flows_get', { flows: {} });
    (window as any).__CREER__.setFakeJob('flows_save', (params: any) => {
      (window as any).__SAVED_FLOWS__.push(params);
      return { ok: true };
    });
    (window as any).__CREER__.setFakeJob('engine_import_workflow', (params: any) => {
      (window as any).__IMPORT_CALLS__.push(params);
      if (res && res.__throw) {
        throw new Error(res.__throw);
      }
      return res;
    });
  }, result);
}

const importCalls = (page: any) => page.evaluate(() => (window as any).__IMPORT_CALLS__);

test.describe('The import wizard', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });

  test.afterEach(async ({ tauriPage: page }) => {
    await resetProject(page);
    await page.locator('.panel-tab[data-tab="layers"]').click();
  });

  test('a bare API file preselects the image slot and lists the roles it found', async ({
    tauriPage: page,
  }) => {
    await fakeImport(page, {
      engine: ENGINE,
      slot_guess: 'image',
      roles: { prompt: '6', output: '9', seed: null, negative: null, size: null, guide: null, image: null, frames: null },
      missing_roles: [],
      warnings: ['No seed: the same picture every time.'],
    });

    await page.evaluate((json: string) => (window as any).__CREER__.importWorkflowText(json, 'my flow'), BARE_API_JSON);
    await expect(page.locator('#engine-import-modal')).toBeVisible();

    // the dry run happened first
    const calls = await importCalls(page);
    expect(calls.length).toBe(1);
    expect(calls[0].dry_run).toBe(true);

    // step 2: the slot is preselected from the guess
    await expect(page.locator('input[name="import-slot"][value="image"]')).toBeChecked();
    await expect(page.locator('input[name="import-slot"][value="animation"]')).not.toBeChecked();
    // the roles that were found are listed
    await expect(page.locator('#engine-import-body .wizard-roles')).toContainText('prompt');
    await expect(page.locator('#engine-import-body .wizard-roles')).toContainText('node 6');
    await expect(page.locator('#engine-import-body .wizard-roles')).toContainText('output');
    await expect(page.locator('#engine-import-body .wizard-roles .is-ok')).toHaveCount(2);
    // the warning is there, in grey
    await expect(page.locator('#engine-import-body .engine-import-warnings')).toContainText('No seed');
  });

  test('a package locks the slot', async ({ tauriPage: page }) => {
    await fakeImport(page, {
      engine: {
        ...ENGINE,
        id: 'user_my_video',
        slot: 'animation',
        models: [{ file: 'wan.safetensors', folder: 'diffusion_models', licence: 'Apache-2.0' }],
      },
      slot_guess: 'animation',
      roles: { prompt: '6', output: '9', image: '12', frames: null, negative: null, seed: null, size: null, guide: null },
      missing_roles: [],
      warnings: [],
    });

    await page.evaluate((json: string) => (window as any).__CREER__.importWorkflowText(json, 'my package'), PACKAGE_JSON);
    await expect(page.locator('#engine-import-modal')).toBeVisible();

    // the animation slot is selected and cannot be changed
    await expect(page.locator('input[name="import-slot"][value="animation"]')).toBeChecked();
    await expect(page.locator('input[name="import-slot"][value="animation"]')).toBeDisabled();
    await expect(page.locator('input[name="import-slot"][value="image"]')).toBeDisabled();
    await expect(page.locator('#engine-import-body')).toContainText('Pixeliate package');
    // the models and the roles are listed
    await expect(page.locator('#engine-import-body .wizard-models')).toContainText('wan.safetensors');
    await expect(page.locator('#engine-import-body .wizard-roles')).toContainText('start image');
  });

  test('a missing required role blocks the import and says why', async ({ tauriPage: page }) => {
    await fakeImport(page, {
      engine: ENGINE,
      slot_guess: 'animation',
      roles: { prompt: null, output: '9', image: null, frames: null, negative: null, seed: null, size: null, guide: null },
      missing_roles: [
        { role: 'prompt', reason: 'No CLIPTextEncode wired to the positive input.' },
        { role: 'image', reason: 'No LoadImage titled px:image.' },
      ],
      warnings: [],
    });

    await page.evaluate((json: string) => (window as any).__CREER__.importWorkflowText(json, 'my flow'), BARE_API_JSON);
    await expect(page.locator('#engine-import-modal')).toBeVisible();

    // the missing roles are in red, with the reason
    const ko = page.locator('#engine-import-body .wizard-roles .is-ko');
    await expect(ko).toHaveCount(2);
    await expect(ko.first()).toContainText('No CLIPTextEncode wired to the positive input.');

    // step 3: "Add" is off, and the reason is still there
    await page.locator('#engine-import-next').click();
    await expect(page.locator('#engine-import-add')).toBeDisabled();
    await expect(page.locator('#engine-import-body .engine-import-ko')).toContainText('No CLIPTextEncode wired to the positive input.');
  });

  test('the "Save" format error is shown as the backend says it', async ({ tauriPage: page }) => {
    await fakeImport(page, {
      __throw: "Ce fichier est un workflow enregistre, pas un export API : dans ComfyUI, Workflow › Export (API).",
    });

    await page.evaluate((json: string) => (window as any).__CREER__.importWorkflowText(json, 'saved flow'), '{"nodes": [], "links": []}');
    await expect(page.locator('#engine-import-modal')).toBeVisible();
    await expect(page.locator('#engine-import-body .engine-import-error')).toContainText('Export (API)');
  });

  test('adding the workflow imports it (without dry run) and uses it for the chosen slot', async ({
    tauriPage: page,
  }) => {
    await fakeImport(page, {
      engine: ENGINE,
      slot_guess: 'image',
      roles: { prompt: '6', output: '9', seed: null, negative: null, size: null, guide: null, image: null, frames: null },
      missing_roles: [],
      warnings: [],
    });

    await page.evaluate((json: string) => (window as any).__CREER__.importWorkflowText(json, 'my flow'), BARE_API_JSON);
    await expect(page.locator('#engine-import-modal')).toBeVisible();
    await page.locator('#engine-import-next').click();

    // step 3: the name, and the checkbox that says where to use it
    await expect(page.locator('#engine-import-name')).toHaveValue('My flow');
    await expect(page.locator('#engine-import-use')).toBeVisible();
    await expect(page.locator('#engine-import-body')).toContainText('Use it for: Single image');
    await page.locator('#engine-import-use').check();
    await page.locator('#engine-import-add').click();

    // the real import happened (no dry run), with the slot
    await expect.poll(() => importCalls(page).then((c: any[]) => c.length)).toBe(2);
    const calls = await importCalls(page);
    expect(calls[1].dry_run).toBeUndefined();
    expect(calls[1].slot).toBe('image');
    expect(calls[1].label).toBe('My flow');
    // step 4 opens right after the import: the wizard stays, with « Try »
    await expect(page.locator('#engine-import-modal')).toBeVisible();
    await expect(page.locator('#engine-import-try')).toBeVisible();
    await expect(page.locator('.wizard-step.is-on')).toContainText('Try');

    // and the flow was saved with the new engine
    await expect.poll(() => page.evaluate(() => (window as any).__SAVED_FLOWS__.length)).toBe(1);
    const saved = await page.evaluate(() => (window as any).__SAVED_FLOWS__[0]);
    expect(saved.flows.image.draw).toBe('user_my_flow');
    await page.locator('#engine-import-close').click();
    await expect(page.locator('#engine-import-modal')).toBeHidden();
  });

  test('« Try » runs the imported workflow once on the fixed example and says it runs', async ({
    tauriPage: page,
  }) => {
    await fakeImport(page, {
      engine: ENGINE,
      slot_guess: 'image',
      roles: { prompt: '6', output: '9', seed: null, negative: null, size: null, guide: null, image: null, frames: null },
      missing_roles: [],
      warnings: [],
    });
    await page.evaluate(() => {
      const w = window as any;
      w.__TRIALS__ = [];
      w.__CREER__.setFakeJob('run_archetype', (params: any) => {
        w.__TRIALS__.push(params);
        // a picture the workflow sends back as its preview (drawn in the page, 32 px)
        const c = document.createElement('canvas');
        c.width = 32;
        c.height = 32;
        const g = c.getContext('2d') as CanvasRenderingContext2D;
        g.fillStyle = '#3366cc';
        g.fillRect(8, 8, 16, 16);
        return { archetype: 'image', engine: params.engine, preview_png_b64: c.toDataURL('image/png').split(',')[1], clips: [] };
      });
    });

    await page.evaluate((json: string) => (window as any).__CREER__.importWorkflowText(json, 'my flow'), BARE_API_JSON);
    await page.locator('#engine-import-next').click();
    await page.locator('#engine-import-add').click();
    await expect(page.locator('#engine-import-try')).toBeVisible();

    await page.locator('#engine-import-try').click();
    await expect(page.locator('#engine-import-body .wizard-try-status')).toContainText('It runs.', { timeout: 60_000 });
    await expect(page.locator('#engine-import-body .wizard-try-status')).toHaveClass(/is-ok/);
    await expect(page.locator('#engine-import-body .wizard-try-thumb')).toBeVisible();

    // exactly one run: the example, seed 1, the default params (the engine has none), no body override
    const trials = await page.evaluate(() => (window as any).__TRIALS__);
    expect(trials.length).toBe(1);
    expect(trials[0].engine).toBe('user_my_flow');
    expect(trials[0].description).toBe('un chevalier en armure');
    expect(trials[0].seed).toBe(1);
    expect(trials[0].body).toBe('humanoid');
    expect(trials[0].params).toEqual({});
  });

  test('« Try » shows the readable error when the workflow does not run', async ({ tauriPage: page }) => {
    await fakeImport(page, {
      engine: ENGINE,
      slot_guess: 'image',
      roles: { prompt: '6', output: '9', seed: null, negative: null, size: null, guide: null, image: null, frames: null },
      missing_roles: [],
      warnings: [],
    });
    await page.evaluate(() => {
      (window as any).__CREER__.setFakeJob('run_archetype', () => {
        throw new Error('node 9 (SaveImage): Required input is missing: images');
      });
    });

    await page.evaluate((json: string) => (window as any).__CREER__.importWorkflowText(json, 'my flow'), BARE_API_JSON);
    await page.locator('#engine-import-next').click();
    await page.locator('#engine-import-add').click();
    await page.locator('#engine-import-try').click();

    const status = page.locator('#engine-import-body .wizard-try-status');
    await expect(status).toHaveClass(/is-ko/, { timeout: 60_000 });
    await expect(status).toContainText('It does not run');
    await expect(status).toContainText('node 9 (SaveImage): Required input is missing: images');
    // the button is back: the user can try again
    await expect(page.locator('#engine-import-try')).toBeEnabled();
  });

  test('« Try » shows the first partial picture while the workflow is still running', async ({ tauriPage: page }) => {
    await fakeImport(page, {
      engine: ENGINE,
      slot_guess: 'image',
      roles: { prompt: '6', output: '9', seed: null, negative: null, size: null, guide: null, image: null, frames: null },
      missing_roles: [],
      warnings: [],
    });
    await page.evaluate(() => {
      const w = window as any;
      w.__CREER__.setFakeJob('run_archetype', (_params: any, handlers: any) => new Promise((resolve) => {
        const c = document.createElement('canvas');
        c.width = 16;
        c.height = 16;
        const g = c.getContext('2d') as CanvasRenderingContext2D;
        g.fillStyle = '#cc3366';
        g.fillRect(4, 4, 8, 8);
        const png = c.toDataURL('image/png').split(',')[1];
        handlers.onPartial({ png_b64: png, label: 'preview', index: 1, total: 1 });
        // the workflow finishes only when the test lets it
        w.__finishTrial = () => resolve({ archetype: 'image', engine: 'user_my_flow', clips: [] });
      }));
    });

    await page.evaluate((json: string) => (window as any).__CREER__.importWorkflowText(json, 'my flow'), BARE_API_JSON);
    await page.locator('#engine-import-next').click();
    await page.locator('#engine-import-add').click();
    await page.locator('#engine-import-try').click();

    // the partial is on screen, the run is still going (no « It runs. » yet)
    await expect(page.locator('#engine-import-body .wizard-try-thumb')).toBeVisible({ timeout: 60_000 });
    await expect(page.locator('#engine-import-body .wizard-try-status')).toContainText('Running');
    await expect(page.locator('#engine-import-try')).toBeDisabled();

    await page.evaluate(() => (window as any).__finishTrial());
    await expect(page.locator('#engine-import-body .wizard-try-status')).toContainText('It runs.', { timeout: 60_000 });
  });

  test('the animation slot offers "Animate my layer"', async ({ tauriPage: page }) => {
    await fakeImport(page, {
      engine: { ...ENGINE, id: 'user_my_video', slot: 'animation' },
      slot_guess: 'animation',
      roles: { prompt: '6', output: '9', image: '12', frames: null, negative: null, seed: null, size: null, guide: null },
      missing_roles: [],
      warnings: [],
    });

    await page.evaluate((json: string) => (window as any).__CREER__.importWorkflowText(json, 'my video'), BARE_API_JSON);
    await expect(page.locator('#engine-import-modal')).toBeVisible();
    await page.locator('#engine-import-next').click();
    await expect(page.locator('#engine-import-body')).toContainText('Use it for: Animate my layer');
  });
});

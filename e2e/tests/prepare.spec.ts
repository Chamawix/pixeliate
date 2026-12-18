import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject } from '../helpers';

// E2E for "Préparer" (2026-12-09): a workflow with missing files opens one
// panel; its licences must be ticked before Install does anything; the job
// then reports its progress and the engine comes back installed.
// GPU-free: engines_list and install_deps are faked.

const MODEL = {
  file: 'x.gguf',
  folder: 'unet',
  licence: 'Apache-2.0',
  url: 'https://huggingface.co/org/repo',
  download: 'https://huggingface.co/org/repo/resolve/main/x.gguf',
};
const NODE = { name: 'ComfyUI-GGUF', url: 'https://github.com/city96/ComfyUI-GGUF' };

test.describe('Prepare a workflow', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
    await page.evaluate(
      ({ model, node }) => {
        const creer = (window as any).__CREER__;
        let installed = false;
        creer.setFakeJob('engines_list', () => ({
          engines: [{
            id: 'crea', slot: 'image', label: { en: 'Crea', fr: 'Crea', es: 'Crea' },
            source: 'builtin', status: installed ? 'installed' : 'missing',
            missing: installed ? [] : ['unet/x.gguf'],
            missing_nodes: installed ? [] : [node],
            models: [model],
            notes: {},
          }],
          wired_flows: ['image'],
        }));
        creer.setFakeJob('flows_get', { flows: { image: { draw: 'crea' } } });
        creer.setFakeJob('flows_save', { ok: true });
        creer.setFakeJob('install_deps', (params: any) => {
          installed = true;
          return { engine: null, results: params.accept.map((key: string) => ({ key, status: 'installed' })),
                   installed: params.accept, failed: [], warnings: [] };
        });
        creer.setFakeJob('capabilities', {
          research: false, comfy: { models: 'C:\\ComfyUI\\models', custom_nodes: 'C:\\ComfyUI\\custom_nodes' },
          comfy_up: true, gallery: 0,
        });
      },
      { model: MODEL, node: NODE },
    );
  });

  test.afterEach(async ({ tauriPage: page }) => {
    await resetProject(page);
    await page.locator('.panel-tab[data-tab="layers"]').click();
  });

  test('the licences gate the install, then the job runs and the engine is installed', async ({ tauriPage: page }) => {
    await page.locator('#btn-preferences').click();
    await page.locator('.prefs-tab[data-tab="creations"]').click();
    const prepare = page.locator('#prefs-engine-list .prefs-engine-row[data-engine="crea"] [data-prepare]');
    await expect(prepare).toBeVisible();
    await prepare.click();

    const modal = page.locator('#engine-prepare-modal');
    await expect(modal).toBeVisible();
    await expect(modal.locator('.prep-item')).toHaveCount(2);
    // the licence text and the target path are shown
    await expect(modal.locator('.prep-licence', { hasText: 'Apache-2.0' })).toBeVisible();
    // nothing ticked: install refuses and says why
    await modal.locator('#prep-install').click();
    await expect(page.locator('#toast-host')).toContainText(/licence/i);

    await modal.locator('input[data-accept="model:unet/x.gguf"]').check();
    await modal.locator('input[data-accept="node:ComfyUI-GGUF"]').check();
    await modal.locator('#prep-install').click();
    await expect(modal.locator('.prep-ok')).toBeVisible();
    await expect(modal.locator('.prep-ok')).toContainText(/installation/i);
    await modal.locator('#engine-prepare-close').click();
    await expect(page.locator('#prefs-engine-list .prefs-engine-row[data-engine="crea"] [data-prepare]')).toHaveCount(0);
  });
});

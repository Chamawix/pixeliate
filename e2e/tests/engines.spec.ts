import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject } from '../helpers';

// E2E tests for the engine registry, built on the four ARCHETYPES of the
// standard v2 (image, views, animation, creature):
//   • the select of an archetype lists only the workflows of that archetype,
//   • views and creature start with the built-in 3D chain (no workflow chosen),
//   • the choice is saved through flows_save (archetypes first, then the flow fields),
//   • an imported engine can be removed.
//
// GPU-free: every job is faked through `__CREER__.setFakeJob`.

const PNG_RED =
  'iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAYUlEQVR4nGNgoBAw4pL4cKLiPzJfwKIDq1omfKar+MwBY3yABZ/knS0pDIQAIzbBYzY2KM6HAasjRzDUMxKjEZ9BTAwUAqYBN4CR0kBkotQFTPgkQTZis5V+LmCghwEUAwBgEBetZ5xb6gAAAABJRU5ErkJggg==';

const FAKE_ENGINES = [
  {
    id: 'krea2_q2',
    slot: 'image',
    label: { en: 'Krea2 Q2_K (local)', fr: 'Krea2 Q2_K (local)', es: 'Krea2 Q2_K (local)' },
    source: 'builtin',
    status: 'installed',
    missing: [],
    models: [],
    vram_gb: 5.6,
    minutes: 5,
    notes: { en: 'The default.', fr: 'Le défaut.', es: 'El predeterminado.' },
  },
  {
    id: 'krea2_q3',
    slot: 'image',
    label: { en: 'Krea2 Q3_K_M', fr: 'Krea2 Q3_K_M', es: 'Krea2 Q3_K_M' },
    source: 'builtin',
    status: 'installed',
    missing: [],
    models: [],
    vram_gb: 7.2,
    minutes: 7,
    notes: {},
  },
  {
    id: 'sd15_pixel',
    slot: 'image',
    label: { en: 'SD1.5 pixel', fr: 'SD1.5 pixel', es: 'SD1.5 pixel' },
    source: 'builtin',
    status: 'installed',
    missing: [],
    models: [],
    vram_gb: 4.5,
    minutes: 1,
    notes: {},
  },
  {
    id: 'sdxl_pixel',
    slot: 'image',
    label: { en: 'SDXL pixel', fr: 'SDXL pixel', es: 'SDXL pixel' },
    source: 'builtin',
    status: 'missing',
    missing: ['sd_xl_base_1.0.safetensors'],
    models: [],
    vram_gb: 8,
    minutes: 4,
    notes: {},
  },
  {
    id: 'wan22_i2v_14b',
    slot: 'animation',
    label: { en: 'Wan 2.2 (video)', fr: 'Wan 2.2 (video)', es: 'Wan 2.2 (video)' },
    source: 'builtin',
    status: 'installed',
    missing: [],
    models: [],
    vram_gb: 6,
    minutes: 15,
    notes: { en: 'Image to video.', fr: 'Image vers video.', es: 'Imagen a video.' },
  },
  {
    id: 'user_my_flow',
    slot: 'image',
    label: { en: 'My flow', fr: 'Mon flow', es: 'Mi flow' },
    source: 'user',
    status: 'installed',
    missing: [],
    models: [],
    vram_gb: 6,
    minutes: 3,
    notes: {},
  },
];

const FAKE_FLOWS = {
  monster: { draw: 'krea2_q2' },
  character: { draw: 'krea2_q2' },
  image: { draw: 'krea2_q2' },
  animate: { animate: 'wan22_i2v_14b' },
};

async function openCreationsPrefs(page: any) {
  await page.locator('#btn-preferences').click();
  await page.locator('.prefs-tab[data-tab="creations"]').click();
  await expect(page.locator('#prefs-engine-list')).toBeVisible();
  // the registry is loaded: the real engines are in the list
  await expect(page.locator('#prefs-engine-list .prefs-engine-row[data-engine="sd15_pixel"]')).toBeVisible();
}

async function openAdvanced(page: any, flow: string) {
  await page.locator('.panel-tab[data-tab="creer"]').click();
  await page.evaluate((f) => (window as any).__CREER__.setFlow(f), flow);
  await page.locator('#creer-mode [data-mode="advanced"]').click();
  await expect(page.locator('#creer-advanced')).toBeVisible();
  const details = page.locator('#creer-advanced details.adv-box');
  if (!(await details.evaluate((d: any) => d.open))) {
    await page.locator('#creer-advanced summary.adv-summary').click();
  }
  await expect(page.locator('#creer-advanced .flow-engine-select')).toBeVisible();
}

test.describe('Engine registry (slots)', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
    await page.evaluate(
      ({ engines, flows }) => {
        (window as any).__CREER__.setFakeJob('engines_list', { engines, wired_flows: ['image', 'animate'] });
        (window as any).__CREER__.setFakeJob('flows_get', { flows });
        (window as any).__CREER__.setFakeJob('flows_save', { ok: true });
        (window as any).__CREER__.setFakeJob('interpret', { kind: 'objet', species: 'none', element: 'none' });
      },
      { engines: FAKE_ENGINES, flows: FAKE_FLOWS },
    );
  });

  test.afterEach(async ({ tauriPage: page }) => {
    await resetProject(page);
    await page.locator('.panel-tab[data-tab="layers"]').click();
  });

  test('the image select lists the image engines only; the animation engine is never in it', async ({
    tauriPage: page,
  }) => {
    await openAdvanced(page, 'image');
    const select = page.locator('#creer-advanced .flow-engine-select');
    await expect(select).toBeVisible();

    const options = await select.locator('option').evaluateAll((o: any[]) =>
      o.map((x) => ({ value: x.value, text: x.textContent, disabled: x.disabled })),
    );
    expect(options.map((o) => o.value)).toEqual([
      'krea2_q2',
      'krea2_q3',
      'sd15_pixel',
      'sdxl_pixel',
      'user_my_flow',
    ]);
    // the animation engine is NOT in the image select
    expect(options.map((o) => o.value)).not.toContain('wan22_i2v_14b');
    // the status travels with the engine
    expect(options[0].text).toContain('installed');
    expect(options[0].text).toContain('~5 min / image');
    expect(options[0].text).toContain('The default.');
    expect(options[2].text).toContain('SD1.5 pixel');
    expect(options[4].text).toContain('imported');
    // the missing one is seen but cannot be chosen
    expect(options[3].text).toContain('missing: sd_xl_base_1.0.safetensors');
    expect(options[3].disabled).toBe(true);
    expect(options.filter((o) => o.disabled).length).toBe(1);
  });

  test('the animate select lists the animation engines only', async ({ tauriPage: page }) => {
    await openAdvanced(page, 'animate');
    const select = page.locator('#creer-advanced .flow-engine-select');
    const values = await select.locator('option').evaluateAll((o: any[]) => o.map((x) => x.value));
    expect(values).toEqual(['wan22_i2v_14b']);
    // and no image engine leaks in
    expect(values).not.toContain('krea2_q2');
    expect(values).not.toContain('sd15_pixel');
  });

  test('Mes créations: one card per archetype, one select each; views and creature start on the built-in chain', async ({
    tauriPage: page,
  }) => {
    await openCreationsPrefs(page);
    await expect(page.locator('.prefs-creations .creation-card')).toHaveCount(5);
    for (const archetype of ['image', 'views', 'animation', 'creature']) {
      await expect(page.locator(`.creation-card[data-archetype="${archetype}"] .flow-engine-select`)).toHaveCount(1);
    }
    // no ComfyUI workflow of views / creature in this registry: the built-in chain is the one entry, selected
    for (const archetype of ['views', 'creature']) {
      const options = await page
        .locator(`.creation-card[data-archetype="${archetype}"] .flow-engine-select option`)
        .evaluateAll((o: any[]) => o.map((x) => ({ value: x.value, text: x.textContent, selected: x.selected })));
      expect(options.map((o) => o.value)).toEqual(['']);
      expect(options[0].text).toContain('Pixeliate 3D chain (built in, 6 GB)');
      expect(options[0].selected).toBe(true);
    }
    // the animation card lists the animation workflows only
    const anim = await page
      .locator('.creation-card[data-archetype="animation"] .flow-engine-select option')
      .evaluateAll((o: any[]) => o.map((x) => x.value));
    expect(anim).toEqual(['wan22_i2v_14b']);
    // the flow of each archetype keeps its name in the Créer list (data-creation)
    await expect(page.locator('.creation-card[data-creation="monster"]')).toHaveAttribute('data-archetype', 'creature');
  });

  test('a built-in chain is the default; choosing a workflow for creature replaces it', async ({ tauriPage: page }) => {
    await page.evaluate(() => {
      (window as any).__SAVED_FLOWS__ = [];
      (window as any).__CREER__.setFakeJob('flows_save', (params: any) => {
        (window as any).__SAVED_FLOWS__.push(params);
        return { ok: true };
      });
    });
    await openCreationsPrefs(page);
    // a creature workflow is imported (a fake engine of the creature archetype)
    await page.evaluate((engines: any[]) => {
      (window as any).__CREER__.setFakeJob('engines_list', {
        engines: [...engines, { id: 'user_beast', archetype: 'creature', label: { en: 'Beast', fr: 'Bête', es: 'Bestia' }, source: 'user', status: 'installed', missing: [], models: [], minutes: 9, notes: {} }],
        archetypes: ['image', 'views', 'animation', 'creature'],
      });
    }, FAKE_ENGINES);
    await page.evaluate(() => (window as any).__CREER__.reloadEngines());
    await page.locator('#prefs-close').click();
    await openCreationsPrefs(page);
    const select = page.locator('.creation-card[data-archetype="creature"] .flow-engine-select');
    await expect(select.locator('option')).toHaveCount(2);
    await select.selectOption('user_beast');
    await expect.poll(() => page.evaluate(() => (window as any).__SAVED_FLOWS__.length)).toBe(1);
    const saved = await page.evaluate(() => (window as any).__SAVED_FLOWS__[0].flows);
    // the archetype choice is saved (the source of truth), with the image and animation fields kept
    expect(saved.archetypes.creature).toBe('user_beast');
    expect(saved.archetypes.views).toBeNull();
    expect(saved.archetypes.image).toBe('krea2_q2');
    expect(saved.archetypes.animation).toBe('wan22_i2v_14b');
    // back to the built-in chain: the empty entry saves null
    await select.selectOption('');
    await expect.poll(() => page.evaluate(() => (window as any).__SAVED_FLOWS__.length)).toBe(2);
    const back = await page.evaluate(() => (window as any).__SAVED_FLOWS__[1].flows);
    expect(back.archetypes.creature).toBeNull();
  });

  test('the preferences and Créer › Avancé show the same engines (one truth)', async ({ tauriPage: page }) => {
    await openCreationsPrefs(page);
    const prefsValues = await page
      .locator('.creation-card[data-creation="image"] .flow-engine-select option')
      .evaluateAll((o: any[]) => o.map((x) => x.value));
    expect(prefsValues).toEqual(['krea2_q2', 'krea2_q3', 'sd15_pixel', 'sdxl_pixel', 'user_my_flow']);

    await page.locator('#prefs-close').click();
    await openAdvanced(page, 'image');
    const advValues = await page
      .locator('#creer-advanced .flow-engine-select option')
      .evaluateAll((o: any[]) => o.map((x) => x.value));
    expect(advValues).toEqual(prefsValues);
  });

  test('the "?" link opens the help panel with the three rules and the templates path', async ({
    tauriPage: page,
  }) => {
    await openCreationsPrefs(page);
    await expect(page.locator('#prefs-help')).toBeHidden();
    await page.locator('#prefs-help-toggle').click();
    await expect(page.locator('#prefs-help')).toBeVisible();
    const help = page.locator('#prefs-help');
    await expect(help).toContainText('px:');
    await expect(help).toContainText('Export (API)');
    await expect(help).toContainText('background');
    // the path of the starting models, with a copy button
    await expect(page.locator('#prefs-help-path')).toContainText('workflows');
    await expect(page.locator('#prefs-help-copy')).toBeVisible();
  });

  test('choosing an engine saves the flow and the other select follows', async ({ tauriPage: page }) => {
    await page.evaluate(() => {
      (window as any).__SAVED_FLOWS__ = [];
      (window as any).__CREER__.setFakeJob('flows_save', (params: any) => {
        (window as any).__SAVED_FLOWS__.push(params);
        return { ok: true };
      });
    });
    await openAdvanced(page, 'image');
    await page.locator('#creer-advanced .flow-engine-select').selectOption('sd15_pixel');

    await expect.poll(() => page.evaluate(() => (window as any).__SAVED_FLOWS__.length)).toBe(1);
    const saved = await page.evaluate(() => (window as any).__SAVED_FLOWS__[0]);
    expect(saved.flows.image.draw).toBe('sd15_pixel');
    expect(saved.flows.monster.draw).toBe('krea2_q2');
    // the animate flow keeps its own field
    expect(saved.flows.animate.animate).toBe('wan22_i2v_14b');

    // the preferences follow the same choice
    await openCreationsPrefs(page);
    await expect(page.locator('.creation-card[data-creation="image"] .flow-engine-select')).toHaveValue('sd15_pixel');
  });

  test('the plan card shows the chosen engine and its time, and the job gets that engine', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(180_000);
    await page.evaluate((png: string) => {
      (window as any).__IMG_PARAMS__ = null;
      (window as any).__CREER__.setFakeJob('run_archetype', (params: any) => {
        (window as any).__IMG_PARAMS__ = params;
        return {
          clips: [{ path: 'C:/fake', clip: 'image' }],
          out_dir: '',
          engine: params.engine,
          engine_label: 'SD1.5 pixel',
          preview_png_b64: png,
        };
      });
      (window as any).__CREER__.setFakeJob('load_sprites', {
        width: 128,
        height: 128,
        directions: [{ dir: 'S', frames: [png] }],
      });
    }, PNG_RED);

    await openAdvanced(page, 'image');
    await page.locator('#creer-advanced .flow-engine-select').selectOption('sd15_pixel');
    await expect(page.locator('#creer-advanced .flow-engine-select')).toHaveValue('sd15_pixel');

    await page.locator('#creer-input').fill('une épée de feu');
    await page.locator('#creer-send').click();
    await expect(page.locator('#plan-card')).toBeVisible({ timeout: 60_000 });

    // the plan card names the engine and its time on this card
    await expect(page.locator('#plan-card .plan-engine')).toContainText('SD1.5 pixel');
    await expect(page.locator('#plan-card .plan-engine')).toContainText('~1 min / image');
    await expect(page.locator('#plan-card .plan-time')).toContainText('~1 min');

    await page.locator('#plan-launch').click();
    await expect.poll(() => page.evaluate(() => (window as any).__IMG_PARAMS__?.engine ?? null)).toBe('sd15_pixel');
    // the chat says which engine painted
    await expect(page.locator('#creer-log')).toContainText('Painted with SD1.5 pixel, 1 min.');
  });

  test('removing an engine asks first', async ({ tauriPage: page }) => {
    await page.evaluate(() => {
      (window as any).__REMOVED__ = [];
      (window as any).__CREER__.setFakeJob('engine_remove', (params: any) => {
        (window as any).__REMOVED__.push(params);
        return { removed: true };
      });
    });
    await openCreationsPrefs(page);
    const row = page.locator('#prefs-engine-list .prefs-engine-row[data-engine="user_my_flow"]');
    await expect(row).toBeVisible();
    await row.locator('[data-remove]').click();

    // the confirmation shows up, and nothing is removed yet
    await expect(row).toContainText('Remove this engine?');
    expect(await page.evaluate(() => (window as any).__REMOVED__.length)).toBe(0);

    await row.locator('[data-rm-yes]').click();
    await expect.poll(() => page.evaluate(() => (window as any).__REMOVED__.length)).toBe(1);
    const removed = await page.evaluate(() => (window as any).__REMOVED__[0]);
    expect(removed.id).toBe('user_my_flow');
  });
});

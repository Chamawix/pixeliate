import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject } from '../helpers';

// E2E tests for the ARCHETYPES of the standard v2 (docs/pixeliate-workflow-standard.md §1, §4):
//   • Mes créations: one card per archetype (Image · 8 directions · Animer un calque · Créature animée),
//     each with ONE select that lists only the workflows of that archetype,
//   • views and creature offer the built-in 3D chain as the default entry when no workflow exists,
//   • a workflow chosen for « Monstre animé » runs through run_archetype, and its clips are imported,
//   • Créer › Avancé renders the params of the chosen workflow (type, bounds, memory, what is sent),
//   • the import wizard offers the four archetypes, the backend's guess preselected.
//
// GPU-free: every job is faked through __CREER__.setFakeJob. The frames of the fake clip are real
// 128 px PNGs, drawn in the page, so the import is the real one.

const ENGINES = [
  {
    id: 'krea2_q2', archetype: 'image',
    label: { en: 'Krea2 Q2_K (local)', fr: 'Krea2 Q2_K (local)', es: 'Krea2 Q2_K (local)' },
    source: 'builtin', status: 'installed', missing: [], models: [], minutes: 5, params: [],
    notes: { en: 'The default.', fr: 'Le défaut.', es: 'El predeterminado.' },
  },
  {
    id: 'sd15_pixel', archetype: 'image',
    label: { en: 'SD1.5 pixel', fr: 'SD1.5 pixel', es: 'SD1.5 pixel' },
    source: 'builtin', status: 'installed', missing: [], models: [], minutes: 1, params: [], notes: {},
  },
  {
    id: 'wan22_i2v_14b', archetype: 'animation',
    label: { en: 'Wan 2.2 (video)', fr: 'Wan 2.2 (video)', es: 'Wan 2.2 (video)' },
    source: 'builtin', status: 'installed', missing: [], models: [], minutes: 15, params: [],
    notes: { en: 'Image to video.', fr: 'Image vers video.', es: 'Imagen a video.' },
  },
  {
    id: 'user_views', archetype: 'views',
    label: { en: 'My 8 directions', fr: 'Mes 8 directions', es: 'Mis 8 direcciones' },
    source: 'user', status: 'installed', missing: [], models: [], minutes: 20, params: [], notes: {},
  },
  {
    id: 'user_beast', archetype: 'creature',
    label: { en: 'Beast', fr: 'Bête', es: 'Bestia' },
    source: 'user', status: 'installed', missing: [], models: [], minutes: 9, asks: true, notes: {},
    params: [
      { id: 'colours', label: { en: 'Colours', fr: 'Couleurs', es: 'Colores' }, type: 'int', min: 4, max: 64, default: 32, input: 'value' },
      { id: 'style', label: { en: 'Style', fr: 'Style', es: 'Estilo' }, type: 'choice', options: ['16-bit', '8-bit', 'chibi'], default: '16-bit', input: 'text' },
      { id: 'outline', label: { en: 'Outline', fr: 'Contour', es: 'Contorno' }, type: 'bool', default: true, input: 'value' },
      { id: 'scale', label: { en: 'Scale', fr: 'Échelle', es: 'Escala' }, type: 'float', min: 0.5, max: 2, default: 1, input: 'value' },
      { id: 'name', label: { en: 'Name', fr: 'Nom', es: 'Nombre' }, type: 'text', default: 'beast', input: 'text' },
    ],
  },
];

const FLOWS_WITH_CHOICE = {
  monster: { draw: 'krea2_q2' },
  character: { draw: 'krea2_q2' },
  image: { draw: 'krea2_q2' },
  animate: { animate: 'wan22_i2v_14b' },
  archetypes: { image: 'krea2_q2', views: null, animation: 'wan22_i2v_14b', creature: 'user_beast' },
};

const FLOWS_NO_WORKFLOW = {
  monster: { draw: 'krea2_q2' },
  character: { draw: 'krea2_q2' },
  image: { draw: 'krea2_q2' },
  animate: { animate: 'wan22_i2v_14b' },
  archetypes: { image: 'krea2_q2', views: null, animation: 'wan22_i2v_14b', creature: null },
};

/** The registry the tests run on: the engines, the choice per archetype, and recorded saves. */
async function fakeRegistry(page: any, engines: any[], flows: any) {
  await page.evaluate(
    ({ engines, flows }: { engines: any[]; flows: any }) => {
      const w = window as any;
      w.__SAVED_FLOWS__ = [];
      w.__CREER__.setFakeJob('engines_list', { engines, archetypes: ['image', 'views', 'animation', 'creature'] });
      w.__CREER__.setFakeJob('flows_get', { flows, archetypes: ['image', 'views', 'animation', 'creature'] });
      w.__CREER__.setFakeJob('flows_save', (params: any) => {
        w.__SAVED_FLOWS__.push(params);
        return { saved: true, flows: params.flows };
      });
    },
    { engines, flows },
  );
  await page.evaluate(() => (window as any).__CREER__.reloadEngines());
}

/** The values of the select of one archetype card, in the order they are listed. */
const optionValues = (page: any, archetype: string) =>
  page
    .locator(`.creation-card[data-archetype="${archetype}"] .flow-engine-select option`)
    .evaluateAll((o: any[]) => o.map((x) => x.value));

async function openCreationsPrefs(page: any) {
  await page.locator('#btn-preferences').click();
  await page.locator('.prefs-tab[data-tab="creations"]').click();
  // four archetype cards + the Retouche card (the fifth archetype, one select per editor tool)
  await expect(page.locator('.prefs-creations .creation-card')).toHaveCount(5);
}

async function askInCreer(page: any, flow: string, text: string, interpretation: any) {
  await page.evaluate(
    ({ interpretation }: { interpretation: any }) => {
      (window as any).__CREER__.setFakeJob('interpret', interpretation);
    },
    { interpretation },
  );
  await page.locator('.panel-tab[data-tab="creer"]').click();
  await page.evaluate((f: string) => (window as any).__CREER__.setFlow(f), flow);
  await page.fill('#creer-input', text);
  await page.locator('#creer-send').click();
  // the plan of THIS request (its description is on the card), not an older one
  await expect(page.locator('#plan-card')).toContainText(text, { timeout: 60_000 });
}

test.describe('Archetypes (standard v2)', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
    await page.evaluate(() => {
      try { localStorage.removeItem('pixeliate.params.user_beast'); } catch (e) { /* no storage */ }
    });
  });

  test.afterEach(async ({ tauriPage: page }) => {
    await resetProject(page);
    await page.locator('.panel-tab[data-tab="layers"]').click();
  });

  test('each archetype select lists only the workflows of that archetype', async ({ tauriPage: page }) => {
    await fakeRegistry(page, ENGINES, FLOWS_WITH_CHOICE);
    await openCreationsPrefs(page);

    expect(await optionValues(page, 'image')).toEqual(['krea2_q2', 'sd15_pixel']);
    expect(await optionValues(page, 'animation')).toEqual(['wan22_i2v_14b']);
    // views and creature: the built-in chain first (the default entry), then their own workflows
    expect(await optionValues(page, 'views')).toEqual(['', 'user_views']);
    expect(await optionValues(page, 'creature')).toEqual(['', 'user_beast']);
    // the chosen workflow of creature is selected; its questions line says so
    await expect(page.locator('.creation-card[data-archetype="creature"] .flow-engine-select')).toHaveValue('user_beast');
    await expect(page.locator('.creation-card[data-archetype="creature"] .creation-asks')).toContainText(
      'This workflow asks questions: yes',
    );
    // the status badge of the chosen workflow, and its minutes on its option line
    await expect(page.locator('.creation-card[data-archetype="image"] .flow-status')).toContainText('installed');
    await expect(
      page.locator('.creation-card[data-archetype="image"] .flow-engine-select option').first(),
    ).toContainText('~5 min / image');
  });

  test('views and creature offer the built-in 3D chain when no workflow exists', async ({ tauriPage: page }) => {
    const onlyImageAndAnimation = ENGINES.filter((e) => e.archetype === 'image' || e.archetype === 'animation');
    await fakeRegistry(page, onlyImageAndAnimation, FLOWS_NO_WORKFLOW);
    await openCreationsPrefs(page);

    for (const archetype of ['views', 'creature']) {
      expect(await optionValues(page, archetype), archetype).toEqual(['']);
      const text = await page
        .locator(`.creation-card[data-archetype="${archetype}"] .flow-engine-select option`)
        .first()
        .textContent();
      expect(text).toContain('Pixeliate 3D chain (built in, 6 GB)');
      await expect(page.locator(`.creation-card[data-archetype="${archetype}"] .flow-engine-select`)).toHaveValue('');
    }
    await page.locator('#prefs-close').click();

    // the plan card of "Personnage 8 directions" and of "Monstre animé" names the same chain
    await askInCreer(page, 'character', 'un chevalier en armure', { kind: 'personnage', species: 'none', element: 'none' });
    await expect(page.locator('#plan-card .plan-engine')).toContainText('Pixeliate 3D chain (built in, 6 GB)');
    await expect(page.locator('#plan-launch')).toBeEnabled();
    await page.locator('.panel-tab[data-tab="creer"]').click();
    await askInCreer(page, 'monster', 'un monstre de glace', { kind: 'monstre', species: 'slime', element: 'none' });
    await expect(page.locator('#plan-card .plan-engine')).toContainText('Pixeliate 3D chain (built in, 6 GB)');
    expect(await page.evaluate(() => (window as any).__CREER__.jobs.length)).toBe(0);
  });

  test('a workflow chosen for « Monstre animé » runs through run_archetype, and its idle clip is imported', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(120_000);
    await fakeRegistry(page, ENGINES, FLOWS_WITH_CHOICE);
    await page.evaluate(() => {
      const w = window as any;
      w.__RUN__ = null;
      w.__CREER__.setFakeJob('run_archetype', (params: any) => {
        w.__RUN__ = params;
        // an idle clip in S, E and W, as the workflow returns it
        return {
          out_dir: 'C:/fake/creature',
          archetype: 'creature',
          clips: [{ clip: 'idle', path: 'C:/fake/creature/idle/sprites', dirs: ['S', 'E', 'W'], frames: 4, mirrored: [] }],
          engine: params.engine,
          engine_label: 'Beast',
          params: params.params,
          description: params.description,
        };
      });
      // the frames of the clip: real 128 px PNGs drawn in the page, 4 per direction
      w.__CREER__.setFakeJob('load_sprites', () => {
        const make = (rgb: string) => {
          const c = document.createElement('canvas');
          c.width = 128;
          c.height = 128;
          const g = c.getContext('2d') as CanvasRenderingContext2D;
          g.fillStyle = rgb;
          g.fillRect(40, 40, 48, 48);
          return c.toDataURL('image/png').split(',')[1];
        };
        const frames = ['#ff0000', '#00ff00', '#0000ff', '#ffff00'].map(make);
        return { width: 128, height: 128, directions: ['S', 'E', 'W'].map((dir) => ({ dir, frames })) };
      });
    });

    await askInCreer(page, 'monster', 'un monstre de glace', { kind: 'monstre', species: 'slime', element: 'none' });
    // the plan names the workflow, its minutes, and its settings in one line (Simple: the defaults)
    await expect(page.locator('#plan-card .plan-engine')).toContainText('Beast');
    await expect(page.locator('#plan-card .plan-engine')).toContainText('~9 min');
    await expect(page.locator('#plan-card .plan-params')).toContainText('32 colours');
    await expect(page.locator('#plan-card .plan-params')).toContainText('16-bit');

    await page.locator('#plan-launch').click();
    await expect.poll(() => page.evaluate(() => (window as any).__RUN__?.engine ?? null)).toBe('user_beast');
    const run = await page.evaluate(() => (window as any).__RUN__);
    expect(run.description).toBe('un monstre de glace');
    // Simple mode sends the defaults of the params
    expect(run.params).toEqual({ colours: 32, style: '16-bit', outline: true, scale: 1, name: 'beast' });

    // the clips come back as ✨ layers, tagged per direction
    await expect
      .poll(() => page.evaluate(() => (window as any).project.tags.map((t: any) => t.name)), { timeout: 60_000 })
      .toEqual(['idle S', 'idle E', 'idle W']);
    const frames = await page.evaluate(() => (window as any).project.frames.length);
    expect(frames).toBe(12);
    const layers = await page.evaluate(() => (window as any).project.layers.map((l: any) => l.name));
    expect(layers.some((n: string) => n.includes('✨'))).toBe(true);
  });

  test('Avancé renders the params of the chosen workflow: each type, bounds enforced, values kept and sent', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(120_000);
    await fakeRegistry(page, ENGINES, FLOWS_WITH_CHOICE);
    await page.evaluate(() => {
      const w = window as any;
      w.__RUN__ = null;
      w.__CREER__.setFakeJob('run_archetype', (params: any) => {
        w.__RUN__ = params;
        return {
          out_dir: 'C:/fake/creature',
          archetype: 'creature',
          clips: [{ clip: 'idle', path: 'C:/fake/creature/idle/sprites', dirs: ['S'], frames: 4, mirrored: [] }],
          engine: params.engine,
          engine_label: 'Beast',
        };
      });
    });

    await page.locator('.panel-tab[data-tab="creer"]').click();
    await page.evaluate(() => (window as any).__CREER__.setFlow('monster'));
    await page.locator('#creer-mode [data-mode="advanced"]').click();
    const details = page.locator('#creer-advanced details.adv-box');
    if (!(await details.evaluate((d: any) => d.open))) {
      await page.locator('#creer-advanced summary.adv-summary').click();
    }
    // the params sit under the engine, one row per param, of its type
    const block = page.locator('#creer-advanced .params-block[data-engine="user_beast"]');
    await expect(block).toBeVisible();
    await expect(block.locator('[data-param]')).toHaveCount(5);
    await expect(block.locator('input[data-param="colours"]')).toHaveAttribute('type', 'number');
    await expect(block.locator('input[data-param="colours"]')).toHaveValue('32');
    await expect(block.locator('select[data-param="style"] option')).toHaveCount(3);
    await expect(block.locator('select[data-param="style"]')).toHaveValue('16-bit');
    await expect(block.locator('input[data-param="outline"]')).toBeChecked();
    await expect(block.locator('input[data-param="scale"]')).toHaveValue('1');
    await expect(block.locator('input[data-param="name"]')).toHaveValue('beast');

    // bounds are enforced: 100 colours is refused, the last good value comes back
    await block.locator('input[data-param="colours"]').fill('100');
    await block.locator('input[data-param="colours"]').press('Tab');
    await expect(block.locator('.param-error')).toContainText('between 4 and 64');
    await expect(block.locator('input[data-param="colours"]')).toHaveValue('32');
    // a float outside its bounds too
    await block.locator('input[data-param="scale"]').fill('3');
    await block.locator('input[data-param="scale"]').press('Tab');
    await expect(block.locator('.param-error')).toContainText('between 0.5 and 2');
    await expect(block.locator('input[data-param="scale"]')).toHaveValue('1');

    // good values are kept: a number, a choice, a checkbox, a text
    await block.locator('input[data-param="colours"]').fill('16');
    await block.locator('input[data-param="colours"]').press('Tab');
    await expect(block.locator('.param-error')).toBeHidden();
    await block.locator('select[data-param="style"]').selectOption('chibi');
    await block.locator('input[data-param="outline"]').uncheck();
    await block.locator('input[data-param="name"]').fill('dragon');
    await block.locator('input[data-param="name"]').press('Tab');

    // the values stay when Créer is opened again (remembered per workflow)
    await page.locator('.panel-tab[data-tab="layers"]').click();
    await page.locator('.panel-tab[data-tab="creer"]').click();
    await expect(page.locator('#creer-advanced input[data-param="colours"]')).toHaveValue('16');
    await expect(page.locator('#creer-advanced select[data-param="style"]')).toHaveValue('chibi');
    await expect(page.locator('#creer-advanced input[data-param="outline"]')).not.toBeChecked();
    const stored = await page.evaluate(() => localStorage.getItem('pixeliate.params.user_beast'));
    expect(JSON.parse(stored || '{}')).toMatchObject({ colours: 16, style: 'chibi', outline: false, name: 'dragon' });

    // Lancer sends them: Avancé sends the remembered values
    await askInCreer(page, 'monster', 'un monstre de glace', { kind: 'monstre', species: 'slime', element: 'none' });
    await expect(page.locator('#plan-card .plan-params')).toContainText('16 colours');
    await expect(page.locator('#plan-card .plan-params')).toContainText('chibi');
    await page.locator('#plan-launch').click();
    await expect.poll(() => page.evaluate(() => (window as any).__RUN__?.engine ?? null)).toBe('user_beast');
    const run = await page.evaluate(() => (window as any).__RUN__);
    expect(run.params).toEqual({ colours: 16, style: 'chibi', outline: false, scale: 1, name: 'dragon' });
  });

  test('each engine line shows its note on one line, next to the status badge; the full text is in the tooltip', async ({
    tauriPage: page,
  }) => {
    const LONG = 'Quick rough draft (measured: 47 s on a GTX 1660). Small figure, chunky pixels, few details: good to try an idea, not a final sprite.';
    const engines = ENGINES.map((e) => (e.id === 'krea2_q2' ? { ...e, notes: { en: LONG, fr: LONG, es: LONG }, asks: false } : e));
    await fakeRegistry(page, engines, FLOWS_WITH_CHOICE);
    await openCreationsPrefs(page);

    // Mes créations, image card: the chosen workflow's note, one line, the full text on hover
    const card = page.locator('.creation-card[data-archetype="image"]');
    const note = card.locator('.creation-note');
    await expect(note).toHaveText(LONG);
    await expect(note).toHaveAttribute('title', LONG);
    expect(await note.evaluate((el: any) => {
      const s = getComputedStyle(el);
      return { whiteSpace: s.whiteSpace, overflow: s.overflow, textOverflow: s.textOverflow };
    })).toEqual({ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' });
    // on the same line as the status badge, and inside the card
    const badge = await card.locator('.flow-status').boundingBox();
    const noteBox = await note.boundingBox();
    const cardBox = await card.boundingBox();
    expect(badge && noteBox && cardBox).toBeTruthy();
    expect(noteBox!.y < badge!.y + badge!.height && badge!.y < noteBox!.y + noteBox!.height).toBe(true);
    expect(noteBox!.x + noteBox!.width).toBeLessThanOrEqual(cardBox!.x + cardBox!.width + 1);
    // the questions line says « no » from the backend's field
    await expect(card.locator('.creation-asks')).toContainText('This workflow asks questions: no');

    // the engine list (preferences), the same row: note beside the state, full text on hover
    const row = page.locator('.prefs-engine-row[data-engine="krea2_q2"]');
    await expect(row.locator('.prefs-engine-note')).toHaveText(LONG);
    await expect(row.locator('.prefs-engine-note')).toHaveAttribute('title', LONG);
    await expect(row.locator('.prefs-engine-row-main .prefs-engine-state')).toBeVisible();
    await page.locator('#prefs-close').click();
  });

  test('the import wizard offers the four archetypes, with the backend guess preselected and kept', async ({
    tauriPage: page,
  }) => {
    await fakeRegistry(page, ENGINES, FLOWS_WITH_CHOICE);
    await page.evaluate(() => {
      (window as any).__CREER__.setFakeJob('engine_import_workflow', (params: any) => ({
        engine: {
          id: 'user_new_views', archetype: 'views', label: { en: 'New views', fr: 'Nouvelles vues', es: 'Vistas nuevas' },
          source: 'user', status: 'installed', missing: [], models: [], minutes: 20, notes: {}, cloud: null, params: [],
        },
        archetype: 'views',
        slot_guess: 'image',
        roles: { prompt: '6', output: '9', negative: null, seed: null, size: null, guide: '3', image: null, frames: null },
        missing_roles: [],
        warnings: [],
        dry_run: params.dry_run,
      }));
    });
    await openCreationsPrefs(page);
    await page.evaluate(() => (window as any).__CREER__.importWorkflowText('{"6":{"class_type":"CLIPTextEncode","inputs":{}}}', 'New views'));

    const radios = page.locator('#engine-import-body input[name="import-slot"]');
    await expect(radios).toHaveCount(4);
    expect(await radios.evaluateAll((r: any[]) => r.map((x) => x.value))).toEqual(['image', 'views', 'animation', 'creature']);
    // the backend's guess (views), not the v1 slot (image), is preselected
    await expect(page.locator('input[name="import-slot"][value="views"]')).toBeChecked();
    await expect(page.locator('input[name="import-slot"][value="image"]')).not.toBeChecked();
    await expect(page.locator('input[name="import-slot"][value="views"]')).toBeEnabled();
    await expect(page.locator('#engine-import-body')).toContainText('Draws 8 directions');
    await expect(page.locator('#engine-import-body')).toContainText('Draws an animated creature');
    // the wizard step 2 keeps the chosen archetype when another one is picked
    await page.locator('input[name="import-slot"][value="creature"]').check();
    await expect(page.locator('input[name="import-slot"][value="creature"]')).toBeChecked();
    await page.locator('#engine-import-cancel').click();
  });
});

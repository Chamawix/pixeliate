import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject, drawPixel } from '../helpers';

// E2E tests for "Animer mon calque" (the animation slot):
//   • the plan card needs a layer with something on it,
//   • it shows the animation engine and the number of frames,
//   • Lancer sends the active frame as a PNG and gets the frames back,
//   • the result lands in the sprite as a ✨ layer with the tag "anim",
//   • a missing engine switches Lancer off and says why.
//
// GPU-free: the job is faked.

const PNG_RED =
  'iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAYUlEQVR4nGNgoBAw4pL4cKLiPzJfwKIDq1omfKar+MwBY3yABZ/knS0pDIQAIzbBYzY2KM6HAasjRzDUMxKjEZ9BTAwUAqYBN4CR0kBkotQFTPgkQTZis5V+LmCghwEUAwBgEBetZ5xb6gAAAABJRU5ErkJggg==';

const ANIM_ENGINE = {
  id: 'wan22_i2v_14b',
  slot: 'animation',
  label: { en: 'Wan 2.2 (video)', fr: 'Wan 2.2 (video)', es: 'Wan 2.2 (video)' },
  source: 'builtin',
  status: 'installed',
  missing: [],
  models: [],
  minutes: 15,
  notes: { en: 'Image to video.', fr: 'Image vers video.', es: 'Imagen a video.' },
};

const MISSING_ENGINE = {
  ...ANIM_ENGINE,
  id: 'missing_anim',
  label: { en: 'Wan 2.2 (not installed)', fr: 'Wan 2.2 (pas installe)', es: 'Wan 2.2 (no instalado)' },
  status: 'missing',
  missing: ['wan2.2_i2v_14b.safetensors'],
};

const FAKE_FLOWS = {
  monster: { draw: 'krea2_q2' },
  character: { draw: 'krea2_q2' },
  image: { draw: 'krea2_q2' },
  animate: { animate: 'wan22_i2v_14b' },
};

async function fakeAnimate(page: any, engines: any[]) {
  await page.evaluate(
    ({ engines, flows, png }: { engines: any[]; flows: any; png: string }) => {
      (window as any).__ANIM_PARAMS__ = null;
      (window as any).__CREER__.setFakeJob('engines_list', { engines, wired_flows: ['image', 'animate'] });
      (window as any).__CREER__.setFakeJob('flows_get', { flows });
      (window as any).__CREER__.setFakeJob('flows_save', { ok: true });
      (window as any).__CREER__.setFakeJob('interpret', { kind: 'objet', species: 'none', element: 'none' });
      (window as any).__CREER__.setFakeJob('run_archetype', async (params: any) => {
        (window as any).__ANIM_PARAMS__ = params;
        return {
          out_dir: 'C:/fake/anim',
          clips: [{ clip: 'anim', path: 'C:/fake/anim/sprites' }],
          engine: params.engine,
          engine_label: 'Wan 2.2 (video)',
          frames: params.frames,
        };
      });
      (window as any).__CREER__.setFakeJob('load_sprites', {
        width: 64,
        height: 64,
        directions: [{ dir: 'S', frames: [png, png, png] }],
      });
    },
    { engines, flows: FAKE_FLOWS, png: PNG_RED },
  );
  await page.evaluate(() => (window as any).__CREER__.reloadEngines());
}

async function drawSomething(page: any) {
  await drawPixel(page, 10, 10, '#ff0000');
  await drawPixel(page, 11, 11, '#ff0000');
  await drawPixel(page, 12, 12, '#00ff00');
}

async function askAnimate(page: any, text: string) {
  await page.locator('.panel-tab[data-tab="creer"]').click();
  await page.evaluate(() => (window as any).__CREER__.setFlow('animate'));
  await page.locator('#creer-input').fill(text);
  await page.locator('#creer-send').click();
}

const spriteState = (page: any) =>
  page.evaluate(() => ({
    frames: (window as any).project.frames.length,
    tags: (window as any).project.tags.map((t: any) => t.name),
    layers: (window as any).project.layers.map((l: any) => l.name),
  }));

test.describe('Animate my layer', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
    await fakeAnimate(page, [ANIM_ENGINE]);
  });

  test.afterEach(async ({ tauriPage: page }) => {
    await resetProject(page);
    await page.locator('.panel-tab[data-tab="layers"]').click();
  });

  test('an empty layer gets a plain message, not a plan', async ({ tauriPage: page }) => {
    await askAnimate(page, 'fais-le marcher');
    await expect(page.locator('#creer-log')).toContainText('active layer is empty', { timeout: 30_000 });
    await expect(page.locator('#plan-card')).toHaveCount(0);
  });

  test('the plan card shows the animation engine and the number of frames', async ({ tauriPage: page }) => {
    await drawSomething(page);
    await askAnimate(page, 'fais-le marcher');
    await expect(page.locator('#plan-card')).toBeVisible({ timeout: 60_000 });

    await expect(page.locator('#plan-card .plan-engine')).toContainText('Wan 2.2 (video)');
    await expect(page.locator('#plan-card .plan-engine')).toContainText('installed');
    await expect(page.locator('#plan-card .plan-engine')).toContainText('~15 min / clip');

    // the frames: 8, 16, 24 — 16 by default
    const chips = page.locator('#plan-card .plan-choice .chip');
    await expect(chips).toHaveCount(3);
    await expect(chips.nth(0)).toHaveText('8');
    await expect(chips.nth(1)).toHaveText('16');
    await expect(chips.nth(2)).toHaveText('24');
    await expect(chips.nth(1)).toHaveClass(/is-on/);
  });

  test('Lancer sends the active frame and imports the frames as a ✨ layer tagged anim', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(180_000);
    await drawSomething(page);
    const before = await spriteState(page);
    await askAnimate(page, 'fais-le marcher');
    await expect(page.locator('#plan-card')).toBeVisible({ timeout: 60_000 });
    await page.locator('#plan-launch').click();

    // the job got a PNG of the active frame and the number of frames
    await expect.poll(() => page.evaluate(() => (window as any).__ANIM_PARAMS__?.frames ?? null)).toBe(16);
    const params = await page.evaluate(() => (window as any).__ANIM_PARAMS__);
    expect(typeof params.png_b64).toBe('string');
    expect(params.png_b64.length).toBeGreaterThan(100);
    // a PNG starts with this magic (base64)
    expect(params.png_b64.startsWith('iVBORw0KGgo')).toBe(true);
    expect(params.description).toBe('fais-le marcher');
    expect(params.engine).toBe('wan22_i2v_14b');

    // the result lands in the sprite: a ✨ layer, the frames, the tag anim
    await expect.poll(() => spriteState(page).then((s) => s.layers.length), { timeout: 60_000 })
      .toBeGreaterThan(before.layers.length);
    const st = await spriteState(page);
    expect(st.layers.some((n: string) => n.includes('✨'))).toBe(true);
    expect(st.tags.some((n: string) => n.startsWith('anim'))).toBe(true);
    expect(st.frames).toBe(before.frames + 3);
    // the chat says which engine animated
    await expect(page.locator('#creer-log')).toContainText('Animated with Wan 2.2 (video)');
  });

  test('a missing engine switches Lancer off and says why', async ({ tauriPage: page }) => {
    await fakeAnimate(page, [MISSING_ENGINE]);
    await page.evaluate(() => {
      (window as any).__CREER__.setFakeJob('flows_get', {
        flows: { monster: { draw: 'krea2_q2' }, character: { draw: 'krea2_q2' }, image: { draw: 'krea2_q2' }, animate: { animate: 'missing_anim' } },
      });
    });
    await page.evaluate(() => (window as any).__CREER__.reloadEngines());

    await drawSomething(page);
    await askAnimate(page, 'fais-le marcher');
    await expect(page.locator('#plan-card')).toBeVisible({ timeout: 60_000 });
    await expect(page.locator('#plan-launch')).toBeDisabled();
    await expect(page.locator('#plan-card')).toContainText('missing: wan2.2_i2v_14b.safetensors');
    await expect(page.locator('#plan-engines')).toBeVisible();
  });
});

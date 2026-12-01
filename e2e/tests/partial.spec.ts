import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject } from '../helpers';

// E2E tests for the PARTIAL results: the pictures that arrive while the job
// runs. The chat message shows a strip of thumbnails that fills as the
// `partial` events arrive, a click shows the picture big, the job queue
// shows the last one.
//
// GPU-free: the job is faked, it calls onPartial three times.

const PNG_RED =
  'iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAYUlEQVR4nGNgoBAw4pL4cKLiPzJfwKIDq1omfKar+MwBY3yABZ/knS0pDIQAIzbBYzY2KM6HAasjRzDUMxKjEZ9BTAwUAqYBN4CR0kBkotQFTPgkQTZis5V+LmCghwEUAwBgEBetZ5xb6gAAAABJRU5ErkJggg==';
const PNG_GREEN =
  'iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAYUlEQVR4nGNgoBAw4pJ49uzEf2S+lJQFVrVM+EzX0/MBY3yABZ/kpUtbGAgBRmyCNgsCUJwPA0cSNmCoZyRGIz6DmBgoBEwDbgAjpYHIRKkLmPBJgmzEZiv9XMBADwMoBgAbRxdtr5jw8wAAAABJRU5ErkJggg==';
const PNG_BLUE =
  'iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAYUlEQVR4nGNgoBAw4pI4se/Df2S+hZMAVrVM+Ez3CVMBY3yABZ/kllV3GAgBRmyCblEnUJwPA7uWWWCoZyRGIz6DmBgoBEwDbgAjpYHIRKkLmPBJgmzEZiv9XMBADwMoBgAUFxcTcjdEDQAAAABJRU5ErkJggg==';

const FAKE_ENGINES = [
  {
    id: 'krea2_q2',
    slot: 'image',
    label: { en: 'Krea2 Q2_K (local)', fr: 'Krea2 Q2_K (local)', es: 'Krea2 Q2_K (local)' },
    source: 'builtin',
    status: 'installed',
    missing: [],
    models: [],
    minutes: 5,
    notes: {},
  },
];

const FAKE_FLOWS = {
  monster: { draw: 'krea2_q2' },
  character: { draw: 'krea2_q2' },
  image: { draw: 'krea2_q2' },
  animate: { animate: '' },
};

async function fakePartialJob(page: any) {
  await page.evaluate(
    ({ engines, flows, pngs }: { engines: any[]; flows: any; pngs: string[] }) => {
      (window as any).__IMG_PARAMS__ = null;
      (window as any).__RUN_SEEDS__ = [];
      (window as any).__CREER__.setFakeJob('engines_list', { engines, wired_flows: ['image', 'animate'] });
      (window as any).__CREER__.setFakeJob('flows_get', { flows });
      (window as any).__CREER__.setFakeJob('flows_save', { ok: true });
      (window as any).__CREER__.setFakeJob('interpret', { kind: 'objet', species: 'none', element: 'none' });
      (window as any).__CREER__.setFakeJob('run_archetype', async (params: any, handlers: any) => {
        (window as any).__IMG_PARAMS__ = params;
        (window as any).__RUN_SEEDS__ = [...((window as any).__RUN_SEEDS__ || []), params.seed];
        for (let i = 0; i < pngs.length; i++) {
          handlers.onPartial({
            type: 'partial',
            index: i + 1,
            total: pngs.length,
            label: `picture ${i + 1}`,
            png_b64: pngs[i],
          });
          await new Promise((r) => setTimeout(r, 40));
        }
        return {
          clips: [{ path: 'C:/fake/sprites', clip: 'image' }],
          out_dir: '',
          engine: params.engine,
          engine_label: 'Krea2 Q2_K (local)',
        };
      });
      (window as any).__CREER__.setFakeJob('load_sprites', {
        width: 128,
        height: 128,
        directions: [{ dir: 'S', frames: pngs }],
      });
    },
    { engines: FAKE_ENGINES, flows: FAKE_FLOWS, pngs: [PNG_RED, PNG_GREEN, PNG_BLUE] },
  );
  // the registry is read once: reload it with the fakes in place
  await page.evaluate(() => (window as any).__CREER__.reloadEngines());
}

async function askImage(page: any, text: string) {
  await page.locator('.panel-tab[data-tab="creer"]').click();
  await page.evaluate(() => (window as any).__CREER__.setFlow('image'));
  await page.locator('#creer-input').fill(text);
  await page.locator('#creer-send').click();
  await expect(page.locator('#plan-card')).toBeVisible({ timeout: 60_000 });
}

/** The number of frames of the "image" tag (the imported clip). */
const tagLength = (page: any) =>
  page.evaluate(() => {
    const project = (window as any).project;
    const tag = project.tags.find((t: any) => String(t.name).startsWith('image'));
    return tag ? tag.end - tag.start + 1 : 0;
  });

test.describe('Partial results', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
    await fakePartialJob(page);
  });

  test.afterEach(async ({ tauriPage: page }) => {
    await resetProject(page);
    await page.locator('.panel-tab[data-tab="layers"]').click();
  });

  test('the pictures that arrive fill a strip in the chat, and the clip is imported after', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(180_000);
    await askImage(page, 'une épée de feu');
    await page.locator('#plan-launch').click();

    // three thumbnails, one per partial event
    await expect(page.locator('.partial-strip .partial-thumb')).toHaveCount(3, { timeout: 60_000 });
    // the counter says where we are
    await expect(page.locator('.partial-count')).toContainText('3 / 3');
    // and the three frames are imported
    await expect.poll(() => tagLength(page), { timeout: 60_000 }).toBe(3);
  });

  test('a thumbnail opens the picture big', async ({ tauriPage: page }) => {
    test.setTimeout(180_000);
    await askImage(page, 'une épée de feu');
    await page.locator('#plan-launch').click();
    await expect(page.locator('.partial-strip .partial-thumb')).toHaveCount(3, { timeout: 60_000 });

    await page.locator('.partial-strip .partial-thumb').first().click();
    await expect(page.locator('#partial-lightbox')).toBeVisible();
    await expect(page.locator('#partial-lightbox img')).toBeVisible();
    await page.locator('#partial-lightbox').click();
    await expect(page.locator('#partial-lightbox')).toBeHidden();
  });

  test('the job queue shows the last picture', async ({ tauriPage: page }) => {
    test.setTimeout(180_000);
    await askImage(page, 'une épée de feu');
    await page.locator('#plan-launch').click();
    await expect(page.locator('.partial-strip .partial-thumb')).toHaveCount(3, { timeout: 60_000 });

    await page.locator('#status-jobs').click();
    await expect(page.locator('#jobs-popover')).toBeVisible();
    await expect(page.locator('#jobs-list .job-thumb')).toBeVisible();
  });

  test('the plan card offers the variants, and the job gets the number asked for', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(180_000);
    await askImage(page, 'une épée de feu');

    // the chips: 1 (default), 2, 4
    const chips = page.locator('#plan-card .plan-choice .chip');
    await expect(chips).toHaveCount(3);
    await expect(chips.nth(0)).toHaveClass(/is-on/);

    await chips.nth(2).click();
    await expect(page.locator('#plan-card .plan-choice .chip').nth(2)).toHaveClass(/is-on/);
    // the estimate follows
    await expect(page.locator('#plan-card .plan-time')).toContainText('~20 min');

    await page.locator('#plan-launch').click();
    // one run per variant, each with its own seed (the variants are merged into one clip afterwards)
    await expect.poll(() => page.evaluate(() => (window as any).__RUN_SEEDS__?.length ?? 0)).toBe(4);
    const seeds = await page.evaluate(() => (window as any).__RUN_SEEDS__);
    expect(new Set(seeds).size).toBe(4);
  });
});

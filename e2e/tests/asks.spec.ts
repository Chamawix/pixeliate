import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject } from '../helpers';

// E2E tests for the QUESTIONS a workflow asks in the chat (the PxAsk node
// of the ComfyUI node pack, standard v2 §3).
//
// The job is faked: it emits the `ask` / `ask_timeout` events and the test
// checks the card, the controls, the answer that goes to `comfy_answer`
// and the messages of the chat.
//
// GPU-free: no ComfyUI, no card.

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

/** The plan the fake job plays: a list of {ask}, {timeout}, {wait}, {waitAnswer}. */
type Step =
  | { ask: any }
  | { timeout: any }
  | { wait: number }
  | { waitAnswer: number };

async function fakeAskJob(page: any) {
  await page.evaluate(
    ({ engines, flows, png }: { engines: any[]; flows: any; png: string }) => {
      const w = window as any;
      w.__ANSWERS__ = [];
      w.__ASK_PLAN__ = [];
      w.__CREER__.setFakeJob('engines_list', { engines, wired_flows: ['image', 'animate'] });
      w.__CREER__.setFakeJob('flows_get', { flows });
      w.__CREER__.setFakeJob('flows_save', { ok: true });
      w.__CREER__.setFakeJob('interpret', { kind: 'objet', species: 'none', element: 'none' });
      // the answer goes back to the workflow through this CPU job
      w.__CREER__.setFakeJob('comfy_answer', async (params: any) => {
        w.__ANSWERS__.push(params);
        return { ok: true };
      });
      w.__CREER__.setFakeJob('run_archetype', async (params: any, handlers: any) => {
        const plan: Step[] = w.__ASK_PLAN__ || [];
        for (const step of plan) {
          if ((step as any).ask) handlers.onAsk((step as any).ask);
          if ((step as any).timeout) handlers.onAskTimeout((step as any).timeout);
          if ((step as any).wait) await new Promise((r) => setTimeout(r, (step as any).wait));
          if ((step as any).waitAnswer) {
            const want = (step as any).waitAnswer;
            for (let i = 0; i < 60; i++) {
              if (w.__ANSWERS__.length >= want) break;
              await new Promise((r) => setTimeout(r, 100));
            }
          }
        }
        return {
          clips: [{ path: 'C:/fake/sprites', clip: 'image' }],
          out_dir: '',
          engine: params.engine,
          engine_label: 'Krea2 Q2_K (local)',
        };
      });
      w.__CREER__.setFakeJob('load_sprites', {
        width: 128,
        height: 128,
        directions: [{ dir: 'S', frames: [png] }],
      });
    },
    { engines: FAKE_ENGINES, flows: FAKE_FLOWS, png: PNG_RED },
  );
  // the registry is read once: reload it with the fakes in place
  await page.evaluate(() => (window as any).__CREER__.reloadEngines());
}

/** The plan the fake job will play. */
async function setPlan(page: any, plan: Step[]) {
  await page.evaluate((p: any) => {
    (window as any).__ASK_PLAN__ = p;
  }, plan);
}

async function askImage(page: any, text: string) {
  await page.locator('.panel-tab[data-tab="creer"]').click();
  await page.evaluate(() => (window as any).__CREER__.setFlow('image'));
  await page.locator('#creer-input').fill(text);
  await page.locator('#creer-send').click();
  await expect(page.locator('#plan-card')).toBeVisible({ timeout: 60_000 });
}

/** The answers the app sent to `comfy_answer`. */
const answers = (page: any) => page.evaluate(() => (window as any).__ANSWERS__);

test.describe('The questions a workflow asks', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
    await fakeAskJob(page);
  });

  test.afterEach(async ({ tauriPage: page }) => {
    // a test may switch the language: the next one starts in English
    await page.evaluate(() => (window as any).__I18N__.setLang('en'));
    // the lightbox of a picture stays over the window: close it
    await page.evaluate(() => {
      const box = document.getElementById('partial-lightbox');
      if (box) box.style.display = 'none';
    });
    // the job finishes its import before the next test starts
    await page
      .waitForFunction(
        () => !(window as any).__CREER__.jobs.some((j: any) => j.status === 'run'),
        undefined,
        { timeout: 20_000 },
      )
      .catch(() => {});
    await resetProject(page);
    await page.locator('.panel-tab[data-tab="layers"]').click();
  });

  test('a confirm question shows the pictures and the two buttons; answering sends "yes"', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(180_000);
    await setPlan(page, [
      {
        ask: {
          ask_id: 'a1',
          mode: 'confirm',
          question: 'Is this shape right?',
          options: [],
          default: 'yes',
          timeout_s: 0,
          images_b64: [PNG_RED, PNG_GREEN],
        },
      },
      { waitAnswer: 1 },
    ]);
    await askImage(page, 'une épée de feu');
    await page.locator('#plan-launch').click();

    const card = page.locator('.ask-card').last();
    await expect(card).toBeVisible({ timeout: 60_000 });
    await expect(card.locator('.ask-q')).toHaveText('Is this shape right?');
    // the pictures of the question
    await expect(card.locator('.ask-img')).toHaveCount(2);
    await expect(card.locator('.ask-img').first()).toBeVisible();
    // the two buttons
    await expect(card.locator('.ask-yes')).toHaveText('Yes');
    await expect(card.locator('.ask-redo')).toHaveText('Try again');

    await card.locator('.ask-yes').click();

    await expect.poll(() => answers(page)).toEqual([{ ask_id: 'a1', answer: 'yes' }]);
    // the answer is written in the message and the controls are frozen
    await expect(card.locator('.ask-answer')).toHaveText('You chose: Yes');
    await expect(card.locator('.ask-yes')).toBeDisabled();
    await expect(card.locator('.ask-redo')).toBeDisabled();
  });

  test('a picture of the question opens big', async ({ tauriPage: page }) => {
    test.setTimeout(180_000);
    await setPlan(page, [
      {
        ask: {
          ask_id: 'a1',
          mode: 'confirm',
          question: 'Is this shape right?',
          options: [],
          default: 'yes',
          timeout_s: 0,
          images_b64: [PNG_RED],
        },
      },
    ]);
    await askImage(page, 'une épée de feu');
    await page.locator('#plan-launch').click();

    const card = page.locator('.ask-card').last();
    await expect(card.locator('.ask-img')).toBeVisible({ timeout: 60_000 });
    await card.locator('.ask-img').first().click();
    await expect(page.locator('#partial-lightbox')).toBeVisible();
    await expect(page.locator('#partial-lightbox img')).toBeVisible();
    // close it: it covers the window
    await page.locator('#partial-lightbox').click();
    await expect(page.locator('#partial-lightbox')).toBeHidden();
  });

  test('"Try again" sends "redo" and says it starts again with another seed', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(180_000);
    await setPlan(page, [
      {
        ask: {
          ask_id: 'a1',
          mode: 'confirm',
          question: 'Is this shape right?',
          options: [],
          default: 'yes',
          timeout_s: 0,
          images_b64: [],
        },
      },
      { waitAnswer: 1 },
    ]);
    await askImage(page, 'une épée de feu');
    await page.locator('#plan-launch').click();

    const card = page.locator('.ask-card').last();
    await expect(card.locator('.ask-redo')).toBeVisible({ timeout: 60_000 });
    await card.locator('.ask-redo').click();

    await expect.poll(() => answers(page)).toEqual([{ ask_id: 'a1', answer: 'redo' }]);
    await expect(card.locator('.ask-answer')).toHaveText('I am starting again with another seed…');
    await expect(card.locator('.ask-yes')).toBeDisabled();
  });

  test('a choose question shows a grid; clicking a picture sends its index', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(180_000);
    await setPlan(page, [
      {
        ask: {
          ask_id: 'c1',
          mode: 'choose',
          question: 'Which one?',
          options: [],
          default: '0',
          timeout_s: 0,
          images_b64: [PNG_RED, PNG_GREEN, PNG_BLUE],
        },
      },
      { waitAnswer: 1 },
    ]);
    await askImage(page, 'une épée de feu');
    await page.locator('#plan-launch').click();

    const card = page.locator('.ask-card').last();
    await expect(card.locator('.ask-img')).toHaveCount(3, { timeout: 60_000 });
    await expect(card.locator('.ask-imgs')).toHaveClass(/ask-imgs-grid/);

    await card.locator('.ask-img').nth(2).click();
    await expect.poll(() => answers(page)).toEqual([{ ask_id: 'c1', answer: '2' }]);
    await expect(card.locator('.ask-answer')).toHaveText('You chose: 2');
  });

  test('a choose question that allows several pictures waits for the validation', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(180_000);
    await setPlan(page, [
      {
        ask: {
          ask_id: 'c2',
          mode: 'choose',
          question: 'Which ones?',
          options: ['multi'],
          default: '0',
          timeout_s: 0,
          images_b64: [PNG_RED, PNG_GREEN, PNG_BLUE],
        },
      },
      { waitAnswer: 1 },
    ]);
    await askImage(page, 'une épée de feu');
    await page.locator('#plan-launch').click();

    const card = page.locator('.ask-card').last();
    await expect(card.locator('.ask-validate')).toBeVisible({ timeout: 60_000 });
    // nothing picked yet: the button waits
    await expect(card.locator('.ask-validate')).toBeDisabled();

    await card.locator('.ask-img').nth(0).click();
    await card.locator('.ask-img').nth(2).click();
    await expect(card.locator('.ask-img').nth(0)).toHaveClass(/is-picked/);
    await expect(card.locator('.ask-validate')).toBeEnabled();

    await card.locator('.ask-validate').click();
    await expect.poll(() => answers(page)).toEqual([{ ask_id: 'c2', answer: '0,2' }]);
    await expect(card.locator('.ask-answer')).toHaveText('You chose: 0,2');
  });

  test('a text question shows a field; Enter sends the text', async ({ tauriPage: page }) => {
    test.setTimeout(180_000);
    await setPlan(page, [
      {
        ask: {
          ask_id: 't1',
          mode: 'text',
          question: 'What is the character?',
          options: [],
          default: 'knight',
          timeout_s: 0,
          images_b64: [],
        },
      },
      { waitAnswer: 1 },
    ]);
    await askImage(page, 'une épée de feu');
    await page.locator('#plan-launch').click();

    const card = page.locator('.ask-card').last();
    const field = card.locator('.ask-text');
    await expect(field).toBeVisible({ timeout: 60_000 });
    await expect(card.locator('.ask-send')).toHaveText('Send');

    await field.fill('a blue dragon');
    await field.press('Enter');
    await expect.poll(() => answers(page)).toEqual([{ ask_id: 't1', answer: 'a blue dragon' }]);
    await expect(card.locator('.ask-answer')).toHaveText('You chose: a blue dragon');
    await expect(field).toBeDisabled();
  });

  test('an option question shows one button per option', async ({ tauriPage: page }) => {
    test.setTimeout(180_000);
    await setPlan(page, [
      {
        ask: {
          ask_id: 'o1',
          mode: 'option',
          question: 'Which mood?',
          options: ['happy', 'angry'],
          default: 'happy',
          timeout_s: 0,
          images_b64: [],
        },
      },
      { waitAnswer: 1 },
    ]);
    await askImage(page, 'une épée de feu');
    await page.locator('#plan-launch').click();

    const card = page.locator('.ask-card').last();
    await expect(card.locator('.ask-option')).toHaveCount(2, { timeout: 60_000 });
    await expect(card.locator('.ask-option').first()).toHaveText('happy');

    await card.locator('.ask-option').nth(1).click();
    await expect.poll(() => answers(page)).toEqual([{ ask_id: 'o1', answer: 'angry' }]);
    await expect(card.locator('.ask-answer')).toHaveText('You chose: angry');
    await expect(card.locator('.ask-option').first()).toBeDisabled();
  });

  test('the countdown is shown and the timeout takes the default answer', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(180_000);
    await setPlan(page, [
      {
        ask: {
          ask_id: 'x1',
          mode: 'confirm',
          question: 'Is this shape right?',
          options: [],
          default: 'yes',
          timeout_s: 600,
          images_b64: [],
        },
      },
      { wait: 2500 },
      { timeout: { ask_id: 'x1', answer: 'yes' } },
      { wait: 200 },
    ]);
    await askImage(page, 'une épée de feu');
    await page.locator('#plan-launch').click();

    const card = page.locator('.ask-card').last();
    const countdown = card.locator('.ask-countdown');
    await expect(countdown).toHaveText(/default answer in \d+:\d\d/, { timeout: 60_000 });
    // the counter starts at the timeout of the question
    const shown = await countdown.textContent();
    const [mm, ss] = String(shown).replace(/.*in /, '').split(':');
    const seconds = Number(mm) * 60 + Number(ss);
    expect(seconds).toBeGreaterThan(590);
    expect(seconds).toBeLessThanOrEqual(600);

    // nobody answered: the default is taken and said
    await expect(card.locator('.ask-answer')).toHaveText(
      'No answer: the default answer was taken (Yes)',
      { timeout: 60_000 },
    );
    await expect(card.locator('.ask-yes')).toBeDisabled();
  });

  test('a question in {en, fr, es} follows the language of the interface', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(180_000);
    await setPlan(page, [
      {
        ask: {
          ask_id: 'l1',
          mode: 'confirm',
          question: { en: 'Is this shape right?', fr: 'Cette forme te va ?', es: '¿Te sirve esta forma?' },
          options: [],
          default: 'yes',
          timeout_s: 0,
          images_b64: [],
        },
      },
      { waitAnswer: 1 },
    ]);
    await page.evaluate(() => (window as any).__I18N__.setLang('fr'));
    await askImage(page, 'une épée de feu');
    await page.locator('#plan-launch').click();

    const card = page.locator('.ask-card').last();
    await expect(card.locator('.ask-q')).toHaveText('Cette forme te va ?', { timeout: 60_000 });

    // and the buttons speak the same language
    await expect(card.locator('.ask-yes')).toHaveText('Oui');
    await expect(card.locator('.ask-redo')).toHaveText('Refaire');

    // the language changes: the open question follows
    await page.evaluate(() => (window as any).__I18N__.setLang('es'));
    await expect(card.locator('.ask-q')).toHaveText('¿Te sirve esta forma?');
  });

  test('the job queue says it waits for an answer and links to the question', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(180_000);
    await setPlan(page, [
      {
        ask: {
          ask_id: 'q1',
          mode: 'confirm',
          question: 'Is this shape right?',
          options: [],
          default: 'yes',
          timeout_s: 0,
          images_b64: [],
        },
      },
      { waitAnswer: 1 },
    ]);
    await askImage(page, 'une épée de feu');
    await page.locator('#plan-launch').click();
    await expect(page.locator('.ask-card')).toBeVisible({ timeout: 60_000 });

    await page.locator('#status-jobs').click();
    await expect(page.locator('#jobs-popover')).toBeVisible();
    await expect(page.locator('#jobs-list .job-ask')).toContainText('Waiting for your answer');

    // the link brings the question back into view
    await page.locator('#jobs-list .job-ask-link').click();
    await page.waitForTimeout(600);
    const inView = await page.evaluate(() => {
      const card = document.querySelector('.ask-card');
      const log = document.getElementById('creer-log');
      if (!card || !log) return false;
      const c = card.getBoundingClientRect();
      const l = log.getBoundingClientRect();
      return c.bottom > l.top && c.top < l.bottom;
    });
    expect(inView).toBe(true);
  });

  test('a night job gathers the questions it answered by itself', async ({ tauriPage: page }) => {
    test.setTimeout(180_000);
    await setPlan(page, [
      {
        ask: {
          ask_id: 'n1',
          mode: 'confirm',
          question: 'Is this shape right?',
          options: [],
          default: 'yes',
          timeout_s: 60,
          images_b64: [],
        },
      },
      { wait: 200 },
      { timeout: { ask_id: 'n1', answer: 'yes' } },
      { wait: 200 },
    ]);
    await askImage(page, 'une épée de feu');
    await page.locator('#plan-night').click();
    await expect.poll(() => page.evaluate(() => (window as any).__CREER__.jobs.map((j: any) => j.status))).toContain(
      'night',
    );

    // the night queue waits for 23:00: the job starts now
    await page.evaluate(() => {
      const job = (window as any).__CREER__.jobs.find((j: any) => j.status === 'night');
      if (job) job.status = 'wait';
    });

    // the question answers itself
    const card = page.locator('.ask-card').last();
    await expect(card.locator('.ask-answer')).toHaveText(
      'No answer: the default answer was taken (Yes)',
      { timeout: 60_000 },
    );
    // and the summary comes when the job ends
    await expect(page.locator('#creer-log')).toContainText(
      'During the night, 1 question got its default answer',
      { timeout: 60_000 },
    );
    await expect(page.locator('#creer-log')).toContainText('Is this shape right?');
  });
});

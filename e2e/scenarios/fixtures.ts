import { test as base, chromium, type Page } from '@playwright/test';

// Fixture for the usage scenarios: the real Pixeliate app, driven like a user.
//
// Differences from ../fixtures.ts (the regression suite):
//   * the language and the window size are per test (options);
//   * the first-launch window (machine analysis) is NOT suppressed;
//   * the interpreter is pinned to the "rules" engine (no model server).

const DEBUG_PORT = 9222;
const CDP_URL = `http://127.0.0.1:${DEBUG_PORT}`;

export type Lang = 'en' | 'fr' | 'es';

export const test = base.extend<{
  tauriPage: Page;
  lang: Lang;
  firstLaunch: boolean;
  winWidth: number;
  winHeight: number;
}>({
  lang: ['fr', { option: true }],
  firstLaunch: [false, { option: true }],
  winWidth: [1280, { option: true }],
  winHeight: [800, { option: true }],
  tauriPage: async ({ lang, firstLaunch, winWidth, winHeight }, use, testInfo) => {
    const browser = await chromium.connectOverCDP(CDP_URL);
    const context = browser.contexts()[0];
    const pages = context.pages();
    const page = pages[0];
    if (!page) throw new Error('No page found in attached WebView2 context');

    // The app reads the language and the first-run flag at boot: set them,
    // then reload so the app really starts in that state.
    await page.waitForSelector('#pixel-canvas', { state: 'attached', timeout: 30_000 });
    await page.evaluate(
      ({ lang, firstLaunch }) => {
        try {
          localStorage.setItem('pixeliate.lang', lang);
          localStorage.setItem('pixeliate.interpEngine', 'rules'); // no model server
          if (firstLaunch) localStorage.removeItem('pixeliate.firstRun.done');
          else localStorage.setItem('pixeliate.firstRun.done', '1');
        } catch {
          /* private mode */
        }
      },
      { lang, firstLaunch },
    );
    await page.reload();
    await page.waitForSelector('#pixel-canvas', { state: 'visible', timeout: 30_000 });
    try {
      await page.setViewportSize({ width: winWidth, height: winHeight });
    } catch {
      /* the WebView may refuse the resize: the real window size is then used */
    }
    await page.waitForTimeout(900);

    await use(page);

    if (testInfo.status !== 'passed') {
      await page.screenshot({ path: testInfo.outputDir + '/failure-screenshot.png' });
    }
  },
});

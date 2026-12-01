import { test as base, chromium, type Page } from '@playwright/test';

// Fixture that connects Playwright to the already-running Pixeliate app
// via Chrome DevTools Protocol (CDP). The app is started in globalSetup.

const DEBUG_PORT = 9222;
const CDP_URL = `http://127.0.0.1:${DEBUG_PORT}`;

// The suite must not depend on the OS language: every run uses English.
// PIXELIATE_E2E_LANG overrides it (the UX audit uses it to shoot the app in
// French or Spanish).
export const E2E_LANG = process.env.PIXELIATE_E2E_LANG || 'en';

type Fixtures = {
  tauriPage: Page;
};

export const test = base.extend<Fixtures>({
  tauriPage: async ({}, use, testInfo) => {
    const browser = await chromium.connectOverCDP(CDP_URL);
    const context = browser.contexts()[0];
    const pages = context.pages();
    const page = pages[0];
    if (!page) {
      throw new Error('No page found in attached WebView2 context');
    }

    // Pin the language before the app script runs on the next navigation…
    try {
      await context.addInitScript((lang: string) => {
        try {
          localStorage.setItem('pixeliate.lang', lang);
          // the first-launch machine analysis would cover the whole window
          localStorage.setItem('pixeliate.firstRun.done', '1');
          localStorage.setItem('pixeliate.interpEngine', 'rules');   // no model server in tests
          // an autosave left by an earlier, interrupted run would show the recovery banner over the menus
          localStorage.removeItem('pixeliate_autosave');
        } catch {
          /* localStorage may be unavailable */
        }
      }, E2E_LANG);
    } catch {
      /* not fatal: the explicit switch below still applies */
    }
    // …and switch the running app to it right away.
    try {
      await page.waitForSelector('#pixel-canvas', { state: 'attached', timeout: 30_000 });
      await page.evaluate((lang: string) => {
        try {
          localStorage.setItem('pixeliate.lang', lang);
          localStorage.setItem('pixeliate.firstRun.done', '1');
          localStorage.setItem('pixeliate.interpEngine', 'rules');
        } catch {
          /* ignore */
        }
        // the app may already be up with the first-launch dialog open
        const m = document.getElementById('machine-modal');
        if (m) m.style.display = 'none';
        // same for the crash-recovery banner: it covers the menu bar and is not part of any test
        try { localStorage.removeItem('pixeliate_autosave'); } catch { /* ignore */ }
        const banner = document.getElementById('recovery-banner');
        if (banner) banner.remove();
        const i18n = (window as any).__I18N__;
        if (i18n && typeof i18n.setLang === 'function') i18n.setLang(lang);
      }, E2E_LANG);
    } catch {
      /* the app may still be starting; the tests will fail loudly if needed */
    }

    await use(page);

    // Save failure artifacts
    if (testInfo.status !== 'passed') {
      await page.screenshot({
        path: testInfo.outputDir + '/failure-screenshot.png',
      });
    }
  },
});

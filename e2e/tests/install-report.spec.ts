import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject } from '../helpers';

// E2E for « Partager un rapport d'installation » (W27, docs/INSTALL_REPORTS.md):
//   • the dialog opens from Preferences > My machine, and from the first-launch machine analysis;
//   • it shows the whole report, Escape closes it, the focus goes into it;
//   • choosing the outcome or typing a note rebuilds the report (the job is asked again);
//   • Copy puts the report on the clipboard;
//   • Open on GitHub opens the prefilled issue form, through the shell plugin, and nothing else:
//     a link that is not the repository's is refused, and so is a click before an outcome is chosen.
//
// GPU-free and network-free: the job is faked (__CREER__.setFakeJob), the shell opener is stubbed in the page
// (the app's setFakeOpener test seam records the link, so no browser is opened).

const PREFIX = 'https://github.com/Chamawix/pixeliate/issues/new?template=install_report.yml';

/** Fake job answer: the report with the choices it was given, and the issue URL built from it. */
async function fakeInstallReport(page: any) {
  await page.evaluate((prefix: string) => {
    const w = window as any;
    w.__REPORT_CALLS__ = [];
    w.__CREER__.setFakeJob('install_report', (params: any) => {
      w.__REPORT_CALLS__.push({ outcome: params.outcome, note: params.note, errors: params.errors });
      const report = [
        '```text',
        'report: 1',
        'pixeliate: 0.1.0',
        'os: Windows 11',
        'gpu: E2E fake card',
        'gpu_vram_gb: 6.0',
        'outcome: ' + (params.outcome || ''),
        'note: ' + (params.note || ''),
        'errors: ' + (params.errors || []).length,
        '```',
      ].join('\n');
      const url = prefix + '&title=' + encodeURIComponent('Install report')
        + '&outcome=' + encodeURIComponent(params.outcome || '')
        + '&report=' + encodeURIComponent(report);
      // a note of « evil » answers with a link that is not the repository's: the app must refuse it
      return { status: 'ok', report, url: params.note === 'evil' ? 'https://example.com/evil' : url };
    });
  }, PREFIX);
}

/** Stub the shell opener: the app's test seam records each link instead of opening a browser.
 *  (Wrapping window.__TAURI_INTERNALS__.invoke does not work: Tauri defines it read-only.) */
async function stubOpener(page: any) {
  await page.evaluate(() => {
    const w = window as any;
    w.__OPENED__ = [];
    w.__CREER__.setFakeOpener((url: string) => { w.__OPENED__.push(url); });
  });
}

/** Stub the clipboard: the text Copy writes is kept in the page, to be read back. */
async function stubClipboard(page: any) {
  await page.evaluate(() => {
    const w = window as any;
    w.__COPIED__ = null;
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText: async (text: string) => { w.__COPIED__ = text; } },
    });
  });
}

/** Open the dialog the way a user does: Preferences > My machine > Share an install report. */
async function openFromPreferences(page: any) {
  await page.locator('#btn-preferences').click();
  await page.locator('.prefs-tab[data-tab="machine"]').click();
  await page.locator('#prefs-report').click();
  await expect(page.locator('#report-modal')).toBeVisible();
  await expect(page.locator('#report-text')).toHaveValue(/report: 1/);
}

test.describe('Install report (W27)', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
    await fakeInstallReport(page);
    await stubOpener(page);
    await stubClipboard(page);
  });

  test('opens from Preferences > My machine, shows the whole report, focus goes in, Escape closes it', async ({ tauriPage: page }) => {
    await openFromPreferences(page);
    await expect(page.locator('#report-text')).toHaveValue(/gpu: E2E fake card/);
    await expect(page.locator('#report-text')).toHaveValue(/errors: 0/);
    const focusInDialog = await page.evaluate(() => !!document.activeElement?.closest('#report-modal'));
    expect(focusInDialog).toBe(true);

    await page.keyboard.press('Escape');
    await expect(page.locator('#report-modal')).toBeHidden();
  });

  test('opens from the first-launch machine analysis as a secondary link', async ({ tauriPage: page }) => {
    await page.locator('#btn-preferences').click();
    await page.locator('.prefs-tab[data-tab="machine"]').click();
    await page.locator('#prefs-redo').click();
    await expect(page.locator('#machine-modal')).toBeVisible();
    await page.locator('#machine-report').click();
    await expect(page.locator('#report-modal')).toBeVisible();
    await expect(page.locator('#report-text')).toHaveValue(/report: 1/);
    await page.keyboard.press('Escape');
    await expect(page.locator('#report-modal')).toBeHidden();
  });

  test('the outcome and the note rebuild the report', async ({ tauriPage: page }) => {
    await openFromPreferences(page);
    await page.selectOption('#report-outcome', 'It partly works');
    await expect(page.locator('#report-text')).toHaveValue(/outcome: It partly works/);

    await page.fill('#report-note', 'runs, but slowly');
    await expect(page.locator('#report-text')).toHaveValue(/note: runs, but slowly/);

    const calls = await page.evaluate(() => (window as any).__REPORT_CALLS__);
    expect(calls.length).toBeGreaterThanOrEqual(3);
    expect(calls[calls.length - 1]).toMatchObject({ outcome: 'It partly works', note: 'runs, but slowly' });
  });

  test('Copy puts the report on the clipboard', async ({ tauriPage: page }) => {
    await openFromPreferences(page);
    await page.locator('#report-copy').click();
    await expect.poll(async () => page.evaluate(() => (window as any).__COPIED__)).not.toBeNull();
    const copied = await page.evaluate(() => (window as any).__COPIED__);
    const shown = await page.locator('#report-text').inputValue();
    expect(copied).toBe(shown);
    expect(copied).toContain('report: 1');
  });

  test('Open on GitHub opens the prefilled issue form through the shell, and nothing else', async ({ tauriPage: page }) => {
    await openFromPreferences(page);
    await page.selectOption('#report-outcome', 'It works');
    await expect(page.locator('#report-text')).toHaveValue(/outcome: It works/);

    await page.locator('#report-open').click();
    await expect.poll(async () => page.evaluate(() => (window as any).__OPENED__.length)).toBe(1);
    const [opened] = await page.evaluate(() => (window as any).__OPENED__);
    expect(opened.startsWith(PREFIX)).toBe(true);
    expect(opened).toContain('outcome=It%20works');
  });

  test('a link that is not the repository is refused, and says so', async ({ tauriPage: page }) => {
    await openFromPreferences(page);
    await page.selectOption('#report-outcome', 'It does not work');
    await page.fill('#report-note', 'evil');
    await expect(page.locator('#report-text')).toHaveValue(/note: evil/);

    await page.locator('#report-open').click();
    await expect(page.locator('#report-status')).toContainText('Only links to the Pixeliate repository');
    const opened = await page.evaluate(() => (window as any).__OPENED__.length);
    expect(opened).toBe(0);
  });

  test('Open on GitHub asks for an outcome first', async ({ tauriPage: page }) => {
    await openFromPreferences(page);
    await page.locator('#report-open').click();
    await expect(page.locator('#report-status')).toContainText('Choose how it went first.');
    const opened = await page.evaluate(() => (window as any).__OPENED__.length);
    expect(opened).toBe(0);
  });
});

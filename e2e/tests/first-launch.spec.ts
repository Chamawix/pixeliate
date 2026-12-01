import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject } from '../helpers';

// First launch ("Analyse de ta machine") and Preferences. The probe is a real CPU job (nvidia-smi, psutil): no GPU
// work, no model.

test.describe('First launch and Preferences', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });
  test.afterEach(async ({ tauriPage: page }) => {
    await resetProject(page);
    await page.locator('.panel-tab[data-tab="layers"]').click();
  });

  test('the machine analysis shows the hardware and preselects the recommended tier', async ({ tauriPage: page }) => {
    test.setTimeout(120_000);
    await page.evaluate(() => (window as any).__CREER__.openMachineModal());
    await expect(page.locator('#machine-modal')).toBeVisible();

    // the CPU probe answers: the measured hardware and the four tiers appear
    await expect(page.locator('#machine-hw')).not.toBeEmpty({ timeout: 60_000 });
    const tiers = await page.locator('#machine-tiers [data-tier]').evaluateAll((n: any[]) => n.map((x) => x.dataset.tier));
    expect(tiers.sort()).toEqual(['full', 'high', 'light', 'none']);

    await expect
      .poll(() => page.evaluate(() => !!(window as any).__CREER__.machineProfile), { timeout: 60_000 })
      .toBe(true);
    const profile = await page.evaluate(() => (window as any).__CREER__.machineProfile);
    expect(['high', 'full', 'light', 'none']).toContain(profile.tier);
    expect(profile.ram_gb).toBeGreaterThan(0);
    expect(profile.disk_free_gb).toBeGreaterThan(0);

    // the recommended tier is the selected one
    await expect(page.locator(`#machine-tiers [data-tier="${profile.tier}"]`)).toHaveClass(/is-on/);

    // choosing a tier is remembered and shown in Preferences
    await page.locator('#machine-go').click();
    await expect(page.locator('#machine-modal')).toBeHidden();
    expect(await page.evaluate(() => localStorage.getItem('pixeliate.tier'))).toBe(profile.tier);
    expect(await page.evaluate(() => (window as any).__CREER__.tier)).toBe(profile.tier);
  });

  test('"Plus tard" closes the dialog without installing anything', async ({ tauriPage: page }) => {
    await page.evaluate(() => (window as any).__CREER__.openMachineModal());
    await expect(page.locator('#machine-modal')).toBeVisible();
    await page.locator('#machine-later').click();
    await expect(page.locator('#machine-modal')).toBeHidden();
  });

  test('Preferences open from the gear with five tabs and close again', async ({ tauriPage: page }) => {
    await page.locator('#btn-preferences').click();
    await expect(page.locator('#prefs-modal')).toBeVisible();
    await expect(page.locator('#prefs-tabs > *')).toHaveCount(5);
    // each tab renders something
    const n = await page.locator('#prefs-tabs > *').count();
    for (let i = 0; i < n; i++) {
      await page.locator('#prefs-tabs > *').nth(i).click();
      await expect(page.locator('#prefs-body')).not.toBeEmpty();
    }
    await page.locator('#prefs-close').click();
    await expect(page.locator('#prefs-modal')).toBeHidden();
  });

  test('every dialog stays inside the window at 1280x650', async ({ tauriPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 650 });
    try {
      for (const open of [
        () => (window as any).__CREER__.openMachineModal(),
        () => (window as any).__CREER__.openPrefs('creations'),
      ]) {
        await page.evaluate(open);
        const box = await page.evaluate(() => {
          const ov = [...document.querySelectorAll('.overlay')].find((o) => getComputedStyle(o).display !== 'none');
          const r = (ov!.firstElementChild as HTMLElement).getBoundingClientRect();
          return { top: r.top, bottom: r.bottom, h: window.innerHeight };
        });
        expect(box.top).toBeGreaterThanOrEqual(0);
        expect(box.bottom).toBeLessThanOrEqual(box.h);
        await page.evaluate(() => {
          for (const id of ['machine-modal', 'prefs-modal']) {
            const m = document.getElementById(id);
            if (m) m.style.display = 'none';
          }
        });
      }
    } finally {
      await page.setViewportSize({ width: 1280, height: 900 });
    }
  });
});

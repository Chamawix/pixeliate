import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject } from '../helpers';
import type { Page } from '@playwright/test';

// The i18n switch (EN / FR / ES). GPU-free: nothing here touches a diffusion
// model — the only job started is the CPU "list_outputs" of the import
// dialog, which is a file listing.

/** Open View ▸ Language and click one of the three entries. */
async function pickLanguage(page: Page, code: 'en' | 'fr' | 'es') {
  await page.locator('.menu-item[data-menu="view"]').click();
  const item = page.locator(`#menu-dropdown .dd-item[data-i18n-key="menu.view.language.${code}"]`);
  await expect(item).toBeVisible();
  await item.click();
  await page.waitForTimeout(150);
}

async function currentLang(page: Page): Promise<string> {
  return page.evaluate(() => (window as any).__I18N__.getLang());
}

test.describe('i18n — English / French / Spanish', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });

  // Leave the app as we found it: English, empty project, Layers tab.
  test.afterEach(async ({ tauriPage: page }) => {
    await page.evaluate(() => {
      try {
        localStorage.setItem('pixeliate.lang', 'en');
      } catch {
        /* ignore */
      }
      const i18n = (window as any).__I18N__;
      if (i18n && typeof i18n.setLang === 'function') i18n.setLang('en');
    });
    await resetProject(page);
    await page.locator('.panel-tab[data-tab="layers"]').click();
  });

  test('the app starts in English and the View menu offers the three languages', async ({
    tauriPage: page,
  }) => {
    expect(await currentLang(page)).toBe('en');
    await expect(page.locator('.menu-item[data-menu="file"] [data-i18n="menu.file"]')).toHaveText('File');

    await page.locator('.menu-item[data-menu="view"]').click();
    for (const code of ['en', 'fr', 'es']) {
      await expect(
        page.locator(`#menu-dropdown .dd-item[data-i18n-key="menu.view.language.${code}"]`),
      ).toBeVisible();
    }
    // The active language carries the radio check.
    await expect(
      page.locator('#menu-dropdown .dd-item[data-i18n-key="menu.view.language.en"]'),
    ).toContainText('✓');
    await page.locator('.menu-item[data-menu="view"]').click();
  });

  test('switching to French changes the menu, the Créer panel and the import dialog', async ({
    tauriPage: page,
  }) => {
    // File menu label
    await expect(page.locator('.menu-item[data-menu="file"] [data-i18n="menu.file"]')).toHaveText('File');

    await pickLanguage(page, 'fr');
    expect(await currentLang(page)).toBe('fr');

    // 1 — the top menu is translated
    await expect(page.locator('.menu-item[data-menu="file"] [data-i18n="menu.file"]')).toHaveText(
      'Fichier',
    );
    await expect(page.locator('.menu-item[data-menu="view"] [data-i18n="menu.view"]')).toHaveText(
      'Affichage',
    );

    // 2 — a Creature panel label is translated
    await page.locator('.panel-tab[data-tab="creer"]').click();
    await expect(page.locator('#creer-send')).toHaveText('Envoyer');
    await expect(page.locator('.panel-tab[data-tab="quality"]')).toContainText('Qualité');

    // 3 — the import dialog title is translated
    await page.locator('.menu-item[data-menu="file"]').click();
    await page.locator('#menu-dropdown .dd-item[data-i18n-key="menu.file.import_sequence"]').click();
    await expect(page.locator('#import-seq-dialog')).toBeVisible();
    await expect(page.locator('#import-seq-dialog [data-i18n="dialog.import.title"]')).toHaveText(
      'Importer une séquence de sprites',
    );
    await page.locator('#import-seq-cancel').click();
    await expect(page.locator('#import-seq-dialog')).toBeHidden();

    // The choice is remembered.
    const stored = await page.evaluate(() => localStorage.getItem('pixeliate.lang'));
    expect(stored).toBe('fr');
  });

  test('switching to Spanish changes the same texts', async ({ tauriPage: page }) => {
    await pickLanguage(page, 'es');
    expect(await currentLang(page)).toBe('es');

    await expect(page.locator('.menu-item[data-menu="file"] [data-i18n="menu.file"]')).toHaveText(
      'Archivo',
    );

    await page.locator('.panel-tab[data-tab="creer"]').click();
    await expect(page.locator('#creer-send')).toHaveText('Enviar');
    await expect(page.locator('.panel-tab[data-tab="quality"]')).toContainText('Calidad');

    await page.locator('.menu-item[data-menu="file"]').click();
    await page.locator('#menu-dropdown .dd-item[data-i18n-key="menu.file.import_sequence"]').click();
    await expect(page.locator('#import-seq-dialog')).toBeVisible();
    await expect(page.locator('#import-seq-dialog [data-i18n="dialog.import.title"]')).toHaveText(
      'Importar una secuencia de sprites',
    );
    await page.locator('#import-seq-cancel').click();
    await expect(page.locator('#import-seq-dialog')).toBeHidden();
  });

  test('going back to English restores the original texts', async ({ tauriPage: page }) => {
    await pickLanguage(page, 'fr');
    await expect(page.locator('.menu-item[data-menu="file"] [data-i18n="menu.file"]')).toHaveText(
      'Fichier',
    );

    await pickLanguage(page, 'en');
    expect(await currentLang(page)).toBe('en');
    await expect(page.locator('.menu-item[data-menu="file"] [data-i18n="menu.file"]')).toHaveText(
      'File',
    );

    await page.locator('.panel-tab[data-tab="creer"]').click();
    await expect(page.locator('#creer-send')).toHaveText('Send');
    await expect(page.locator('.panel-tab[data-tab="quality"]')).toContainText('Quality');
  });

  test('no key is missing: the console warns once per unknown key', async ({ tauriPage: page }) => {
    const warnings: string[] = [];
    page.on('console', (msg) => {
      if (msg.type() === 'warning' && msg.text().includes('[i18n]')) warnings.push(msg.text());
    });

    await pickLanguage(page, 'fr');
    await pickLanguage(page, 'es');
    await pickLanguage(page, 'en');
    await page.waitForTimeout(300);

    expect(warnings).toEqual([]);
  });
});

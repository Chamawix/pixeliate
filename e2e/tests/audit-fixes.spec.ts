import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject, drawPixel, getPixel, clickUndo } from '../helpers';
import type { Page } from '@playwright/test';

// Regression tests for the UX audit fixes of 2026-11-26.
// Every test here is GPU-free: nothing clicks Generate / Valider / Inpaint /
// Upscale / Remove BG, and the only engine used is the CPU "rules" interpreter.

type Box = { x: number; y: number; width: number; height: number };

function overlaps(a: Box, b: Box): boolean {
  return !(
    a.x + a.width <= b.x ||
    b.x + b.width <= a.x ||
    a.y + a.height <= b.y ||
    b.y + b.height <= a.y
  );
}

function inside(inner: Box, outer: Box, slack = 1): boolean {
  return (
    inner.x >= outer.x - slack &&
    inner.y >= outer.y - slack &&
    inner.x + inner.width <= outer.x + outer.width + slack &&
    inner.y + inner.height <= outer.y + outer.height + slack
  );
}

async function openMenuItem(page: Page, menu: string, label: string, key?: string) {
  await page.locator(`.menu-item[data-menu="${menu}"]`).click();
  const item = key
    ? page.locator(`#menu-dropdown .dd-item[data-i18n-key="${key}"]`)
    : page.locator('#menu-dropdown .dd-item', { hasText: label });
  await expect(item).toBeVisible();
  await item.click();
}

test.describe('UX audit fixes', () => {
  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    await resetProject(page);
  });

  // Leave the right panel on Layers: later spec files click the layer buttons.
  test.afterEach(async ({ tauriPage: page }) => {
    await resetProject(page);
    await page.locator('.panel-tab[data-tab="layers"]').click();
  });

  // ── Fix 1 — Model Manager: one id per tab, Models/Discover switch ──────
  test('the Model Manager tabs have unique ids and switch without an error', async ({
    tauriPage: page,
  }) => {
    const errors: string[] = [];
    page.on('pageerror', (e) => errors.push(String(e)));

    const duplicated = await page.evaluate(() => {
      const counts: Record<string, number> = {};
      document.querySelectorAll('[id]').forEach((el) => {
        counts[el.id] = (counts[el.id] || 0) + 1;
      });
      return Object.entries(counts)
        .filter(([, n]) => n > 1)
        .map(([id]) => id);
    });
    expect(duplicated).toEqual([]);

    // the model manager belongs to the legacy (torch) tools: off by default, so turn them on for this test
    await page.evaluate(() => { localStorage.setItem('pixeliate.legacyTools', '1'); document.dispatchEvent(new Event('pixeliate:legacy')); });
    await page.evaluate(() => { const b = document.getElementById('btn-model-manager'); if (b) b.style.display = ''; });
    await page.locator('#btn-model-manager').click();
    await expect(page.locator('#model-manager')).toBeVisible();

    // "Models" shows the installed models.
    await page.locator('.modal-tabs .tab-btn[data-tab="models"]').click();
    await expect(page.locator('#tab-models')).toBeVisible();
    await expect(page.locator('#model-list')).toBeVisible();
    await expect(page.locator('#tab-discover')).toBeHidden();

    // "Discover" shows the search form.
    await page.locator('.modal-tabs .tab-btn[data-tab="discover"]').click();
    await expect(page.locator('#tab-discover')).toBeVisible();
    await expect(page.locator('#discover-search')).toBeVisible();
    await expect(page.locator('#tab-models')).toBeHidden();

    expect(errors).toEqual([]);

    await page.locator('#modal-close').click();
    await expect(page.locator('#model-manager')).toBeHidden();
    await page.evaluate(() => { localStorage.removeItem('pixeliate.legacyTools'); const b = document.getElementById('btn-model-manager'); if (b) b.style.display = 'none'; });
  });

  // ── Fix 2 — Edit ▸ Clear Layer empties the cel, one undo step ─────────
  test('Clear Layer empties the active cel and undo restores it', async ({
    tauriPage: page,
  }) => {
    await drawPixel(page, 5, 5, '#ff0000');
    expect((await getPixel(page, 5, 5)).a).toBe(255);

    await openMenuItem(page, 'edit', 'Clear Layer');

    const cleared = await getPixel(page, 5, 5);
    expect(cleared.a).toBe(0);

    await clickUndo(page);

    const restored = await getPixel(page, 5, 5);
    expect(restored.r).toBe(255);
    expect(restored.a).toBe(255);
  });

  // ── Fix 3 — Import dialog: layout, preselection, disabled button ──────
  test('the import dialog does not overlap its fields and greys out Importer', async ({
    tauriPage: page,
  }) => {
    await openMenuItem(page, 'file', '', 'menu.file.import_sequence');
    await expect(page.locator('#import-seq-dialog')).toBeVisible();

    // The outputs list is loaded by a CPU job: wait for it.
    await expect(page.locator('#import-seq-status')).not.toHaveText('Loading the outputs...', {
      timeout: 120_000,
    });

    // The first available output is preselected, not "— none —".
    const options = await page.locator('#import-seq-output option').allTextContents();
    expect(options.length).toBeGreaterThan(1);
    const selected = await page.evaluate(() => {
      const sel = document.getElementById('import-seq-output') as HTMLSelectElement;
      return {
        value: sel.value,
        text: (sel.selectedOptions[0]?.textContent || '').trim(),
      };
    });
    expect(selected.value).not.toBe('');
    expect(selected.text).not.toBe('— none —');
    expect(selected.text).not.toBe('');

    // The preselected output also fills its folder, so "Import" is ready at once.
    await expect(page.locator('#import-seq-path')).not.toHaveValue('');
    await expect(page.locator('#import-seq-load')).toBeEnabled();

    // "Import" is greyed out while the folder is empty.
    await page.fill('#import-seq-path', '');
    await expect(page.locator('#import-seq-load')).toBeDisabled();

    // The "Clip" select does not cover the "Folder path" field.
    const pathBox = (await page.locator('#import-seq-path').boundingBox()) as Box;
    const clipBox = (await page.locator('#import-seq-clip').boundingBox()) as Box;
    const labelBox = (await page
      .locator('label[for="import-seq-path"]')
      .boundingBox()) as Box;
    expect(overlaps(pathBox, clipBox)).toBe(false);
    expect(overlaps(labelBox, clipBox)).toBe(false);

    // The dialog says the import replaces the project and clears the history.
    const warning = page.locator('.import-seq-warning');
    await expect(warning).toBeVisible();
    await expect(warning).toContainText('replaces the current project');
    await expect(warning).toContainText('history');

    // A folder enables the button.
    await page.fill('#import-seq-path', 'C:\\tmp\\sprites');
    await expect(page.locator('#import-seq-load')).toBeEnabled();

    // Leave the field as it was found.
    await page.fill('#import-seq-path', '');
    await page.locator('#import-seq-cancel').click();
    await expect(page.locator('#import-seq-dialog')).toBeHidden();
  });

  // ── Fix 4 — the right-panel tabs and the Créer controls fit inside the panel ──
  // (the old seven AI sub-tabs are gone: the chat-first "Créer" tab replaced them)
  test('the four panel tabs and the Créer controls stay inside the right panel', async ({ tauriPage: page }) => {
    const panelBox = (await page.locator('#right-panel').boundingBox()) as Box;
    const tabs = page.locator('.panel-tab:visible');   // the 5th tab (legacy AI panel) is hidden by default
    await expect(tabs).toHaveCount(4);
    for (let i = 0; i < 4; i++) {
      const box = (await tabs.nth(i).boundingBox()) as Box;
      expect(inside(box, panelBox), `panel tab ${i} is outside the panel`).toBe(true);
    }

    await page.locator('.panel-tab[data-tab="creer"]').click();
    for (const mode of ['simple', 'advanced']) {
      await page.evaluate((m) => (window as any).__CREER__.setMode(m), mode);
      for (const id of ['#creer-flow', '#creer-mode', '#creer-input', '#creer-send']) {
        const box = (await page.locator(id).boundingBox()) as Box;
        expect(inside(box, panelBox), `${id} is outside the panel (${mode})`).toBe(true);
      }
    }
    await page.evaluate(() => (window as any).__CREER__.setMode('simple'));
    const clipped = await page.evaluate(() => {
      const el = document.getElementById('tab-creer');
      return el ? el.scrollWidth - el.clientWidth : 0;
    });
    expect(clipped).toBeLessThanOrEqual(1);
  });

  // ── Fix 5 — the canvas fits and the zoom bar stays visible ───────────
  test('the canvas starts fitted and the zoom bar is on screen', async ({
    tauriPage: page,
  }) => {
    const fit = await page.evaluate(() => {
      const scroll = document.getElementById('canvas-scroll') as HTMLElement;
      const canvas = document.getElementById('pixel-canvas') as HTMLElement;
      return {
        visibleW: scroll.clientWidth - 80,
        visibleH: scroll.clientHeight - 80,
        canvasW: canvas.getBoundingClientRect().width,
        canvasH: canvas.getBoundingClientRect().height,
        innerH: window.innerHeight,
        innerW: window.innerWidth,
      };
    });
    expect(fit.canvasW).toBeLessThanOrEqual(fit.visibleW);
    expect(fit.canvasH).toBeLessThanOrEqual(fit.visibleH);

    // The zoom / export-scale bar is inside the window, not scrolled away.
    for (const id of ['#btn-zoom-fit', '#export-scale-select', '#canvas-info']) {
      const box = (await page.locator(id).boundingBox()) as Box;
      expect(box.y + box.height).toBeLessThanOrEqual(fit.innerH);
      expect(box.y).toBeGreaterThanOrEqual(0);
    }
  });

  // ── Fix 6 — the export preview follows the checked layout ─────────────
  test('the spritesheet preview label follows the checked radio', async ({
    tauriPage: page,
  }) => {
    await openMenuItem(page, 'file', 'Export Spritesheet', 'menu.file.export_spritesheet');
    await expect(page.locator('#sheet-dialog')).toBeVisible();

    const cases: [string, string][] = [
      ['horizontal', 'Horizontal strip'],
      ['per-tag', 'Per-tag rows'],
      ['grid', 'Grid'],
    ];
    for (const [value, label] of cases) {
      await page.locator(`input[name="sheet-layout"][value="${value}"]`).check();
      await expect(page.locator('#sheet-preview')).toContainText(label);
    }

    // The radio is global state: leave it as it was found.
    await page.locator('input[name="sheet-layout"][value="per-tag"]').check();

    await page.locator('#sheet-cancel').click();
    await expect(page.locator('#sheet-dialog')).toBeHidden();
  });

  // ── Fix 7 — a species without an animated chain is told so, and gets a still image ──
  test('a rat has no animated chain: the Créer tab says so and switches to a still image', async ({
    tauriPage: page,
  }) => {
    test.setTimeout(120_000);
    await page.locator('.panel-tab[data-tab="creer"]').click();
    await page.fill('#creer-input', 'un rat de feu');
    await page.locator('#creer-send').click();

    // the interpretation (rules engine, CPU) and the chain lookup (CPU job reading a PNG) take a few seconds
    await expect(page.locator('#creer-log')).toContainText('no animated chain', { timeout: 60_000 });
    await expect(page.locator('#creer-log')).toContainText('rat');
    await expect(page.locator('#creer-flow')).toHaveValue('image');
    await expect(page.locator('#creer-log .plan-card').last()).toBeVisible();
  });

  // ── Fix 8 — every icon-only button names itself ───────────────────────
  test('every icon button carries a non-empty title', async ({ tauriPage: page }) => {
    const missing = await page.evaluate(() => {
      const sel = '.mb-btn, .layer-btn, .frame-btn, .dock-btn';
      const out: string[] = [];
      document.querySelectorAll(sel).forEach((el) => {
        const title = (el.getAttribute('title') || '').trim();
        if (!title) out.push(el.id || el.className);
      });
      return out;
    });
    expect(missing).toEqual([]);
  });

  // ── Fix 9 — the Créer chat input and Send button stay on screen, even in Avancé ──
  test('the Créer input and the Send button stay on screen in Avancé', async ({
    tauriPage: page,
  }) => {
    await page.locator('.panel-tab[data-tab="creer"]').click();
    await page.evaluate(() => (window as any).__CREER__.setMode('advanced'));
    const innerH = await page.evaluate(() => window.innerHeight);
    const panelBox = (await page.locator('#right-panel').boundingBox()) as Box;
    for (const id of ['#creer-input', '#creer-send']) {
      const box = (await page.locator(id).boundingBox()) as Box;
      expect(box.y + box.height, `${id} is under the fold`).toBeLessThanOrEqual(innerH);
      expect(inside(box, panelBox), `${id} is outside the right panel`).toBe(true);
    }
    await page.evaluate(() => (window as any).__CREER__.setMode('simple'));
  });
});

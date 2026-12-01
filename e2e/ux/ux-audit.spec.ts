import { test } from '../fixtures';
import { expect } from '@playwright/test';
import { waitForAppReady, resetProject } from '../helpers';
import type { Page } from '@playwright/test';
import path from 'path';
import fs from 'fs';
import { fileURLToPath } from 'url';

// UX audit of the real Pixeliate app (Tauri v2 + vanilla JS).
//
// Rules for this walkthrough:
//   * NO GPU. Nothing here may trigger a diffusion model. The Creature step
//     uses the "rules" interpreter only (CPU), and we never click "Valider".
//   * No native file dialog is opened (Export PNG / GIF would block on the
//     OS save dialog). The in-app export options (spritesheet dialog) are
//     used instead.
//   * Every screenshot is a full-window capture of the real app, and every
//     visible button/label/heading is recorded next to it in screens.json.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(__dirname, '../../..'); // pixeliate/e2e/ux -> repo root
// UX_OUT lets a re-run write its screenshots somewhere else (before/after
// folders). Default: the folder of the first audit.
const OUT_DIR = process.env.UX_OUT
  ? path.resolve(REPO, process.env.UX_OUT)
  : path.join(REPO, 'docs', 'ux-audit-2026-11-26');
// UX_LANG picks the language of the walkthrough (en / fr / es).
const UX_LANG = (process.env.UX_LANG || 'en').toLowerCase();
const BLOB_IDLE_SPRITES = path.join(
  REPO,
  'experiments/pixel_readability/out/idol_probe/blob_acid/final_v2/idle/sprites',
);

/** Switch the running app to the wanted language and reload it once, so the
 *  whole app — including the startup log lines — speaks that language. */
async function setLanguage(page: Page, lang: string) {
  await page.evaluate((code: string) => {
    try {
      localStorage.setItem('pixeliate.lang', code);
    } catch {
      /* ignore */
    }
    const i18n = (window as any).__I18N__;
    if (i18n && typeof i18n.setLang === 'function') i18n.setLang(code);
  }, lang);
  await page.reload();
  await page.waitForSelector('#pixel-canvas', { state: 'visible', timeout: 30_000 });
  await page.waitForTimeout(700);
}

fs.mkdirSync(OUT_DIR, { recursive: true });

// ─────────────────────────────────────────────────────────────
// Language guesser (FR / EN / mixed / shared)
// ─────────────────────────────────────────────────────────────

const FR_WORDS = new Set([
  'de', 'du', 'des', 'la', 'le', 'les', 'un', 'une', 'et', 'ou', 'pour', 'avec',
  'sans', 'vers', 'dans', 'sur', 'par', 'plus', 'moins', 'tout', 'tous', 'toute',
  'importer', 'exporter', 'annuler', 'valider', 'interpreter', 'interprete',
  'interpretation', 'regles', 'sequence', 'calque', 'calques', 'couche', 'couches',
  'couleur', 'couleurs', 'taille', 'largeur', 'hauteur', 'demande', 'corps',
  'element', 'sortie', 'sorties', 'dossier', 'chemin', 'modele', 'modeles',
  'telecharger', 'rechercher', 'decouvrir', 'qualite', 'etape', 'etapes',
  'graine', 'amplitude', 'cadre', 'trame', 'grille', 'lecture',
  'selectionner', 'deselectionner', 'effacer', 'annulation', 'erreur', 'succes',
  'progression', 'preparation', 'termine', 'pret', 'retour', 'suivant',
  'precedent', 'fermer', 'ouvrir', 'nouveau', 'projet', 'outil', 'outils', 'nom',
  'debut', 'fin', 'copier', 'coller', 'couper', 'avertissement', 'chargement',
  'voulez', 'continuer', 'arreter', 'envoyer', 'reponse', 'message', 'zone',
  'entier', 'entiere', 'indisponible', 'personnalise', 'parcourt', 'autorise',
  'premiere', 'derniere', 'gauche', 'droite', 'haut', 'bas', 'milieu',
  'modifiable', 'manquant', 'requis', 'facultatif', 'seulement', 'aussi', 'bien',
  'peut', 'faut', 'doit', 'etre', 'avoir', 'fait', 'faites', 'merci',
  'historique', 'efface', 'classe', 'archetype', 'reference', 'animable',
  'bouboule', 'generation', 'generer', 'entree', 'biped', 'precise', 'charge',
  'lancer', 'chaine', 'reparer', 'verrouiller', 'peau', 'oignon',
]);

const EN_WORDS = new Set([
  'the', 'and', 'or', 'for', 'with', 'without', 'to', 'of', 'all', 'select',
  'selected', 'deselect', 'import', 'export', 'cancel', 'apply', 'generate',
  'inpaint', 'tile', 'tiles', 'character', 'creature', 'scene', 'template',
  'prompt', 'negative', 'quality', 'seed', 'batch', 'steps', 'guidance',
  'colors', 'color', 'scale', 'width', 'height', 'layer', 'layers', 'frame',
  'frames', 'tag', 'tags', 'onion', 'play', 'pause', 'undo', 'redo', 'grid',
  'zoom', 'fit', 'save', 'open', 'new', 'close', 'copy', 'log', 'status',
  'idle', 'tools', 'model', 'models', 'lora', 'loras', 'discover', 'download',
  'search', 'refresh', 'settings', 'advanced', 'engine', 'recipe', 'master',
  'interface', 'walk', 'attack', 'jump', 'breathing', 'cycle', 'swing',
  'animation', 'studio', 'workshop', 'background', 'upscale', 'remove', 'scope',
  'active', 'visible', 'composite', 'ready', 'configure', 'provider',
  'connection', 'endpoint', 'api', 'key', 'custom', 'local', 'auto', 'detect',
  'test', 'assistant', 'anything', 'ask', 'draw', 'edit', 'art', 'pixel',
  'trigger', 'dedicated', 'inpainting', 'circular', 'padding', 'seamless',
  'post', 'processing', 'perfectly', 'runs', 'locally', 'free', 'uses',
  'chosen', 'above', 'dragging', 'mask', 'shape', 'size', 'before', 'can', 'be',
  'used', 'as', 'no', 'loaded', 'per', 'row', 'strip', 'horizontal', 'grid',
  'metadata', 'json', 'storage', 'paths', 'repo', 'hf', 'direct', 'url',
  'from', 'list', 'find', 'place', 'pixels', 'spritesheet', 'gif', 'about',
  'keyboard', 'shortcuts', 'help', 'version', 'built', 'with', 'professional',
  'editor', 'generation', 'generates', 'curates', 'best', 'checks', 'loop',
  'then', 'loads', 'into', 'timeline', 'your', 'palette', 'locked', 'based',
  'current', 'canvas', 'cuts', 'wide', 'tight', 'leg', 'rhythm',
  'straight', 'steps', 'prompt', 'packed', 'png', 'frames',
  'metadata', 'drops', 'straight', 'unity', 'godot', 'gamemaker',
]);

const NEUTRAL_WORDS = new Set([
  'image', 'palette', 'type', 'guide', 'name', 'view', 'about', 'start', 'end',
  'fps', 'ms', 'layer', 'frame', 'tag', 'model', 'color', 'icon', 'blank',
  'none', 'auto', 'all', 'full', 'simple', 'basic', 'advanced',
  'sprite', 'sprites', 'walk', 'cycle',
]);

function stripAccents(s: string): string {
  return s.normalize('NFD').replace(/[̀-ͯ]/g, '');
}

type Lang = 'fr' | 'en' | 'mixed' | 'shared' | 'neutral';

function classify(text: string): Lang {
  const raw = text.toLowerCase();
  const accented = /[éèêëàâäçùûüîïôöœæ]/.test(raw);
  // Tokens keep their accents: an accented token is French, never English
  // ("créature" is French even though "creature" is the English sub-tab).
  const tokens = raw.split(/[^a-z0-9àâäçéèêëîïôöùûüœæ]+/).filter((w) => w.length > 1);
  let fr = 0;
  let en = 0;
  for (const t of tokens) {
    if (/[àâäçéèêëîïôöùûüœæ]/.test(t)) { fr++; continue; }
    const w = stripAccents(t);
    if (FR_WORDS.has(w)) fr++;
    else if (EN_WORDS.has(w)) en++;
  }
  if (accented) fr++;
  if (fr > 0 && en > 0) return 'mixed';
  if (fr > 0) return 'fr';
  if (en > 0) return 'en';
  if (tokens.length === 0) return 'neutral';
  if (tokens.every((w) => NEUTRAL_WORDS.has(stripAccents(w)))) return 'shared';
  return 'shared';
}

// ─────────────────────────────────────────────────────────────
// Screen recorder
// ─────────────────────────────────────────────────────────────

type Item = { text: string; tag: string; onScreen: boolean; lang: Lang };
type SelectInfo = { label: string; value: string; options: string[] };
type Screen = {
  n: number;
  name: string;
  file: string;
  action: string;
  items: Item[];
  fr: string[];
  en: string[];
  mixed: string[];
  shared: string[];
  selects: SelectInfo[];
};

const screens: Screen[] = [];

async function collect(page: Page) {
  return page.evaluate(() => {
    const SEL = [
      'button', 'label', 'h1', 'h2', 'h3', 'h4', 'summary',
      '.dd-item', '.layer-item', '.panel-tab', '.ai-subtab', '.menu-item',
      '.provider-card', '.tag-list-inline > *', '.timeline-tags > *', '.tab-btn',
      '.log-entry', '.hint', '.status-text', '.creature-species-status',
      '.creature-guide-status', '.discover-info', '.tab-info', '.model-empty',
      '.canvas-info', '.preview-label', '.status-bar > span', '.dd-shortcut',
      '.chat-entry', '.field-label',
    ].join(', ');
    const out: { text: string; tag: string; onScreen: boolean }[] = [];
    const seen = new Set<string>();
    document.querySelectorAll(SEL).forEach((el) => {
      const node = el as HTMLElement;
      const st = window.getComputedStyle(node);
      if (st.display === 'none' || st.visibility === 'hidden') return;
      const r = node.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) return;
      let text = (node.innerText || '').replace(/\s+/g, ' ').trim();
      if (!text) {
        // Icon-only buttons carry their label in the title attribute.
        text = (node.getAttribute('title') || node.getAttribute('aria-label') || '').trim();
      }
      if (!text) return;
      const key = `${node.tagName}|${text}`;
      if (seen.has(key)) return;
      seen.add(key);
      const onScreen = r.bottom > 0 && r.top < window.innerHeight
                    && r.right > 0 && r.left < window.innerWidth;
      out.push({ text, tag: node.tagName.toLowerCase(), onScreen });
    });

    const selects: { label: string; value: string; options: string[] }[] = [];
    document.querySelectorAll('select').forEach((sel) => {
      const st = window.getComputedStyle(sel);
      if (st.display === 'none' || st.visibility === 'hidden') return;
      const r = sel.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) return;
      const id = sel.id;
      const lab = id ? document.querySelector(`label[for="${id}"]`) : null;
      const near = lab?.innerText?.trim()
        || sel.closest('.field')?.querySelector('.field-label')?.innerText?.trim()
        || sel.id;
      const opts = Array.from(sel.options).map((o) => o.textContent?.trim() || '');
      selects.push({
        label: (near || '').replace(/\s+/g, ' ').trim(),
        value: sel.selectedOptions[0]?.textContent?.trim() || '',
        options: opts,
      });
    });
    return { items: out, selects };
  });
}

async function shot(page: Page, n: number, name: string, action: string) {
  await page.waitForTimeout(280);
  const file = `${String(n).padStart(2, '0')}_${name}.png`;
  await page.screenshot({ path: path.join(OUT_DIR, file) });

  const { items: raw, selects } = await collect(page);
  const items: Item[] = raw.map((i) => ({ ...i, lang: classify(i.text) }));
  const screen: Screen = {
    n,
    name,
    file,
    action,
    items,
    fr: items.filter((i) => i.lang === 'fr').map((i) => i.text),
    en: items.filter((i) => i.lang === 'en').map((i) => i.text),
    mixed: items.filter((i) => i.lang === 'mixed').map((i) => i.text),
    shared: items.filter((i) => i.lang === 'shared').map((i) => i.text),
    selects,
  };
  // A re-run of one step replaces its own entry instead of duplicating it.
  const at = screens.findIndex((s) => s.n === n);
  if (at >= 0) screens[at] = screen;
  else screens.push(screen);
  screens.sort((a, b) => a.n - b.n);
  fs.writeFileSync(
    path.join(OUT_DIR, 'screens.json'),
    JSON.stringify(screens, null, 2),
    'utf8',
  );
}

async function openMenu(page: Page, key: string) {
  await page.locator(`.menu-item[data-menu="${key}"]`).click();
  await expect(page.locator('#menu-dropdown')).toBeVisible();
  await page.waitForTimeout(120);
}

async function closeMenu(page: Page, key: string) {
  await page.locator(`.menu-item[data-menu="${key}"]`).click();
  await expect(page.locator('#menu-dropdown')).toBeHidden();
}

// ─────────────────────────────────────────────────────────────

test.describe.serial('UX audit walkthrough', () => {
  test.beforeAll(() => {
    // Keep the screens captured by a previous step: a re-run of a single
    // step refreshes only its own entries.
    screens.length = 0;
    const file = path.join(OUT_DIR, 'screens.json');
    if (fs.existsSync(file)) {
      try {
        const prev = JSON.parse(fs.readFileSync(file, 'utf8'));
        if (Array.isArray(prev)) screens.push(...prev);
      } catch { /* start from an empty list */ }
    }
    if (screens.length === 0) fs.writeFileSync(file, '[]', 'utf8');
  });

  test.beforeEach(async ({ tauriPage: page }) => {
    await waitForAppReady(page);
    // The e2e fixture pins English; the walkthrough uses UX_LANG.
    await setLanguage(page, UX_LANG);
  });

  test('1 — start screen and every top menu', async ({ tauriPage: page }) => {
    await page.waitForTimeout(1200); // icons, log line, first render

    await shot(page, 1, 'start_screen', 'App launched, nothing clicked');

    const menus: [string, string][] = [
      ['file', 'menu_file'],
      ['edit', 'menu_edit'],
      ['view', 'menu_view'],
      ['image', 'menu_image'],
      ['layer', 'menu_layer'],
      ['anim', 'menu_animation'],
      ['ai', 'menu_ai'],
      ['help', 'menu_help'],
    ];
    for (const [key, name] of menus) {
      await openMenu(page, key);
      await shot(page, menus.findIndex((m) => m[0] === key) + 2, name,
        `Top menu "${key}" opened`);
      await closeMenu(page, key);
    }
  });

  test('2 — right panel tabs, AI sub-tabs, chat, model manager, export, import dialog', async ({
    tauriPage: page,
  }) => {
    // ── Right panel tabs ────────────────────────────────────
    await page.locator('.panel-tab[data-tab="layers"]').click();
    await shot(page, 10, 'tab_layers', 'Right panel → Layers tab');

    await page.locator('.panel-tab[data-tab="select"]').click();
    await shot(page, 11, 'tab_select', 'Right panel → Select tab');

    await page.locator('.panel-tab[data-tab="ai"]').click();
    await shot(page, 12, 'ai_character', 'Right panel → AI tab (default sub-tab Character)');

    const subtabs: [string, string, number][] = [
      ['creature', 'ai_creature', 13],
      ['scene', 'ai_scene', 14],
      ['inpaint', 'ai_inpaint', 15],
      ['tile', 'ai_tile', 16],
      ['animation', 'ai_animation', 17],
      ['tools', 'ai_tools', 18],
    ];
    for (const [key, name, n] of subtabs) {
      await page.locator(`.ai-subtab[data-aisubtab="${key}"]`).click();
      await shot(page, n, name, `AI panel → sub-tab "${key}"`);
    }

    // ── Chat ────────────────────────────────────────────────
    await page.locator('.panel-tab[data-tab="chat"]').click();
    await page.waitForTimeout(900);
    await shot(page, 19, 'tab_chat', 'Right panel → Chat tab (AI Assistant, no LLM loaded)');

    // ── Model Manager ───────────────────────────────────────
    await page.locator('#btn-model-manager').click();
    await expect(page.locator('#model-manager')).toBeVisible();
    await page.waitForTimeout(900);
    await shot(page, 20, 'model_manager', 'Menubar → Model Manager (Models tab)');

    await page.locator('.modal-tabs .tab-btn[data-tab="add"]').click();
    await page.waitForTimeout(400);
    await shot(page, 21, 'model_manager_download', 'Model Manager → Download tab');
    await page.locator('#modal-close').click();
    await expect(page.locator('#model-manager')).toBeHidden();

    // ── Export options (in-app spritesheet dialog, no OS dialog) ──
    await openMenu(page, 'file');
    await page.locator('#menu-dropdown .dd-item[data-i18n-key="menu.file.export_spritesheet"]').click();
    await expect(page.locator('#sheet-dialog')).toBeVisible();
    await shot(page, 22, 'export_options', 'File menu → Export Spritesheet… (export options)');
    await page.locator('#sheet-cancel').click();
    await expect(page.locator('#sheet-dialog')).toBeHidden();

    // ── Import sequence dialog, list loaded ──────────────────
    await openMenu(page, 'file');
    await page.locator('#menu-dropdown .dd-item[data-i18n-key="menu.file.import_sequence"]').click();
    await expect(page.locator('#import-seq-dialog')).toBeVisible();
    const loadingText = await page.evaluate(() => (window as any).__I18N__.t('dialog.import.loading'));
    await expect(page.locator('#import-seq-status')).not.toHaveText(loadingText, {
      timeout: 120_000,
    });
    await page.waitForTimeout(400);
    await shot(page, 23, 'import_sequence', 'File menu → Import a sprite sequence… (outputs list loaded)');
    await page.locator('#import-seq-cancel').click();
    await expect(page.locator('#import-seq-dialog')).toBeHidden();
  });

  test('3 — Creature interpretation (rules engine) and the editor after an import', async ({
    tauriPage: page,
  }) => {
    // ── Creature tab: type a request, interpret with the rules engine ──
    await page.locator('.panel-tab[data-tab="ai"]').click();
    await page.locator('.ai-subtab[data-aisubtab="creature"]').click();
    await page.fill('#creature-request-input', 'un blob de feu');

    // "rules" engine: pure CPU, no llama-server, no diffusion model.
    const res = await page.evaluate(() =>
      (window as any).__CREATURE__.ui.interpret('rules'),
    );
    expect(res).not.toBeNull();
    expect(res.kind).toBe('monstre');
    expect(String(res.element)).toBeTruthy();

    await expect(page.locator('#creature-guide-box')).toBeVisible();
    await expect(page.locator('#creature-guide-img')).toHaveAttribute(
      'src', /^data:image\/png;base64,/,
    );

    // The guide and the "Valider" button live under the fold of the AI
    // panel: scroll them into view so the screenshot shows what the user
    // has to find.
    await page.evaluate(() => {
      const scroller = document.querySelector('.ai-subpanels-scroll');
      if (scroller) scroller.scrollLeft = 0;
      const guide = document.getElementById('creature-guide-box');
      if (guide) guide.scrollIntoView({ block: 'center' });
    });
    await page.waitForTimeout(250);
    await shot(page, 24, 'creature_interpret',
      'AI → Creature: typed "un blob de feu" + interpret("rules") → guide shown (panel scrolled to the guide)');

    // ── Editor after importing an existing sprite sequence ──
    const imported = await page.evaluate(
      (p) => (window as any).executeCommand('import_sprites', { path: p, clip: 'idle' }),
      BLOB_IDLE_SPRITES,
    );
    expect(imported.status).toBe('ok');
    expect(imported.frames).toBe(128);
    await page.locator('.panel-tab[data-tab="layers"]').click();
    await page.waitForTimeout(700);
    await shot(page, 25, 'editor_imported',
      'executeCommand("import_sprites", blob_acid idle) → 128 frames, tags, canvas');

    // ── Reset and go back to Layers ─────────────────────────
    await resetProject(page);
    await page.locator('.panel-tab[data-tab="layers"]').click();
    await page.waitForTimeout(400);
    await shot(page, 26, 'reset_layers', 'resetProject() + Layers tab (final state)');

    // ── The launch step of the Creature chain, which lives under the
    //    fold of the AI panel: "Valider", "Annuler", "Importer…" ──
    await page.locator('.panel-tab[data-tab="ai"]').click();
    await page.locator('.ai-subtab[data-aisubtab="creature"]').click();
    await page.evaluate(() => {
      const scroller = document.querySelector('.ai-subpanels-scroll');
      if (scroller) scroller.scrollTop = scroller.scrollHeight;
    });
    await page.waitForTimeout(300);
    await shot(page, 27, 'creature_valider',
      'AI → Creature: panel scrolled to the bottom → "Validate", "Cancel", "Import a sprite sequence" (the launch step)');

    // Final state: back on Layers.
    await page.locator('.panel-tab[data-tab="layers"]').click();
  });
});

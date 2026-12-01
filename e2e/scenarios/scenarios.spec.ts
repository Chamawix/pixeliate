import { test } from './fixtures';
import { expect } from '@playwright/test';
import { Recorder, writeScenarios } from './recorder';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

// Real usage scenarios for the four profiles of docs/pixeliate-plan-produit.md.
//
// Rules:
//   * every action is a click or a typing on a visible control — the only
//     exception is the native file picker, which the test answers (a hook)
//     because WebView2's own picker cannot be driven;
//   * no GPU: the app runs with PIXELIATE_FAKE_GPU_JOBS=1 (globalSetup), the
//     interpreter is the "rules" engine (CPU);
//   * each step is timed, counted and photographed; the notes say whether a
//     first-time user would know what to do.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(__dirname, '../../..');
const BLOB_IDLE_SPRITES = path.join(
  REPO,
  'experiments/pixel_readability/out/idol_probe/blob_acid/final_v2/idle/sprites',
);
const WORKFLOW_EXAMPLE = path.join(REPO, 'docs/scenarios-2026-11-27/workflow_exemple.json');

// ── small helpers ───────────────────────────────────────────────

async function openMenu(page: any, menu: string) {
  await page.locator(`.menu-item[data-menu="${menu}"]`).click();
  await page.locator('#menu-dropdown').waitFor({ state: 'visible', timeout: 5_000 });
}

async function openMenuItem(page: any, menu: string, key: string) {
  await openMenu(page, menu);
  await page.locator(`#menu-dropdown .dd-item[data-i18n-key="${key}"]`).click();
}

async function hasGeneratedLayer(page: any) {
  return page.evaluate(() =>
    (window as any).project.layers.some((l: any) => String(l.name).includes('✨')),
  );
}

/** The "Pixels isolés" measure of the quality panel (the 2nd metric). */
async function isolatedPixels(page: any) {
  return page.evaluate(() => {
    const vals = Array.from(document.querySelectorAll('#quality-body .qm-value')).map((n: any) =>
      n.textContent.trim(),
    );
    return vals[1] || '';
  });
}

/** One click on a pixel of the canvas (the real mouse event, on the canvas). */
async function clickPixel(page: any, x: number, y: number) {
  await page.evaluate(
    ({ x, y }) => {
      const canvas = document.getElementById('pixel-canvas') as HTMLCanvasElement;
      const size = (window as any).__PIXEL_SIZE__;
      const rect = canvas.getBoundingClientRect();
      const ev = new MouseEvent('mousedown', {
        bubbles: true,
        cancelable: true,
        clientX: rect.left + x * size + size / 2,
        clientY: rect.top + y * size + size / 2,
        button: 0,
        buttons: 1,
      });
      canvas.dispatchEvent(ev);
      canvas.dispatchEvent(
        new MouseEvent('mouseup', {
          bubbles: true,
          cancelable: true,
          clientX: rect.left + x * size + size / 2,
          clientY: rect.top + y * size + size / 2,
          button: 0,
          buttons: 0,
        }),
      );
    },
    { x, y },
  );
}

/** The native save picker cannot be driven: the test answers it and checks
 *  that it was asked for. */
async function hookSavePicker(page: any) {
  await page.evaluate(() => {
    (window as any).__PICKER__ = { called: false, name: '' };
    (window as any).showSaveFilePicker = (opts: any) => {
      (window as any).__PICKER__.called = true;
      (window as any).__PICKER__.name = opts?.suggestedName || '';
      return new Promise(() => {}); // the dialog stays open
    };
  });
}

async function hookOpenPicker(page: any, filePath: string) {
  // The WebView cannot fetch a local file: the text is read here and handed
  // to the page, which then answers the native picker with it.
  const text = fs.readFileSync(filePath, 'utf8');
  await page.evaluate(async (content: string) => {
    (window as any).__OPENER__ = { called: false, text: '' };
    (window as any).showOpenFilePicker = async () => {
      (window as any).__OPENER__.called = true;
      return [
        {
          getFile: async () => ({
            name: 'workflow_exemple.json',
            text: async () => content,
          }),
        },
      ];
    };
  }, text);
}

// ════════════════════════════════════════════════════════════
// Béatrice — pixel artist, no AI culture
// ════════════════════════════════════════════════════════════

const BEATRICE_REQUEST = 'une petite sorcière avec un chapeau violet';

async function beatriceRun(
  page: any,
  rec: Recorder,
  opts: { languageStep: 'en' | 'es' | null },
) {
  // 1 — the app opens on its own with the machine analysis.
  await rec.step(
    "L'application s'ouvre sur « Analyse de ta machine »",
    "L'app ouvre seule la fenêtre d'analyse : premier écran, rien à chercher.",
    'machine_analyse',
    async () => {
      await page.locator('#machine-modal').waitFor({ state: 'visible', timeout: 30_000 });
      await page.waitForTimeout(1_200);
    },
  );

  // 2 — the recommended tier.
  await rec.step(
    'Choisir le palier recommandé',
    'Le palier recommandé porte une pastille « recommandé » : le choix est évident.',
    'palier_recommande',
    async () => {
      await page.locator('#machine-tiers .machine-tier.is-rec').first().click();
    },
    { click: true },
  );

  // 3 — "Installer et commencer".
  await rec.step(
    'Cliquer « Installer et commencer »',
    'Bouton principal en bas de la fenêtre : ça passe.',
    'demarrage',
    async () => {
      await page.locator('#machine-go').click();
      await page.locator('#machine-modal').waitFor({ state: 'hidden', timeout: 10_000 });
    },
    { click: true },
  );

  if (opts.languageStep) {
    // The language is changed the way a user does it: View › Language.
    await rec.step(
      'View › Language : ouvrir le menu des langues',
      'Le sélecteur de langue est dans le menu View : il faut le connaître.',
      'menu_langue',
      async () => {
        await openMenu(page, 'view');
      },
      { click: true },
    );
    await rec.step(
      `View › Language › ${opts.languageStep === 'en' ? 'English' : 'Español'}`,
      'La langue se change en deux clics depuis View.',
      'langue_choisie',
      async () => {
        await page
          .locator(`#menu-dropdown .dd-item[data-i18n-key="menu.view.language.${opts.languageStep}"]`)
          .click();
        await page.waitForTimeout(400);
      },
      { click: true },
    );
  }

  // 4 — the Créer tab.
  await rec.step(
    "Onglet « Créer » du panneau de droite",
    "L'onglet est écrit en toutes lettres : on sait que c'est là.",
    'onglet_creer',
    async () => {
      await page.locator('.panel-tab[data-tab="creer"]').click();
      await page.locator('#creer-input').waitFor({ state: 'visible', timeout: 10_000 });
    },
    { click: true },
  );

  // 5 — the request.
  await rec.step(
    `Écrire « ${BEATRICE_REQUEST} »`,
    'Le champ de saisie est en bas du panneau, juste au-dessus du bouton Envoyer.',
    'demande',
    async () => {
      await page.locator('#creer-input').click();
      await page.locator('#creer-input').pressSequentially(BEATRICE_REQUEST, { delay: 0 });
    },
    { keys: BEATRICE_REQUEST.length },
  );

  // 6 — send.
  await rec.step(
    'Envoyer la demande',
    "Le bouton Envoyer est à droite de la zone de texte.",
    'plan',
    async () => {
      await page.locator('#creer-send').click();
      await page.locator('#plan-card').waitFor({ state: 'visible', timeout: 90_000 });
      await page.waitForTimeout(500);
    },
    { click: true },
  );

  // 7 — the plan says "Personnage 8 directions", ~36 min: she wants a single image.
  await rec.step(
    'Passer en « Image seule » (l\'estimate est de ~36 min)',
    "Le flux choisi tout seul est « Personnage 8 directions » ; le changer demande de remonter dans le panneau.",
    'image_seule',
    async () => {
      await page.locator('#creer-flow').click();
      await page.locator('#creer-flow').selectOption('image');
      await page.waitForTimeout(400);
    },
    { click: true },
  );

  // 8 — launch.
  await rec.step(
    'Lancer',
    'Le bouton Lancer du plan est le seul gros bouton bleu de la zone.',
    'lancer',
    async () => {
      await page.locator('#plan-launch').click();
      await page.waitForTimeout(2_500);
    },
    { click: true },
  );

  // 9 — the result.
  await rec.step(
    'Le résultat arrive dans le sprite',
    "Le calque arrive avec une étiquette ✨ ; mais la vue n'est pas recadrée sur le dessin.",
    'resultat',
    async () => {
      await expect
        .poll(() => hasGeneratedLayer(page), { timeout: 180_000 })
        .toBe(true);
      await page.waitForTimeout(800);
    },
  );

  // 10 — fit the view.
  await rec.step(
    'Recadrer la vue sur le dessin (⊡)',
    'Le bouton ⊡ du bas de la toile : il faut le connaître.',
    'recadrer',
    async () => {
      await page.locator('#btn-zoom-fit').click();
      await page.waitForTimeout(400);
    },
    { click: true },
  );

  // 11 — retouch a few pixels.
  await rec.step(
    'Retoucher quelques pixels au crayon',
    "L'outil crayon est déjà actif ; on dessine directement sur le sprite.",
    'retouche',
    async () => {
      await clickPixel(page, 60, 40);
      await clickPixel(page, 61, 40);
      await clickPixel(page, 62, 40);
      await page.waitForTimeout(300);
    },
    { click: true },
  );

  // 12 — quality on the whole tag.
  await rec.step(
    'Onglet « Qualité »',
    "L'onglet est écrit : on va mesurer.",
    'qualite',
    async () => {
      await page.locator('.panel-tab[data-tab="quality"]').click();
      await page.locator('#quality-body .qm-value').first().waitFor({ state: 'visible', timeout: 15_000 });
    },
    { click: true },
  );

  await rec.step(
    'Mesurer le tag entier',
    'Le menu « Mesurer » propose « Toutes les frames » puis les tags : il faut choisir le tag.',
    'qualite_tag',
    async () => {
      await page.locator('#quality-scope').click();
      const options = await page.locator('#quality-scope option').evaluateAll((o: any[]) =>
        o.map((x) => x.value),
      );
      const tagValue = options.find((v) => v !== 'all');
      if (tagValue) await page.locator('#quality-scope').selectOption(tagValue);
      await page.waitForTimeout(600);
    },
    { click: true },
  );

  // 13 — export the universal sheet.
  await rec.step(
    'File › Exporter une planche',
    'Le menu File contient « Exporter une planche » : c\'est le bon.',
    'export_dialogue',
    async () => {
      await hookSavePicker(page);
      await openMenuItem(page, 'file', 'menu.file.export_spritesheet');
      await page.locator('#sheet-dialog').waitFor({ state: 'visible', timeout: 10_000 });
      await page.waitForTimeout(400);
    },
    { click: true },
  );

  await rec.step(
    'Cliquer « Exporter » (boîte système)',
    "La boîte d'enregistrement du système s'ouvre : c'est le dernier écran.",
    'export_natif',
    async () => {
      await page.locator('#sheet-export').click();
      await expect
        .poll(() => page.evaluate(() => (window as any).__PICKER__?.called === true), { timeout: 20_000 })
        .toBe(true);
      await page.waitForTimeout(600);
    },
    { click: true },
  );
}

// ════════════════════════════════════════════════════════════

test.describe('Profils — parcours réels', () => {
  test.describe.configure({ mode: 'serial' });

  // ── Béatrice — four runs of the same path ──────────────────
  test.describe('Béatrice — français 1280x800', () => {
    test.use({ firstLaunch: true, lang: 'fr', winWidth: 1280, winHeight: 800 });
    test('première utilisation', async ({ tauriPage: page }) => {
      test.setTimeout(300_000);
      const rec = new Recorder(page, 'beatrice', 'fr', '1280x800');
      await beatriceRun(page, rec, { languageStep: null });
      writeScenarios(rec.records, 'beatrice');
    });
  });

  test.describe('Béatrice — fenêtre basse 1280x650', () => {
    test.use({ firstLaunch: true, lang: 'fr', winWidth: 1280, winHeight: 650 });
    test('première utilisation', async ({ tauriPage: page }) => {
      test.setTimeout(300_000);
      const rec = new Recorder(page, 'beatrice_650', 'fr', '1280x650');
      await beatriceRun(page, rec, { languageStep: null });
      writeScenarios(rec.records, 'beatrice_650');
    });
  });

  test.describe('Béatrice — en anglais', () => {
    test.use({ firstLaunch: true, lang: 'en', winWidth: 1280, winHeight: 800 });
    test('première utilisation', async ({ tauriPage: page }) => {
      test.setTimeout(300_000);
      const rec = new Recorder(page, 'beatrice_en', 'en', '1280x800');
      await beatriceRun(page, rec, { languageStep: 'en' });
      writeScenarios(rec.records, 'beatrice_en');
    });
  });

  test.describe('Béatrice — en espagnol', () => {
    test.use({ firstLaunch: true, lang: 'es', winWidth: 1280, winHeight: 800 });
    test('première utilisation', async ({ tauriPage: page }) => {
      test.setTimeout(300_000);
      const rec = new Recorder(page, 'beatrice_es', 'es', '1280x800');
      await beatriceRun(page, rec, { languageStep: 'es' });
      writeScenarios(rec.records, 'beatrice_es');
    });
  });

  // ── Max — solo dev, GTX 1660, chat first ──────────────────
  test('Max — deux sujets dans un seul message, file de nuit, annulation', async ({ tauriPage: page }) => {
    test.setTimeout(300_000);
    const rec = new Recorder(page, 'max', 'fr', '1280x800');
    const request = 'un rat de glace et une épée de feu';

    await rec.step(
      "Onglet « Créer »",
      "L'onglet est écrit : c'est le point d'entrée du chat.",
      'onglet_creer',
      async () => {
        await page.locator('.panel-tab[data-tab="creer"]').click();
        await page.locator('#creer-input').waitFor({ state: 'visible', timeout: 10_000 });
      },
      { click: true },
    );

    await rec.step(
      `Écrire « ${request} »`,
      'Une seule phrase pour deux sujets : la case « envoyoyer » est juste à côté.',
      'demande',
      async () => {
        await page.locator('#creer-input').click();
        await page.locator('#creer-input').pressSequentially(request, { delay: 0 });
      },
      { keys: request.length },
    );

    await rec.step(
      'Envoyer',
      'Un clic sur Envoyer : la réponse est une carte de plan.',
      'plan',
      async () => {
        await page.locator('#creer-send').click();
        await page.locator('#plan-card').waitFor({ state: 'visible', timeout: 90_000 });
        await page.waitForTimeout(500);
      },
      { click: true },
    );

    await rec.step(
      'Cliquer « File de nuit »',
      'Le bouton est à côté de Lancer ; l\'estimate est juste au-dessus.',
      'file_de_nuit',
      async () => {
        await page.locator('#plan-night').click();
        await page.waitForTimeout(1_200);
      },
      { click: true },
    );

    await rec.step(
      'Ouvrir la file dans la barre d\'état',
      'La file est dans la barre du bas, à droite : il faut la trouver.',
      'file_statut',
      async () => {
        await page.locator('#status-jobs').click();
        await page.locator('#jobs-popover').waitFor({ state: 'visible', timeout: 10_000 });
        await page.waitForTimeout(300);
      },
      { click: true },
    );

    await rec.step(
      'Annuler un job de la file',
      'Chaque ligne de la file a un bouton d\'annulation : c\'est fait.',
      'annulation',
      async () => {
        await page.locator('#jobs-list .job-cancel').first().click();
        await page.waitForTimeout(1_200);
      },
      { click: true },
    );

    writeScenarios(rec.records, 'max');
  });

  // ── Jean — expert, wants to configure the engines ──────────
  test('Jean — moteur SD1.5, import d\'un workflow ComfyUI, retrait', async ({ tauriPage: page }) => {
    test.setTimeout(300_000);
    const rec = new Recorder(page, 'jean', 'fr', '1280x800');

    await rec.step(
      'Ouvrir les Préférences (⚙ en haut à droite)',
      "L'icône est sans étiquette : il faut la reconnaître.",
      'preferences',
      async () => {
        await page.locator('#btn-preferences').click();
        await page.locator('#prefs-modal').waitFor({ state: 'visible', timeout: 10_000 });
        await page.waitForTimeout(600);
      },
      { click: true },
    );

    await rec.step(
      'Onglet « Mes créations »',
      "Les onglets des Préférences sont nommés : c'est ici.",
      'prefs_flux',
      async () => {
        await page.locator('.prefs-tab[data-tab="creations"]').click();
        await page.locator('#prefs-engine-list').waitFor({ state: 'visible', timeout: 15_000 });
        await page.waitForTimeout(800);
      },
      { click: true },
    );

    await rec.step(
      'Création « Image seule » → moteur SD1.5 pixel',
      "Chaque création a ses étapes ; seule l'étape qui dessine se change.",
      'moteur_sd15',
      async () => {
        await page
          .locator('.creation-card[data-creation="image"] .flow-engine-select')
          .selectOption('sd15_pixel');
        await page.waitForTimeout(600);
      },
      { click: true },
    );

    await rec.step(
      'Importer un workflow ComfyUI',
      "Le bouton « Ajouter mon workflow ComfyUI… » est en haut de l'onglet.",
      'import_workflow',
      async () => {
        await hookOpenPicker(page, WORKFLOW_EXAMPLE);
        await page.locator('#prefs-import-workflow').click();
        await page.locator('#engine-import-modal').waitFor({ state: 'visible', timeout: 20_000 });
        await page.locator('#engine-import-pick').click();
        await page.locator('#engine-import-next').waitFor({ state: 'visible', timeout: 20_000 });
        await page.waitForTimeout(600);
      },
      { click: true },
    );

    await rec.step(
      'Ajouter ce moteur',
      "Le dialogue dit ce qu'il a trouvé ; un nom et un bouton d'ajout.",
      'import_ajout',
      async () => {
        await page.locator('#engine-import-next').click();
        await page.locator('#engine-import-name').fill('Mon pixel art');
        await page.locator('#engine-import-add').click();
        await page.locator('#engine-import-modal').waitFor({ state: 'hidden', timeout: 20_000 });
        await page.waitForTimeout(800);
      },
      { click: true },
    );

    await rec.step(
      'Mettre le moteur importé sur « Image seule »',
      'Le moteur importé doit être choisi à la main dans la liste de la création.',
      'moteur_importe',
      async () => {
        const select = page.locator('.creation-card[data-creation="image"] .flow-engine-select');
        const value = await select
          .locator('option')
          .evaluateAll((o: any[]) => o.map((x) => x.value).filter((v) => v.startsWith('user_')));
        if (value.length) await select.selectOption(value[0]);
        await page.waitForTimeout(600);
      },
      { click: true },
    );

    await rec.step(
      'Créer › Image seule › lancer une image',
      "Le flux « Image seule » est déjà en tête du panneau Créer.",
      'jean_image',
      async () => {
        await page.locator('#prefs-close').click();
        await page.locator('.panel-tab[data-tab="creer"]').click();
        await page.locator('#creer-flow').selectOption('image');
        await page.locator('#creer-input').click();
        await page.locator('#creer-input').pressSequentially('un rat de glace', { delay: 0 });
        await page.locator('#creer-send').click();
        await page.locator('#plan-card').waitFor({ state: 'visible', timeout: 90_000 });
        await page.locator('#plan-launch').click();
        await expect
          .poll(() => hasGeneratedLayer(page), { timeout: 180_000 })
          .toBe(true);
        await page.waitForTimeout(1_000);
      },
      { click: true, keys: 15 },
    );

    await rec.step(
      'Lire la phrase du chat sur le moteur qui a peint',
      "Le chat doit dire quel moteur a peint.",
      'chat_moteur',
      async () => {
        const log = await page.locator('#creer-log').innerText();
        const line = log.split('\n').filter((l: string) => /peint|painted|pint/i.test(l)).pop() || log.slice(-200);
        (page as any).__LAST_CHAT__ = line;
        await page.waitForTimeout(300);
      },
    );

    await rec.step(
      'Retirer le moteur importé',
      'Le bouton « Retirer » est sur la ligne du moteur ; il demande confirmation.',
      'retrait',
      async () => {
        await page.locator('#btn-preferences').click();
        await page.locator('.prefs-tab[data-tab="creations"]').click();
        await page.waitForTimeout(800);
        const row = page.locator('.prefs-engine-row[data-engine^="user_"]').first();
        await row.locator('[data-remove]').click();
        await page.waitForTimeout(400);
        await row.locator('[data-rm-yes]').click();
        await page.waitForTimeout(1_200);
      },
      { click: true },
    );

    writeScenarios(rec.records, 'jean');
  });

  // ── Jeanne — imports frames made elsewhere, judges quality ─
  test('Jeanne — import d\'une séquence, qualité, nettoyage, annulation, export', async ({ tauriPage: page }) => {
    test.setTimeout(300_000);
    const rec = new Recorder(page, 'jeanne', 'fr', '1280x800');

    await rec.step(
      'File › Importer une séquence de sprites…',
      "L'entrée est dans le menu File ; la fenêtre liste les sorties déjà connues.",
      'import_dialogue',
      async () => {
        await openMenuItem(page, 'file', 'menu.file.import_sequence');
        await page.locator('#import-seq-dialog').waitFor({ state: 'visible', timeout: 15_000 });
        await page.waitForTimeout(1_500);
      },
      { click: true },
    );

    await rec.step(
      'Écrire le chemin du dossier de sprites',
      'Le champ est déjà rempli avec la sortie sélectionnée : il faut le vider avant d\'écrire (Ctrl+A).',
      'import_chemin',
      async () => {
        await page.locator('#import-seq-path').click();
        await page.keyboard.press('Control+a');
        await page.locator('#import-seq-path').pressSequentially(BLOB_IDLE_SPRITES, { delay: 0 });
        await page.waitForTimeout(300);
      },
      { keys: BLOB_IDLE_SPRITES.length },
    );

    await rec.step(
      'Cliquer « Importer »',
      'Le bouton s\'active quand le chemin est là ; l\'import prend une minute.',
      'import_resultat',
      async () => {
        await page.locator('#import-seq-load').click();
        await expect
          .poll(() => page.evaluate(() => (window as any).project.frames.length > 1), { timeout: 120_000 })
          .toBe(true);
        await page.waitForTimeout(800);
      },
      { click: true },
    );

    await rec.step(
      'Onglet « Qualité » → mesurer un tag',
      'Les tags importés sont dans le menu « Mesurer ».',
      'qualite_tag',
      async () => {
        await page.locator('.panel-tab[data-tab="quality"]').click();
        await page.locator('#quality-body .qm-value').first().waitFor({ state: 'visible', timeout: 20_000 });
        const options = await page.locator('#quality-scope option').evaluateAll((o: any[]) =>
          o.map((x) => x.value),
        );
        const tagValue = options.find((v) => v !== 'all');
        if (tagValue) await page.locator('#quality-scope').selectOption(tagValue);
        await page.waitForTimeout(800);
        (page as any).__ISO_BEFORE__ = await isolatedPixels(page);
      },
      { click: true },
    );

    await rec.step(
      'Cliquer « Nettoyer sur toute l\'animation »',
      'Le bouton est en bas des mesures, avec son explication.',
      'nettoyage',
      async () => {
        await page.locator('#quality-clean').click();
        await page.waitForTimeout(1_500);
        const after = await isolatedPixels(page);
        (page as any).__ISO_AFTER__ = after;
        (page as any).__ISO_NOTE__ = `pixels isolés : ${(page as any).__ISO_BEFORE__} -> ${after}`;
      },
      { click: true },
    );

    await rec.step(
      'Ctrl+Z (annuler le nettoyage)',
      'Un seul Ctrl+Z doit tout défaire : c\'est annoncé dans la phrase de confirmation.',
      'annulation',
      async () => {
        // the focus is still on the "Nettoyer" button: Ctrl+Z undoes the clean
        await page.keyboard.press('Control+z');
        await page.waitForTimeout(1_200);
        const back = await isolatedPixels(page);
        (page as any).__ISO_NOTE__ = `${(page as any).__ISO_NOTE__} ; après Ctrl+Z : ${back}`;
      },
    );

    await rec.step(
      'File › Exporter une planche',
      'Même chemin que pour Béatrice.',
      'export_dialogue',
      async () => {
        await hookSavePicker(page);
        await openMenuItem(page, 'file', 'menu.file.export_spritesheet');
        await page.locator('#sheet-dialog').waitFor({ state: 'visible', timeout: 10_000 });
        await page.waitForTimeout(500);
      },
      { click: true },
    );

    await rec.step(
      'Cliquer « Exporter » (boîte système)',
      'La boîte du système s\'ouvre : à l\'utilisateur de choisir le dossier.',
      'export_natif',
      async () => {
        await page.locator('#sheet-export').click();
        await expect
          .poll(() => page.evaluate(() => (window as any).__PICKER__?.called === true), { timeout: 20_000 })
          .toBe(true);
        await page.waitForTimeout(600);
      },
      { click: true },
    );

    const note = (page as any).__ISO_NOTE__ || '';
    if (note) {
      const last = rec.records[rec.records.length - 2];
      last.note = `${last.note} || ${note}`;
    }
    writeScenarios(rec.records, 'jeanne');
  });
});

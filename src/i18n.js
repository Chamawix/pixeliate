/**
 * Pixeliate — i18n (EN / FR / ES).
 *
 * Tiny, dependency-free helper:
 *   - the three catalogues are imported statically so Vite bundles them;
 *   - `t(key, vars)` resolves a flat dotted key, with `{name}` placeholders;
 *     it falls back to English, then to the key itself, and warns once per
 *     missing key;
 *   - `applyI18n(root)` fills every element carrying a `data-i18n*` attribute;
 *   - `setLang(code)` switches language, re-applies the whole document and
 *     fires a `langchange` event so JS-built UI can re-render.
 *
 * The chosen language is stored in localStorage under `pixeliate.lang`.
 * Without a stored value the OS language decides (fr / es prefix, else en).
 */

import en from './locales/en.json';
import fr from './locales/fr.json';
import es from './locales/es.json';

export const CATALOGUES = { en, fr, es };
export const LANGS = ['en', 'fr', 'es'];
export const STORAGE_KEY = 'pixeliate.lang';

let current = 'en';
const warned = new Set();

/** Read the language saved by the user (null when nothing is stored). */
function readStoredLang() {
  try {
    const value = localStorage.getItem(STORAGE_KEY);
    if (value && CATALOGUES[value]) return value;
  } catch (e) {
    // localStorage can be unavailable (private mode, sandboxed iframe).
  }
  return null;
}

/** OS language → app language. */
function detectLang() {
  const stored = readStoredLang();
  if (stored) return stored;
  let nav = '';
  try {
    nav = String(navigator.language || navigator.userLanguage || '').toLowerCase();
  } catch (e) {
    // navigator may be unavailable in some hosts.
  }
  if (nav.startsWith('fr')) return 'fr';
  if (nav.startsWith('es')) return 'es';
  return 'en';
}

/** Current language code. */
export function getLang() {
  return current;
}

/**
 * Translate a key.
 * @param {string} key flat dotted id, e.g. "menu.file.import_sequence"
 * @param {Object} [vars] placeholder values, e.g. { count: 3 }
 */
export function t(key, vars) {
  let value = CATALOGUES[current] ? CATALOGUES[current][key] : undefined;
  if (value === undefined && current !== 'en') {
    value = CATALOGUES.en[key];
  }
  if (value === undefined) {
    if (!warned.has(key)) {
      warned.add(key);
      console.warn(`[i18n] Missing key: ${key}`);
    }
    return key;
  }
  if (vars) {
    for (const [name, replacement] of Object.entries(vars)) {
      value = value.split(`{${name}}`).join(String(replacement));
    }
  }
  return value;
}

/**
 * Fill every translated element inside `root`.
 *   data-i18n            → textContent
 *   data-i18n-title      → title
 *   data-i18n-placeholder→ placeholder
 *   data-i18n-aria       → aria-label
 *   data-i18n-alt        → alt
 *
 * `data-i18n-emoji` keeps a decorative icon in front of the translated text
 * (needed for <option>, where the HTML parser drops nested markup).
 */
export function applyI18n(root = document) {
  if (!root || typeof root.querySelectorAll !== 'function') return;

  root.querySelectorAll('[data-i18n]').forEach((el) => {
    const key = el.getAttribute('data-i18n');
    if (!key) return;
    const emoji = el.getAttribute('data-i18n-emoji');
    el.textContent = emoji ? `${emoji} ${t(key)}` : t(key);
  });
  root.querySelectorAll('[data-i18n-title]').forEach((el) => {
    const key = el.getAttribute('data-i18n-title');
    if (key) el.title = t(key);
  });
  root.querySelectorAll('[data-i18n-placeholder]').forEach((el) => {
    const key = el.getAttribute('data-i18n-placeholder');
    if (key) el.placeholder = t(key);
  });
  root.querySelectorAll('[data-i18n-aria]').forEach((el) => {
    const key = el.getAttribute('data-i18n-aria');
    if (key) el.setAttribute('aria-label', t(key));
  });
  root.querySelectorAll('[data-i18n-alt]').forEach((el) => {
    const key = el.getAttribute('data-i18n-alt');
    if (key) el.alt = t(key);
  });
}

/**
 * Switch language: save it, re-apply the whole document and notify the app.
 * @returns {string} the language actually applied
 */
export function setLang(code, options = {}) {
  const lang = CATALOGUES[code] ? code : 'en';
  current = lang;
  try {
    localStorage.setItem(STORAGE_KEY, lang);
  } catch (e) {
    // Ignore: the choice stays for this session only.
  }
  if (typeof document !== 'undefined') {
    document.documentElement.setAttribute('lang', lang);
    applyI18n(options.root || document);
    document.dispatchEvent(new CustomEvent('langchange', { detail: { lang } }));
  }
  return lang;
}

/**
 * Pick the language (saved value, else the OS one) and apply it.
 * Does NOT save it: the OS language stays in charge until the user chooses.
 */
export function initI18n(root = document) {
  current = detectLang();
  if (typeof document !== 'undefined') {
    document.documentElement.setAttribute('lang', current);
  }
  applyI18n(root);
  return current;
}

// Small hook used by the e2e suite to force a language.
if (typeof window !== 'undefined') {
  window.__I18N__ = { t, setLang, getLang, applyI18n, initI18n };
}

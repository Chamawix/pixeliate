import type { Page } from '@playwright/test';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

// The recorder of a usage scenario: it counts the clicks and the keystrokes,
// times every step, takes a screenshot at each step and writes the
// scenarios.json the report is built from.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(__dirname, '../../..'); // pixeliate/e2e/scenarios -> repo root
export const OUT_DIR = path.join(REPO, 'docs', 'scenarios-2026-11-27');
const JSON_FILE = path.join(OUT_DIR, 'scenarios.json');

export type StepRecord = {
  persona: string;
  step: number;
  action: string;
  clicks_so_far: number;
  ok: boolean;
  note: string;
  screenshot: string;
  ms: number;
  lang: string;
  viewport: string;
};

export type StepOpts = {
  /** The action is a click on a visible control. */
  click?: boolean;
  /** The action types this many characters. */
  keys?: number;
  /** Do not take a screenshot (a step inside another one). */
  noShot?: boolean;
};

function slug(s: string): string {
  return s
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .replace(/[^a-zA-Z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .toLowerCase()
    .slice(0, 48);
}

/** The persona identifies one run: a re-run replaces its own entries. */

export class Recorder {
  clicks = 0;
  keys = 0;
  steps = 0;
  readonly t0 = Date.now();
  readonly records: StepRecord[] = [];

  constructor(
    readonly page: Page,
    readonly persona: string,
    readonly lang: string,
    readonly viewport: string,
  ) {}

  /** One user step: run it, count it, shoot it, remember it. */
  async step(action: string, note: string, shot: string, run: () => Promise<void>, opts: StepOpts = {}) {
    const t = Date.now();
    let ok = true;
    let err = '';
    try {
      await run();
    } catch (e) {
      ok = false;
      err = String((e as Error)?.message || e).split('\n')[0];
    }
    if (opts.click) this.clicks += 1;
    if (opts.keys) this.keys += opts.keys;
    this.steps += 1;
    let file = '';
    if (!opts.noShot) {
      file = `${this.persona}_${String(this.steps).padStart(2, '0')}_${slug(shot)}.png`;
      try {
        await this.page.screenshot({ path: path.join(OUT_DIR, file) });
      } catch {
        file = '';
      }
    }
    const rec: StepRecord = {
      persona: this.persona,
      step: this.steps,
      action,
      clicks_so_far: this.clicks,
      ok,
      note: err ? `${note} || ECHEC: ${err}` : note,
      screenshot: file,
      ms: Date.now() - t,
      lang: this.lang,
      viewport: this.viewport,
    };
    this.records.push(rec);
    return rec;
  }

  get elapsedMs() {
    return Date.now() - this.t0;
  }
}

/** Merge this scenario's records into scenarios.json (one entry per step). */
export function writeScenarios(records: StepRecord[], persona: string) {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  let all: StepRecord[] = [];
  if (fs.existsSync(JSON_FILE)) {
    try {
      const raw = JSON.parse(fs.readFileSync(JSON_FILE, 'utf8'));
      if (Array.isArray(raw)) all = raw;
    } catch {
      /* a broken file is replaced */
    }
  }
  all = all.filter((r) => r.persona !== persona);
  all = all.concat(records);
  all.sort((a, b) => (a.persona === b.persona ? a.step - b.step : a.persona < b.persona ? -1 : 1));
  fs.writeFileSync(JSON_FILE, JSON.stringify(all, null, 2) + '\n', 'utf8');
  return JSON_FILE;
}

/**
 * creer-ui.js — the real "✨ Créer" surface of Pixeliate.
 *
 * Ported from the validated prototype (experiments/pixeliate_proto) and wired
 * to the REAL pipeline jobs (pixeliate/src-tauri/jobs/run_job.py):
 *
 *   • "✨ Créer" — chat first: the request goes through the `interpret` job
 *     (rules engine), then a plan card (steps in plain words, estimated time
 *     on this card, Lancer / File de nuit / Modifier) BEFORE any GPU job.
 *   • The job queue in the status bar: one GPU job at a time (blob_monster,
 *     image_from_text, character_views, propagate_master), CPU jobs in
 *     parallel, night queue at 23:00, cancel through the existing command.
 *   • "Qualité" — real measures computed in JS on the pixels of a whole tag
 *     (colours, isolated pixels, flicker, centre jitter) with one-undo fixes.
 *   • The propagation bar: a real `propagate_master` job for the layers that
 *     came from a job, a plain copy for the others.
 *   • The first-launch "Analyse de ta machine" modal (hardware_probe job) and
 *     the preferences dialog.
 *
 * Nothing here starts a model by itself: every generation goes through a job.
 */

import { t, getLang, setLang } from './i18n.js';
import { Pixeliate } from './main.js';

// ════════════════════════════════════════════════════════════
// Constants
// ════════════════════════════════════════════════════════════

const SPARKLE = '✨';
const NIGHT_HOUR = 23;
const DIRS = ['S', 'SE', 'E', 'NE', 'N', 'NW', 'W', 'SW'];

/** Jobs that own the graphic card: only one of them runs at a time. */
const GPU_JOBS = new Set(['blob_monster', 'run_archetype', 'character_views', 'propagate_master', 'image_from_text', 'animate_layer']);

/** Where the tier choice is remembered between two launches. */
const TIER_KEY = 'pixeliate.tier';
const FIRST_RUN_KEY = 'pixeliate.firstRun.done';

/**
 * « Essayer » (the import wizard, step 4): every imported workflow runs ONCE on
 * this fixed example, seed 1, the default params. The same request for all, so
 * two workflows can be compared by eye.
 */
const TRIAL_DESCRIPTION = 'un chevalier en armure';
const TRIAL_SEED = 1;
const TRIAL_BODY = 'humanoid';
const TRIAL_FRAMES = 16;

/** Engines of the "Avancé" panel, with their state on this machine. */
const ENGINE_STATE = {
  body: 'installed',      // the generic body template (CPU)
  repix: 'installed',     // pixel clean-up (CPU)
  rig: 'installed',       // skeleton (CPU)
  layer: 'installed',     // the sprite itself (CPU)
  pixeliate: 'installed', // the reading of the request (in the app)
  krea2: 'installed',     // Krea2 Q2_K (local)
  sd15: 'missing',
  tripo: 'missing',
  wan5b: 'missing',       // the video models are not installed here
  tripo_web: 'online',
  minimax: 'online',
  own: 'file',
  comfy: 'file',
};

const ENGINES = {
  shape: [
    { id: 'body', labelKey: 'proto.eng.body', time: { v: '~0', unit: 'proto.unit.instant' }, fit: 'ok', lic: 'proto.lic.ours' },
    { id: 'tripo', labelKey: 'proto.eng.tripo', time: { v: '~11', unit: 'proto.unit.min' }, fit: 'ok', lic: 'proto.lic.mit' },
    { id: 'tripo_web', labelKey: 'proto.eng.tripo_web', time: { v: '~4', unit: 'proto.unit.min' }, fit: 'web', lic: 'proto.lic.mit' },
  ],
  anim: [
    { id: 'minimax', labelKey: 'proto.eng.minimax', time: { v: '~4', unit: 'proto.unit.perClip' }, fit: 'web', lic: 'proto.lic.service' },
    { id: 'wan5b', labelKey: 'proto.eng.wan5b', time: { v: '~15', unit: 'proto.unit.perClip' }, fit: 'slow', lic: 'proto.lic.apache' },
    { id: 'rig', labelKey: 'proto.eng.rig', time: { v: '~2', unit: 'proto.unit.min' }, fit: 'ok', lic: 'proto.lic.ours' },
  ],
  pix: [
    { id: 'repix', labelKey: 'proto.eng.repix', time: { v: '~1', unit: 'proto.unit.min' }, fit: 'ok', lic: 'proto.lic.ours' },
  ],
  out: [
    { id: 'pixeliate', labelKey: 'proto.eng.pixeliate', time: { v: '~0', unit: 'proto.unit.instant' }, fit: 'ok', lic: 'proto.lic.ours' },
    { id: 'layer', labelKey: 'proto.eng.layer', time: { v: '~0', unit: 'proto.unit.instant' }, fit: 'ok', lic: 'proto.lic.ours' },
  ],
};

// ════════════════════════════════════════════════════════════
// Archetypes and flows
//
// docs/pixeliate-workflow-standard.md §1: a workflow fills ONE archetype.
// The Créer list is a list of flows, each one filling one archetype:
//   image → Image seule · views → Personnage 8 directions
//   animation → Animer mon calque · creature → Monstre animé
// A flow is a list of steps. One step per flow is the ARCHETYPE step: its
// engine is the workflow chosen for that archetype (a select). Views and
// creature keep the built-in 3D chain (blob_monster / character_views) as
// their default entry: "no ComfyUI workflow chosen" means "built-in".
// ════════════════════════════════════════════════════════════

/** The four archetypes of the standard, in the order they are shown. */
const ARCHETYPES = ['image', 'views', 'animation', 'creature'];

/** The two v1 slots: the archetypes they stand for (a v1 file still says "slot"). */
const SLOT_IMAGE = 'image';
const SLOT_ANIMATION = 'animation';

/** The archetypes that have a built-in 3D chain (the default when no workflow is chosen). */
const BUILTIN_ARCHETYPES = new Set('views creature'.split(' '));

/**
 * The fifth archetype, « retouch » (2026-11-30): it fills the editor's AI buttons, one workflow per tool
 * (inpaint, upscale, remove_background). It is not a Créer flow: its choice is per tool (flows key « retouch »).
 */
const RETOUCH_ARCHETYPE = 'retouch';
const RETOUCH_TOOLS = ['inpaint', 'upscale', 'remove_background'];
/** The default workflow of each tool: the same ids as the backend (engines.DEFAULT_RETOUCH). */
const DEFAULT_RETOUCH_ENGINE = {
  inpaint: 'retouch_inpaint_sd15',
  upscale: 'retouch_upscale_nearest',
  remove_background: 'retouch_remove_bg',
};
/** The label key of each tool, in the interface. */
const RETOUCH_TOOL_KEYS = {
  inpaint: 'proto.retouch.inpaint',
  upscale: 'proto.retouch.upscale',
  remove_background: 'proto.retouch.remove_bg',
};

const FLOWS = {
  monster: {
    labelKey: 'proto.flow.monster',
    hintKey: 'proto.flow.monster.hint',
    minutes: 35,
    fixedMin: 0,          // minutes that are not painting (guide, clean-up…)
    silhouette: true,
    archetype: 'creature',
    builtinJob: 'blob_monster',
    steps: [
      { key: 'interpret', labelKey: 'proto.step.interpret', kind: 'out', engine: 'pixeliate' },
      { key: 'guide', labelKey: 'proto.step.guide', kind: 'shape', engine: 'body' },
      { key: 'paint', labelKey: 'proto.step.paint', kind: 'draw', archetype: 'creature' },
      { key: 'clean', labelKey: 'proto.step.clean', kind: 'pix', engine: 'repix' },
      { key: 'out', labelKey: 'proto.step.out', kind: 'out', engine: 'layer' },
    ],
  },
  character: {
    labelKey: 'proto.flow.character',
    hintKey: 'proto.flow.character.hint',
    minutes: 35,
    fixedMin: 11,         // the clay guide
    silhouette: true,
    archetype: 'views',
    builtinJob: 'character_views',
    steps: [
      { key: 'interpret', labelKey: 'proto.step.interpret', kind: 'out', engine: 'pixeliate' },
      { key: 'guide', labelKey: 'proto.step.guide', kind: 'shape', engine: 'tripo' },
      { key: 'paint', labelKey: 'proto.step.paint', kind: 'draw', archetype: 'views' },
      { key: 'clean', labelKey: 'proto.step.clean', kind: 'pix', engine: 'repix' },
      { key: 'out', labelKey: 'proto.step.out', kind: 'out', engine: 'layer' },
    ],
  },
  image: {
    labelKey: 'proto.flow.image',
    hintKey: 'proto.flow.image.hint',
    minutes: 5,
    fixedMin: 0,
    silhouette: false,
    archetype: 'image',
    steps: [
      { key: 'interpret', labelKey: 'proto.step.interpret', kind: 'out', engine: 'pixeliate' },
      { key: 'paint', labelKey: 'proto.step.draw_image', kind: 'draw', archetype: 'image' },
      { key: 'clean', labelKey: 'proto.step.clean', kind: 'pix', engine: 'repix' },
      { key: 'out', labelKey: 'proto.step.out', kind: 'out', engine: 'layer' },
    ],
  },
  animate: {
    labelKey: 'proto.flow.animate',
    hintKey: 'proto.flow.animate.hint',
    minutes: 15,
    fixedMin: 0,
    silhouette: false,
    archetype: 'animation',
    steps: [
      { key: 'source', labelKey: 'proto.step.source', kind: 'out', engine: 'layer' },
      { key: 'move', labelKey: 'proto.step.move', kind: 'anim', archetype: 'animation' },
      { key: 'clean', labelKey: 'proto.step.clean', kind: 'pix', engine: 'repix' },
      { key: 'out', labelKey: 'proto.step.out', kind: 'out', engine: 'layer' },
    ],
  },
  variant: {
    labelKey: 'proto.flow.variant',
    hintKey: 'proto.flow.variant.hint',
    minutes: 1,
    silhouette: false,
    local: true,
    steps: [
      { key: 'recolor', labelKey: 'proto.step.recolor', kind: 'pix', engine: 'repix' },
      { key: 'out', labelKey: 'proto.step.out', kind: 'out', engine: 'layer' },
    ],
  },
  tileset: {
    labelKey: 'proto.flow.tileset',
    hintKey: 'proto.flow.tileset.hint',
    minutes: 1,
    silhouette: false,
    soon: true,
    steps: [],
  },
};

let currentFlow = 'monster';
let currentMode = 'simple';
let flowTouched = false;

// ════════════════════════════════════════════════════════════
// ENGINE REGISTRY — the real engines
//
// The backend owns the list (job `engines_list`) and the choice per
// archetype (`flows_get` / `flows_save`, key `archetypes`). The UI never
// invents an engine: it shows what the registry knows, with its status,
// its time on this card and its licence. A missing engine stays
// visible (with the reason) but cannot be chosen.
// ════════════════════════════════════════════════════════════

/** The engines used for an image / an animation when the backend has no opinion yet. */
const DEFAULT_IMAGE_ENGINE = 'krea2_q2';
const DEFAULT_ANIMATION_ENGINE = 'wan22_i2v_14b';

/** The per-flow fields the backend keeps next to `archetypes` (image.draw, animate.animate…). */
const FLOW_KEYS = ['image', 'character', 'monster', 'animate'];

const registry = {
  engines: [],
  /** archetype → engine id. null = the built-in chain (views, creature) or none. */
  choice: {},
  /** The per-flow fields, kept in step with `choice` (see flowsPayload). */
  flows: {},
  /** The retouch workflow of each tool (inpaint, upscale, remove_background) — flows key « retouch ». */
  retouch: {},
  templatesPath: '',
  loaded: false,
  loading: null,
  loadingGen: -1,
  generation: 0,
  error: '',
  /** What this install can do (job `capabilities`); null until it answers. */
  caps: null,
  /** The ComfyUI folder typed in Mes créations, and the last error from comfy_set_root. */
  comfyDraft: '',
  comfyError: '',
};

/** A thenable is a promise: `typeof` says "object", not "function". */
function isPromise(v) {
  return !!(v && typeof v.then === 'function');
}

/** Run a pipeline job and return its result (the e2e fakes included). */
async function jobResult(name, params = {}) {
  const r = await creerRunJob(name, params);
  if (r && typeof r === 'object' && isPromise(r.promise)) return r.promise;
  return r;
}

/** The archetype of an engine: its own (standard v2), else the one its v1 slot stands for. */
function archetypeOfEngine(e) {
  const raw = String((e && e.archetype) || '').toLowerCase();
  if (ARCHETYPES.includes(raw) || raw === RETOUCH_ARCHETYPE) return raw;
  const slot = String((e && (e.slot || e.kind)) || '').toLowerCase();
  return slot === 'animation' || slot === 'anim' || slot === 'animate' || slot === 'video' ? 'animation' : 'image';
}

/** The parameters an engine offers (standard v2 §4): only the well-formed ones are kept. */
function normaliseParams(raw) {
  if (!Array.isArray(raw)) return [];
  return raw
    .filter((p) => p && p.id && ['int', 'float', 'choice', 'text', 'bool'].includes(p.type))
    .map((p) => ({
      id: String(p.id),
      label: p.label || {},
      type: p.type,
      min: p.min === undefined || p.min === null ? null : Number(p.min),
      max: p.max === undefined || p.max === null ? null : Number(p.max),
      options: Array.isArray(p.options) ? p.options.map((o) => String(o)) : [],
      default: p.default,
    }));
}

function normaliseEngines(res) {
  const list = res && Array.isArray(res.engines) ? res.engines : (Array.isArray(res) ? res : []);
  return list
    .filter((e) => e && e.id)
    .map((e) => ({
      id: String(e.id),
      archetype: archetypeOfEngine(e),
      tool: RETOUCH_TOOLS.includes(e.tool) ? e.tool : null,
      label: e.label || {},
      source: e.source || 'builtin',
      type: e.type || 'krea',
      status: e.status === 'missing' ? 'missing' : (e.status === 'online' ? 'online' : 'installed'),
      missing: Array.isArray(e.missing) ? e.missing : [],
      models: Array.isArray(e.models) ? e.models : [],
      custom_nodes: Array.isArray(e.custom_nodes) ? e.custom_nodes : [],
      missing_nodes: Array.isArray(e.missing_nodes) ? e.missing_nodes : [],
      cloud: e.cloud || null,
      roles: e.roles || {},
      params: normaliseParams(e.params),
      // Does the workflow pose questions (PxAsk)? Shown only when the backend says so.
      asks: typeof e.asks === 'boolean' ? e.asks : null,
      vram_gb: e.vram_gb,
      minutes: (e.minutes !== undefined && e.minutes !== null) ? e.minutes : e.minutes_per_image,
      licence: e.licence || '',
      notes: e.notes || {},
    }));
}

/** The engine used for an archetype when the backend has no opinion yet (null: built-in, or none). */
function defaultEngineForArchetype(archetype) {
  if (archetype !== 'image' && archetype !== 'animation') return null;
  const list = enginesForArchetype(archetype);
  if (!list.length) return null;
  const pref = archetype === 'image' ? DEFAULT_IMAGE_ENGINE : DEFAULT_ANIMATION_ENGINE;
  const found = list.find((e) => e.id === pref);
  return found ? found.id : list[0].id;
}

/**
 * The choice per archetype, from `flows_get`: the key `archetypes`
 * ({image, views, animation, creature}). A backend without it still gives
 * the image and the animation of the per-flow fields.
 */
function normaliseChoice(flowsRes) {
  const flows = (flowsRes && flowsRes.flows) || {};
  const map = flows.archetypes && typeof flows.archetypes === 'object' ? flows.archetypes : null;
  const legacy = { image: (flows.image || {}).draw, animation: (flows.animate || {}).animate };
  const out = {};
  ARCHETYPES.forEach((a) => {
    const raw = map && Object.prototype.hasOwnProperty.call(map, a) ? map[a] : legacy[a];
    out[a] = raw ? String(raw) : defaultEngineForArchetype(a);
  });
  return out;
}

/** The retouch workflow of each tool, from `flows_get` (key « retouch »); the default when there is none. */
function normaliseRetouch(flowsRes) {
  const raw = ((flowsRes && flowsRes.flows) || {}).retouch || {};
  const out = {};
  RETOUCH_TOOLS.forEach((tool) => {
    out[tool] = raw[tool] ? String(raw[tool]) : DEFAULT_RETOUCH_ENGINE[tool];
  });
  return out;
}

/** The per-flow fields the backend keeps, in step with the choice (sent back by flowsPayload). */
function legacyFlows(flowsRes, choice) {
  const src = (flowsRes && flowsRes.flows) || {};
  const draw = (k) => (src[k] && src[k].draw) || choice.image || '';
  return {
    image: { draw: choice.image || '' },
    monster: { draw: draw('monster') },
    character: { draw: draw('character') },
    animate: { animate: choice.animation || '' },
  };
}

function engineById(id) {
  if (!id) return null;
  return registry.engines.find((e) => e.id === id) || null;
}

/** The engines of one archetype, in the order the registry gave them. */
function enginesForArchetype(archetype) {
  return registry.engines.filter((e) => e.archetype === archetype);
}

/** The engine id chosen for an archetype (null: the built-in chain, or none). */
function engineIdOf(archetype) {
  return (registry.choice && registry.choice[archetype]) || null;
}

/** The archetype a flow of the Créer list fills (null for a flow with none: the variant, the tileset). */
function archetypeOfFlow(flowKey) {
  const flow = FLOWS[flowKey];
  return flow && flow.archetype ? flow.archetype : null;
}

/** The Créer flow that fills an archetype (the inverse of archetypeOfFlow). */
const FLOW_OF_ARCHETYPE = { image: 'image', views: 'character', animation: 'animate', creature: 'monster' };

/** The engine id chosen for the archetype of a flow (null: built-in chain, or none). */
function flowEngineId(flowKey) {
  const archetype = archetypeOfFlow(flowKey);
  return archetype ? engineIdOf(archetype) : null;
}

/** The engine chosen for the archetype of a flow (the object, or null). */
function flowEngine(flowKey) {
  return engineById(flowEngineId(flowKey));
}

/** True when the flow runs the built-in 3D chain: no ComfyUI workflow is chosen for its archetype. */
function usesBuiltin(flowKey) {
  const flow = FLOWS[flowKey];
  return !!(flow && flow.builtinJob) && !flowEngineId(flowKey);
}

// ════════════════════════════════════════════════════════════
// STANDALONE — what this install can do (job `capabilities`, 2026-11-30)
//
// The built-in 3D chains need the research tree (experiments/…). Without it they are
// hidden, and a flow whose archetype has no workflow says so in one line. ComfyUI
// missing = the flows that run a workflow say so instead of failing. Unknown (the job
// has not answered yet, or the e2e suite) = as before: the research tree is assumed.
// ════════════════════════════════════════════════════════════

/** The research tree is here (or not known yet): the built-in chains are offered. */
function researchOn() {
  return !(registry.caps && registry.caps.research === false);
}

/** ComfyUI is found on this machine: true / false, or null while the capabilities are not known. */
function comfyState() {
  if (!registry.caps) return null;
  return !!registry.caps.comfy;
}

/** A flow can run: its archetype has a workflow, or it is a built-in chain and the research tree is here. */
function flowAvailable(flowKey) {
  const flow = FLOWS[flowKey];
  if (!flow || !flow.builtinJob) return true;
  return !!flowEngineId(flowKey) || researchOn();
}

/**
 * Why a plan cannot launch yet, in plain words: no workflow for its type, or a workflow
 * while ComfyUI is missing. null when it can run.
 */
function planBlock(flowKey) {
  if (!flowAvailable(flowKey)) return { kind: 'no_workflow', archetype: archetypeOfFlow(flowKey) };
  if (flowEngineId(flowKey) && comfyState() === false) return { kind: 'comfy' };
  return null;
}

/** The one-line card that stands in for a built-in entry (Mes créations) when the research tree is not here. */
function noWorkflowLineHtml(archetype) {
  return `<div class="creation-empty" data-no-workflow="${esc(archetype)}">
    <span>${esc(t('proto.standalone.no_workflow'))}</span>
    <button type="button" class="ai-btn-secondary" data-add-workflow>${esc(t('proto.standalone.add_button'))}</button>
  </div>`;
}

/** The card of a blocked plan: the reason, and the one button that fixes it. */
function blockCardHtml(block) {
  if (block.kind === 'comfy') {
    return `<div class="plan-shape plan-shape-none" id="plan-block"><div class="plan-shape-q">${esc(t('proto.standalone.comfy_needed'))}</div>
      <button type="button" class="ai-btn-secondary" id="plan-comfy">${esc(t('proto.standalone.comfy_open'))}</button></div>`;
  }
  const line = t('proto.standalone.no_workflow');
  return `<div class="plan-shape plan-shape-none" id="plan-block"><div class="creation-empty" title="${esc(line)}"><span>${esc(line)}</span></div>
    <button type="button" class="ai-btn-secondary" id="plan-add-workflow">${esc(t('proto.standalone.open_creations'))}</button></div>`;
}

/** The capabilities answer, kept as the UI needs it (research assumed when the field is missing). */
function normaliseCaps(raw) {
  if (!raw || typeof raw !== 'object') return null;
  return {
    research: raw.research !== false,
    research_dir: raw.research_dir || null,
    comfy: raw.comfy || null,
    comfy_up: !!raw.comfy_up,
    gallery: Number(raw.gallery) || 0,
  };
}

/** The index of the archetype step of a flow (-1 when there is none). */
function engineStepIndex(flowKey) {
  const flow = FLOWS[flowKey];
  if (!flow) return -1;
  return flow.steps.findIndex((s) => s.archetype);
}

/** True when this step is the archetype step (its engine is a select). */
function isArchetypeStep(flowKey, stepIndex) {
  const flow = FLOWS[flowKey];
  const step = flow && flow.steps[stepIndex];
  return !!(step && step.archetype);
}

/** The name of an engine, in the language of the interface. */
function engineLabel(engine) {
  if (!engine) return '';
  const lab = engine.label;
  if (lab && typeof lab === 'object') {
    const lang = getLang();
    return lab[lang] || lab.en || lab.fr || Object.values(lab)[0] || engine.id;
  }
  if (typeof lab === 'string' && lab) return lab;
  return engine.id || '';
}

/** "installed" / "missing: file" / "imported" / "online". */
function engineStatusText(engine) {
  if (!engine) return '';
  if (engine.status === 'missing') {
    const miss = engine.missing && engine.missing.length ? engine.missing[0] : '';
    return miss
      ? t('proto.engines.status_missing_file', { file: miss })
      : t('proto.engines.status_missing');
  }
  if (engine.missing_nodes && engine.missing_nodes.length) {
    return t('proto.engines.status_missing_node', { name: engine.missing_nodes[0].name || '' });
  }
  if (engine.status === 'online') return t('proto.engines.status_online');
  if (engine.source === 'user') return t('proto.engines.status_imported');
  return t('proto.engines.status_installed');
}

/** The number of minutes an engine takes (a number, or a table per machine). */
function engineMinutes(engine) {
  const m = engine ? engine.minutes : 0;
  if (typeof m === 'number') return Number(m) || 0;
  if (m && typeof m === 'object') {
    const keys = Object.keys(m);
    const key = keys.find((k) => /1660|6gb/i.test(k)) || keys[0];
    return Number(m[key]) || 0;
  }
  return 0;
}

/** "~5 min / image" — the time on this card, from the registry. */
function engineTimeText(engine) {
  const m = engineMinutes(engine);
  if (!m || !isFinite(m) || m <= 0) return '';
  const round = m < 10 ? Number(m.toFixed(1)) : Math.round(m);
  return engine && (engine.archetype === 'animation' || engine.archetype === 'creature')
    ? t('proto.engines.time_clip', { min: round })
    : t('proto.engines.time', { min: round });
}

/** The note of an engine, in the language of the interface: it says what the
 *  engine is good at (the registry owns it). */
function engineNoteText(engine) {
  if (!engine) return '';
  const notes = engine.notes;
  if (notes && typeof notes === 'object') {
    const lang = getLang();
    return notes[lang] || notes.en || notes.fr || Object.values(notes)[0] || '';
  }
  return typeof notes === 'string' ? notes : '';
}

/** A real engine, described like the static ones (same fields, one shape). */
function describeReal(engine) {
  return {
    id: engine.id,
    archetype: engine.archetype,
    label: engineLabel(engine),
    time: engineTimeText(engine),
    note: engineNoteText(engine),
    perImage: engineMinutes(engine),
    fit: '',
    lic: engine.licence || '',
    state: (engine.status === 'missing' || (engine.missing_nodes && engine.missing_nodes.length))
      ? 'missing'
      : (engine.status === 'online' ? 'online' : (engine.source === 'user' ? 'imported' : 'installed')),
    statusText: engineStatusText(engine),
    missing: engine.missing || [],
    models: engine.models || [],
    cloud: engine.cloud || null,
    params: engine.params || [],
    asks: engine.asks,
    real: true,
  };
}

/**
 * The built-in 3D chain of an archetype (views: character_views, creature:
 * blob_monster), described like an engine: it is the default entry.
 */
function describeBuiltin(flowKey) {
  const flow = FLOWS[flowKey];
  return {
    id: '',
    archetype: flow.archetype,
    label: t('proto.archetype.builtin'),
    time: t('proto.engines.time_total', { min: flow.minutes }),
    note: '',
    perImage: 0,
    fit: '',
    lic: '',
    state: 'builtin',
    statusText: t('proto.archetype.builtin_status'),
    missing: [],
    models: [],
    cloud: null,
    params: [],
    asks: null,
    real: false,
  };
}

/** One of the informative steps (shape, anim, pix, out). */
function describeStatic(engine) {
  if (!engine) return null;
  const state = ENGINE_STATE[engine.id] || 'missing';
  return {
    id: engine.id,
    archetype: '',
    label: t(engine.labelKey),
    time: engineTime(engine),
    note: '',
    perImage: 0,
    fit: engine.fit,
    lic: t(engine.lic),
    state,
    statusText: engineStateLabel(engine.id),
    missing: [],
    models: [],
    cloud: null,
    real: false,
  };
}

function descStateClass(d) {
  if (!d) return '';
  if (d.state === 'installed' || d.state === 'imported' || d.state === 'builtin') return 'is-on';
  if (d.state === 'online') return 'is-web';
  if (d.state === 'file') return '';
  return 'is-off';
}

/**
 * Load the engines and the per-flow choices (once, then kept in memory).
 * The two jobs are independent: one failing does not hide the other.
 * A load started before a reset is dropped: the newest one wins.
 */
async function loadRegistry(force = false) {
  if (registry.loaded && !force) return registry.flows;
  const gen = registry.generation;
  if (!force && registry.loading && registry.loadingGen === gen) return registry.loading;
  const box = {};
  box.promise = (async () => {
    const [engRes, flowRes, capRes] = await Promise.allSettled([
      jobResult('engines_list', {}),
      jobResult('flows_get', {}),
      jobResult('capabilities', {}),
    ]);
    if (gen !== registry.generation) return registry.flows;   // a reset happened meanwhile
    registry.loading = null;
    // What this install can do: a failure keeps the app as it was (research assumed, ComfyUI not known).
    registry.caps = capRes.status === 'fulfilled' ? normaliseCaps(capRes.value) : null;
    let ok = true;
    if (engRes.status === 'fulfilled') {
      registry.engines = normaliseEngines(engRes.value);
      const raw = engRes.value || {};
      if (raw.templates_path) registry.templatesPath = String(raw.templates_path);
    } else {
      ok = false;
      registry.error = (engRes.reason && engRes.reason.message) || String(engRes.reason);
      Pixeliate.log(`[engines] engines_list: ${registry.error}`, 'error');
    }
    if (flowRes.status === 'fulfilled') {
      registry.choice = normaliseChoice(flowRes.value);
      registry.flows = legacyFlows(flowRes.value, registry.choice);
      registry.retouch = normaliseRetouch(flowRes.value);
    } else {
      ok = false;
      registry.error = (flowRes.reason && flowRes.reason.message) || String(flowRes.reason);
      Pixeliate.log(`[engines] flows_get: ${registry.error}`, 'error');
    }
    registry.loaded = ok;
    renderFlowSelect();
    renderAdvanced();
    renderPrefs();
    if (state.plan) renderPlanCard();
    return registry.flows;
  })();
  registry.loading = box.promise;
  registry.loadingGen = gen;
  return box.promise;
}

/**
 * The flows sent to the backend. `archetypes` is the source of truth; the
 * backend rewrites its file from this payload, so it is always sent (a
 * payload without it would drop the choices). The per-flow fields follow it.
 */
function flowsPayload() {
  const c = registry.choice || {};
  const legacy = registry.flows || {};
  const out = {
    image: { draw: c.image || '' },
    monster: { draw: (legacy.monster && legacy.monster.draw) || c.image || '' },
    character: { draw: (legacy.character && legacy.character.draw) || c.image || '' },
    animate: { animate: c.animation || '' },
    archetypes: {},
  };
  ARCHETYPES.forEach((a) => { out.archetypes[a] = c[a] || null; });
  // the retouch choice is kept too: a payload without it would drop it on the backend
  out.retouch = {};
  RETOUCH_TOOLS.forEach((tool) => { out.retouch[tool] = retouchEngineId(tool); });
  return out;
}

/** Save the per-flow choices (the one source of truth). */
async function saveFlows() {
  try {
    await jobResult('flows_save', { flows: flowsPayload() });
    return true;
  } catch (err) {
    const msg = (err && err.message) || String(err);
    Pixeliate.showToast(t('proto.engines.save_failed', { error: msg }), 'error');
    Pixeliate.log(`[engines] flows_save: ${msg}`, 'error');
    return false;
  }
}

/**
 * Choose the workflow that fills an archetype, and save it. An empty id is
 * the built-in chain (views, creature only).
 */
async function setArchetypeEngine(archetype, engineId) {
  if (!ARCHETYPES.includes(archetype)) return;
  const id = engineId ? String(engineId) : null;
  if (id && !engineById(id)) return;
  registry.choice[archetype] = id;
  if (archetype === 'image') registry.flows.image = { draw: id || '' };
  if (archetype === 'animation') registry.flows.animate = { animate: id || '' };
  await saveFlows();
  refreshEngineViews();
}

/** Redraw every view that shows the choice: Avancé, Mes créations and the plan card. */
function refreshEngineViews() {
  renderAdvanced();
  renderPrefs();
  if (state.plan) renderPlanCard();
}

// ════════════════════════════════════════════════════════════
// Small helpers
// ════════════════════════════════════════════════════════════

const $ = (sel) => document.querySelector(sel);
const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
};
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

function engineTime(engine) {
  if (!engine.time) return '';
  return t(engine.time.unit, { v: engine.time.v });
}

/**
 * The engine of a step, described the same way for the real engines and
 * for the informative ones. The archetype step is the chosen workflow, or
 * the built-in chain when none is chosen.
 */
function engineOf(flowKey, stepIndex) {
  const flow = FLOWS[flowKey];
  if (!flow) return null;
  const step = flow.steps[stepIndex];
  if (!step) return null;
  if (step.archetype) {
    const eng = flowEngine(flowKey);
    if (eng) return describeReal(eng);
    return usesBuiltin(flowKey) ? describeBuiltin(flowKey) : null;
  }
  const list = ENGINES[step.kind] || [];
  const chosen = step.engine;
  return describeStatic(list.find((e) => e.id === chosen) || list[0]);
}

/** The name of the fixed engine of a step, when the step has no select. */
function fixedEngineText(flowKey, stepIndex) {
  const d = engineOf(flowKey, stepIndex);
  return d ? d.label : '';
}

/**
 * The options of an archetype select: the built-in chain first (views and
 * creature: the default entry), then the workflows of this archetype only,
 * each one line with its status, its time and its note. A missing workflow
 * is seen but not selectable.
 */
function archetypeOptions(archetype) {
  const chosenId = engineIdOf(archetype);
  let html = '';
  if (BUILTIN_ARCHETYPES.has(archetype) && researchOn()) {
    const b = describeBuiltin(FLOW_OF_ARCHETYPE[archetype]);
    const text = `${b.label} — ${b.statusText} · ${b.time}`;
    html += `<option value=""${chosenId ? '' : ' selected'} title="${esc(text)}">${esc(text)}</option>`;
  }
  const list = enginesForArchetype(archetype);
  if (!list.length && !html) {
    return `<option value="" disabled>${esc(t('proto.engines.list_unavailable'))}</option>`;
  }
  html += list
    .map((e) => {
      const d = describeReal(e);
      const disabled = d.state === 'missing' ? ' disabled' : '';
      const sel = e.id === chosenId ? ' selected' : '';
      const time = d.time ? ` · ${d.time}` : '';
      const note = d.note ? ` · ${d.note}` : '';
      const text = `${d.label} — ${d.statusText}${time}${note}`;
      return `<option value="${esc(e.id)}"${sel}${disabled} title="${esc(text)}">${esc(text)}</option>`;
    })
    .join('');
  return html;
}

/**
 * The steps of a flow, in order. The archetype step gets the select of its
 * archetype; the other steps stay plain words. Créer › Avancé uses this
 * rendering: one truth, one source.
 */
function flowStepsHtml(flowKey) {
  const flow = FLOWS[flowKey];
  if (!flow || !flow.steps.length) return '';
  let html = '';
  flow.steps.forEach((step, i) => {
    const d = engineOf(flowKey, i);
    const wired = isArchetypeStep(flowKey, i);
    html += `<div class="flow-step${wired ? ' is-wired' : ''}" data-flow="${esc(flowKey)}" data-step="${i}">
      <span class="flow-step-n">${i + 1}</span>
      <span class="flow-step-name">${esc(t(step.labelKey))}</span>`;
    if (wired) {
      html += `<select class="dropdown flow-engine-select" data-archetype="${esc(step.archetype)}">${archetypeOptions(step.archetype)}</select>`;
    } else {
      html += `<span class="flow-step-fixed">${esc(fixedEngineText(flowKey, i))}</span>`;
    }
    html += `</div>`;
    if (wired && d) {
      html += `<div class="flow-step-meta">
        <span class="flow-status ${descStateClass(d)}">${esc(d.statusText)}</span>
        ${d.time ? `<span class="flow-time">${esc(d.time)}</span>` : ''}
        ${d.note ? `<span class="flow-note" title="${esc(d.note)}">${esc(d.note)}</span>` : ''}
      </div>`;
    }
  });
  return html;
}

/**
 * The estimated time of a flow: the built-in chain has its own, a workflow
 * gives the time of one run (per image for the image archetype).
 */
function flowMinutes(flowKey) {
  const flow = FLOWS[flowKey];
  if (!flow) return 0;
  if (usesBuiltin(flowKey)) return flow.minutes;
  const idx = engineStepIndex(flowKey);
  if (idx < 0) return flow.minutes;
  const d = engineOf(flowKey, idx);
  const per = d ? Number(d.perImage) : 0;
  if (!per || !isFinite(per) || per <= 0) return flow.minutes;
  return Math.max(1, Math.round(per));
}

/** The engine state of an engine id: installed / missing / online / file. */
function engineStateLabel(engineId) {
  const state = ENGINE_STATE[engineId] || 'missing';
  if (state === 'installed') return t('proto.prefs.engine_installed');
  if (state === 'online') return t('proto.prefs.engine_online');
  if (state === 'file') return t('proto.prefs.engine_file');
  return t('proto.prefs.engine_missing');
}

/** Plain-word names of the steps of a flow. */
function jobSteps(flowKey) {
  const flow = FLOWS[flowKey];
  const names = [];
  flow.steps.forEach((step) => names.push(t(step.labelKey)));
  return names;
}

/** The plain-word name of a job progress message. */
const STAGE_WORDS = {
  interpret: 'proto.stage.interpret',
  guide: 'proto.stage.guide',
  shape: 'proto.stage.guide',
  paint: 'proto.stage.paint',
  krea: 'proto.stage.krea',
  fit: 'proto.stage.fit',
  warp: 'proto.stage.warp',
  sprites: 'proto.stage.sprites',
  anim: 'proto.stage.anim',
  start: 'proto.stage.prepare',
  prepare: 'proto.stage.prepare',
  video: 'proto.stage.video',
};

function plainStep(payload) {
  const stage = payload && payload.stage ? String(payload.stage) : '';
  if (STAGE_WORDS[stage]) return t(STAGE_WORDS[stage]);
  const message = payload && payload.message ? String(payload.message) : '';
  // The message is already plain most of the time: keep it, drop the paths.
  const cleaned = message
    .replace(/[A-Za-z]:\\[^\s"]+/g, '')
    .replace(/\s*\(\d+\/\d+\)\s*$/, '')
    .trim();
  return cleaned || t('proto.stage.prepare');
}

function loadImage(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error('image not found: ' + url));
    img.src = url;
  });
}

// ════════════════════════════════════════════════════════════
// Running a job
// ════════════════════════════════════════════════════════════

/**
 * Test seam: the e2e suite registers a canned result for a job name so the
 * GPU jobs can be exercised without a card. Never set outside the tests.
 */
const fakeJobs = new Map();
/** Test seam: the e2e suite records the links the app would open, so no real browser opens. Never set outside the tests. */
let fakeOpener = null;

async function creerRunJob(name, params = {}, handlers = {}) {
  if (fakeJobs.has(name)) {
    const canned = fakeJobs.get(name);
    if (handlers.onProgress) handlers.onProgress({ type: 'progress', stage: 'start', pct: 100, message: '' });
    // The fake gets the handlers too: it can send partial results.
    const value = typeof canned === 'function' ? await canned(params, handlers) : canned;
    return value;
  }
  const { jobId, promise } = await Pixeliate.runPipelineJob(name, params, handlers);
  return { jobId, promise };
}

/** Start a job and resolve with its result (a fake answers right away). */
async function runJob(name, params, handlers) {
  const r = await creerRunJob(name, params, handlers);
  if (r && typeof r === 'object' && isPromise(r.promise)) return r;
  return { jobId: null, promise: Promise.resolve(r) };
}

// ════════════════════════════════════════════════════════════
// CREER TAB — chat first
// ════════════════════════════════════════════════════════════

const state = {
  messages: [],
  plan: null,          // { flow, description, interpretation }
  interpretation: null,
};

function renderFlowSelect() {
  const sel = $('#creer-flow');
  if (!sel) return;
  sel.innerHTML = '';
  // A built-in chain that is not here (no research tree, no workflow for it) is not offered; the select then shows
  // the first flow it has. The chosen flow itself stays as it is: a request that needs it gets the card in the chat.
  Object.keys(FLOWS).forEach((key) => {
    if (!flowAvailable(key)) return;
    const o = document.createElement('option');
    o.value = key;
    o.textContent = t(FLOWS[key].labelKey);
    if (key === currentFlow) o.selected = true;
    sel.appendChild(o);
  });
}

let advOpen = false;

function renderAdvanced() {
  const box = $('#creer-advanced');
  if (!box) return;
  if (currentMode !== 'advanced') {
    box.style.display = 'none';
    box.innerHTML = '';
    return;
  }
  box.style.display = 'block';
  const flow = FLOWS[currentFlow];
  if (flow.soon) {
    box.innerHTML = `<p class="hint">${esc(t('proto.creer.tileset.soon'))}</p>`;
    return;
  }
  // Standalone: a flow that is not offered (no research tree, no workflow for it) shows its one line, not its steps.
  if (!flowAvailable(currentFlow)) {
    box.innerHTML = `<div class="adv-box">${noWorkflowLineHtml(archetypeOfFlow(currentFlow))}</div>`;
    const open = box.querySelector('[data-add-workflow]');
    if (open) open.addEventListener('click', () => openPrefs('creations'));
    return;
  }
  const summary = flow.steps
    .map((step, i) => {
      const d = engineOf(currentFlow, i);
      return d ? esc(d.label).replace(/\s*\(.*\)$/, '') : '';
    })
    .filter(Boolean)
    .join(' · ');
  let html = `<details class="adv-box"${advOpen ? ' open' : ''}><summary class="adv-summary">
      <span class="adv-title">${esc(t('proto.creer.engines'))}</span><span class="adv-sum-text">${summary}</span></summary>`;
  html += `<div class="adv-steps">${flowStepsHtml(currentFlow)}</div>`;
  // the knobs of the chosen workflow, under its engine (Avancé only: Simple sends the defaults)
  html += paramsBlockHtml(flowEngine(currentFlow));
  html += `<p class="hint adv-hint">${esc(t('proto.creer.adv_hint'))}</p></details>`;
  box.innerHTML = html;
  box.querySelector('details')?.addEventListener('toggle', (ev) => { advOpen = ev.target.open; });
  box.querySelectorAll('.flow-engine-select').forEach((sel) => {
    sel.addEventListener('change', () => setArchetypeEngine(sel.dataset.archetype, sel.value));
  });
  bindParamInputs(box);
}

// ════════════════════════════════════════════════════════════
// PARAMETERS — the knobs of a workflow (standard v2, §4)
//
// Créer › Avancé shows the params of the chosen engine. The values are
// remembered per engine, on this machine only. Simple mode sends the defaults
// and shows nothing. Each value is checked against its type and its bounds.
// ════════════════════════════════════════════════════════════

const PARAM_KEY_PREFIX = 'pixeliate.params.';

/** The name of a param, in the language of the interface. */
function paramLabel(spec) {
  const lab = spec.label || {};
  if (typeof lab === 'string') return lab || spec.id;
  const lang = getLang();
  return lab[lang] || lab.en || lab.fr || spec.id;
}

/** The values remembered for one engine on this machine. Never throws. */
function storedParams(engineId) {
  try {
    const raw = localStorage.getItem(PARAM_KEY_PREFIX + engineId);
    const obj = raw ? JSON.parse(raw) : null;
    return obj && typeof obj === 'object' && !Array.isArray(obj) ? obj : {};
  } catch (e) {
    return {};
  }
}

function storeParams(engineId, values) {
  try {
    localStorage.setItem(PARAM_KEY_PREFIX + engineId, JSON.stringify(values));
  } catch (e) { /* the browser keeps nothing: the defaults apply next time */ }
}

/**
 * One value of a param, checked against its type and its bounds.
 * -> { ok: true, value } or { ok: false, reason } (the reason is in the language of the interface).
 */
function checkParam(spec, raw) {
  const name = paramLabel(spec);
  if (spec.type === 'bool') return { ok: true, value: raw === true || raw === 'true' };
  if (spec.type === 'text') return { ok: true, value: raw === undefined || raw === null ? '' : String(raw) };
  if (spec.type === 'choice') {
    const v = String(raw);
    return spec.options.includes(v)
      ? { ok: true, value: v }
      : { ok: false, reason: t('proto.params.not_option', { name }) };
  }
  const num = typeof raw === 'number' ? raw : Number(String(raw).trim().replace(',', '.'));
  if (String(raw).trim() === '' || !isFinite(num)) return { ok: false, reason: t('proto.params.not_number', { name }) };
  if (spec.type === 'int' && !Number.isInteger(num)) return { ok: false, reason: t('proto.params.not_integer', { name }) };
  const hasMin = spec.min !== null && spec.min !== undefined && !Number.isNaN(spec.min);
  const hasMax = spec.max !== null && spec.max !== undefined && !Number.isNaN(spec.max);
  if (hasMin && hasMax && (num < spec.min || num > spec.max)) {
    return { ok: false, reason: t('proto.params.out_of_range', { name, min: spec.min, max: spec.max }) };
  }
  if (hasMin && num < spec.min) return { ok: false, reason: t('proto.params.out_min', { name, min: spec.min }) };
  if (hasMax && num > spec.max) return { ok: false, reason: t('proto.params.out_max', { name, max: spec.max }) };
  return { ok: true, value: num };
}

/**
 * What the request itself says about a param (standard v2 §4: "a knight, 16
 * colours, 8 frames"): « 16 couleurs » / « 16 colours » / « 16 colores » set
 * `colours`, « 8 frames » / « 8 images » set `frames`. Only the params the
 * engine really has, and only int / float ones.
 */
const REQUEST_NUMBERS = [
  { re: /(\d+)[\s-]*(?:couleurs?|colou?rs?|colores?)\b/i, isParam: (id) => /^colou?rs$/.test(id) },
  { re: /(\d+)[\s-]*(?:frames?|images?|fotogramas?)\b/i, isParam: (id) => id === 'frames' },
];

/**
 * The values the request gives to the params of an engine.
 * -> { values: { id: value }, said: ['Couleurs 16'], refused: ['reason'] }
 * A number that does not fit the bounds is refused with its reason, not applied.
 */
function requestParamValues(description, engine) {
  const out = { values: {}, said: [], refused: [] };
  if (!engine || !description || !(engine.params || []).length) return out;
  REQUEST_NUMBERS.forEach(({ re, isParam }) => {
    const m = re.exec(String(description));
    if (!m) return;
    const spec = engine.params.find((p) => isParam(p.id));
    if (!spec || (spec.type !== 'int' && spec.type !== 'float')) return;
    const checked = checkParam(spec, Number(m[1]));
    if (!checked.ok) {
      out.refused.push(checked.reason);
      return;
    }
    out.values[spec.id] = checked.value;
    out.said.push(`${paramLabel(spec)} ${checked.value}`);
  });
  return out;
}

/**
 * The values an engine runs with: the remembered ones in Advanced, the
 * defaults otherwise. A remembered value that no longer fits its bounds falls
 * back to the default. `overrides` (from the request) win over all of them.
 */
function paramValuesFor(engine, advanced, overrides = {}) {
  const out = {};
  const remembered = advanced ? storedParams(engine.id) : {};
  (engine.params || []).forEach((spec) => {
    if (Object.prototype.hasOwnProperty.call(overrides, spec.id)) {
      out[spec.id] = overrides[spec.id];
      return;
    }
    const stored = Object.prototype.hasOwnProperty.call(remembered, spec.id)
      ? checkParam(spec, remembered[spec.id])
      : { ok: false };
    if (stored.ok) {
      out[spec.id] = stored.value;
      return;
    }
    const def = checkParam(spec, spec.default);
    out[spec.id] = def.ok ? def.value : spec.default;
  });
  return out;
}

/** The one line that sums up the values of an engine: « 32 couleurs · 16-bit ». */
function paramsSummary(engine, advanced, overrides = {}) {
  if (!engine || !(engine.params || []).length) return '';
  const values = paramValuesFor(engine, advanced, overrides);
  return engine.params
    .map((spec) => {
      const v = values[spec.id];
      const label = paramLabel(spec);
      if (spec.type === 'bool') return v ? label : t('proto.params.bool_off', { label: label.toLowerCase() });
      if (spec.type === 'int' || spec.type === 'float') return `${v} ${label.toLowerCase()}`;
      return String(v);
    })
    .join(' · ');
}

/** One param as a row: a number (with its bounds), a choice, a text or a checkbox. */
function paramRowHtml(spec, value) {
  const id = esc(spec.id);
  const label = esc(paramLabel(spec));
  let control;
  if (spec.type === 'int' || spec.type === 'float') {
    const lo = spec.min !== null && spec.min !== undefined ? ` min="${esc(String(spec.min))}"` : '';
    const hi = spec.max !== null && spec.max !== undefined ? ` max="${esc(String(spec.max))}"` : '';
    const step = spec.type === 'int' ? '1' : 'any';
    control = `<input type="number" class="param-input" data-param="${id}" value="${esc(String(value))}"${lo}${hi} step="${step}" />`;
  } else if (spec.type === 'choice') {
    const options = spec.options
      .map((o) => `<option value="${esc(o)}"${o === String(value) ? ' selected' : ''}>${esc(o)}</option>`)
      .join('');
    control = `<select class="dropdown param-input" data-param="${id}">${options}</select>`;
  } else if (spec.type === 'bool') {
    control = `<input type="checkbox" class="param-input" data-param="${id}"${value ? ' checked' : ''} />`;
  } else {
    control = `<input type="text" class="param-input" data-param="${id}" value="${esc(String(value))}" />`;
  }
  return `<label class="param-row"><span class="param-label">${label}</span>${control}</label>`;
}

/** The block of the params of an engine (empty when it has none). */
function paramsBlockHtml(engine) {
  if (!engine || !(engine.params || []).length) return '';
  const values = paramValuesFor(engine, true);
  const rows = engine.params.map((spec) => paramRowHtml(spec, values[spec.id])).join('');
  return `<div class="params-block" data-engine="${esc(engine.id)}">
      <div class="params-title">${esc(t('proto.params.title'))}</div>
      ${rows}
      <p class="hint params-note">${esc(t('proto.params.saved_hint'))}</p>
      <p class="param-error" role="alert" hidden></p>
    </div>`;
}

function bindParamInputs(box) {
  box.querySelectorAll('.params-block').forEach((block) => {
    const engine = engineById(block.dataset.engine);
    if (!engine) return;
    block.querySelectorAll('.param-input').forEach((input) => {
      input.addEventListener('change', () => onParamChange(engine, block, input));
    });
  });
}

/** A value typed in: kept when it fits, refused (with the reason, the last good value back) when not. */
function onParamChange(engine, block, input) {
  const spec = engine.params.find((p) => p.id === input.dataset.param);
  if (!spec) return;
  const err = block.querySelector('.param-error');
  const res = checkParam(spec, spec.type === 'bool' ? input.checked : input.value);
  if (!res.ok) {
    const shown = paramValuesFor(engine, true)[spec.id];
    if (spec.type === 'bool') input.checked = !!shown;
    else input.value = String(shown);
    if (err) { err.textContent = res.reason; err.hidden = false; }
    return;
  }
  const values = storedParams(engine.id);
  values[spec.id] = res.value;
  storeParams(engine.id, values);
  if (err) { err.textContent = ''; err.hidden = true; }
  if (state.plan) renderPlanCard();
}

function renderModeSwitch() {
  document.querySelectorAll('#creer-mode .seg-btn').forEach((b) => {
    b.classList.toggle('active', b.dataset.mode === currentMode);
  });
  const hint = $('#creer-mode-hint');
  if (hint) hint.textContent = t('proto.creer.mode_hint');
}

function addMessage(who, html) {
  const log = $('#creer-log');
  if (!log) return null;
  const node = el('div', 'creer-msg ' + (who === 'me' ? 'creer-msg-me' : 'creer-msg-bot'));
  node.innerHTML = html;
  log.appendChild(node);
  state.messages.push({ who, html });
  log.scrollTop = log.scrollHeight;
  return node;
}

function greetIfEmpty() {
  if (state.messages.length) return;
  addMessage('bot', `<p>${esc(t('proto.creer.greeting'))}</p>`);
}

function scrollLogToEnd() {
  const log = $('#creer-log');
  if (!log) return;
  log.scrollTop = log.scrollHeight;
  log.querySelectorAll('img').forEach((img) => {
    if (!img.complete) img.addEventListener('load', () => { log.scrollTop = log.scrollHeight; });
  });
}

/** The plan card: steps in plain words, time on this card, three buttons. */
function planHtml(flowKey, description, interpretation) {
  const flow = FLOWS[flowKey];
  // Standalone: why this plan cannot launch yet (no workflow for its type, or ComfyUI missing), or null.
  const block = planBlock(flowKey);
  // Four variants cost four times one image.
  const mins = flowKey === 'image' ? flowMinutes(flowKey) * planVariants() : flowMinutes(flowKey);
  let steps = '';
  if (currentMode === 'advanced') {
    let items = '';
    flow.steps.forEach((step, i) => {
      const d = engineOf(flowKey, i);
      items += `<li><span class="plan-step-name">${esc(t(step.labelKey))}</span><span class="plan-step-eng">${esc(d ? d.label : '')}</span></li>`;
    });
    steps = `<ol class="plan-steps">${items}</ol>`;
  } else {
    steps = `<div class="plan-steps-inline">${flow.steps
      .map((step) => esc(t(step.labelKey)))
      .join(' <span aria-hidden="true">→</span> ')}</div>`;
  }
  // The archetype's engine: the chosen workflow (with its params in one line), or the built-in chain.
  const archetypeIdx = engineStepIndex(flowKey);
  const draw = archetypeIdx >= 0 ? engineOf(flowKey, archetypeIdx) : null;
  // The numbers of the request set the params of the engine (one line says so).
  const fromRequest = usesBuiltin(flowKey) ? null : requestParamValues(description, flowEngine(flowKey));
  const summary = usesBuiltin(flowKey)
    ? ''
    : paramsSummary(flowEngine(flowKey), currentMode === 'advanced', fromRequest ? fromRequest.values : {});
  const requestLine = fromRequest && (fromRequest.said.length || fromRequest.refused.length)
    ? `<div class="plan-params plan-request">${esc([
      fromRequest.said.length ? t('proto.creer.plan_request_said', { list: fromRequest.said.join(' · ') }) : '',
      fromRequest.refused.length ? t('proto.creer.plan_request_refused', { reason: fromRequest.refused.join(' ') }) : '',
    ].filter(Boolean).join(' '))}</div>`
    : '';
  // A flow with no workflow for its type names no engine (the built-in chain is not here).
  const engineLine = draw && !(block && block.kind === 'no_workflow')
    ? `<div class="plan-engine"><b>${esc(draw.label)}</b><span>${esc(draw.statusText)}${draw.time ? ` · ${esc(draw.time)}` : ''}</span></div>${summary ? `<div class="plan-params">${esc(summary)}</div>` : ''}${requestLine}`
    : '';
  const reading = interpretation
    ? `<div class="plan-desc">${esc(t('proto.creer.plan_reading', { what: readingText(interpretation) }))}</div>`
    : '';
  // A long flow (8 views, ~36 min) must offer the short one in one click.
  const switchImage = flowKey !== 'image' && flowKey !== 'animate' && !flow.soon
    ? `<button type="button" class="ai-btn-secondary plan-switch-image" id="plan-switch-image"
         title="${esc(t('proto.creer.plan_switch_image_hint'))}">${esc(t('proto.creer.plan_switch_image', { min: flowMinutes('image') }))}</button>`
    : '';
  // No engine for this slot (or a missing one): Lancer stays off and the
  // reason is shown.
  const usesSlotEngine = archetypeIdx >= 0 && !usesBuiltin(flowKey);
  const engineProblem = (usesSlotEngine && !flow.soon && (!draw || draw.state === 'missing'))
    ? (draw ? draw.statusText : t('proto.creer.engine_missing'))
    : '';
  // Standalone: no workflow for this type, or ComfyUI missing for the workflow chosen: the reason replaces the engine problem.
  const noEngine = !!engineProblem || !!block;
  let blocked = '';
  if (block) blocked = blockCardHtml(block);
  else if (engineProblem) {
    blocked = `<div class="plan-shape plan-shape-none"><div class="plan-shape-q">${esc(engineProblem)}</div>
       <button type="button" class="ai-btn-secondary" id="plan-engines">${esc(t('proto.creer.see_engines'))}</button></div>`;
  }
  const soon = flow.soon
    ? `<div class="plan-shape plan-shape-none"><div class="plan-shape-q">${esc(t('proto.creer.tileset.soon'))}</div></div>`
    : '';
  const disabled = noEngine || flow.soon ? ' disabled' : '';
  return `<div class="plan-card" id="plan-card">
    <div class="plan-head"><span class="plan-spark">${SPARKLE}</span> ${esc(t('proto.creer.plan_title'))} — ${esc(t(flow.labelKey))}</div>
    ${description ? `<div class="plan-desc">${esc(t('proto.creer.plan_desc', { what: description }))}</div>` : ''}
    ${reading}
    ${steps}
    ${engineLine}
    ${choicesHtml(flowKey)}
    <div class="plan-time"><b>${esc(t('proto.creer.plan_time', { min: mins }))}</b><span>${esc(t('proto.creer.plan_time_on', { gpu: gpuLabel() }))}</span></div>
    ${blocked}
    ${soon}
    <div class="plan-actions">
      <button type="button" class="ai-btn" id="plan-launch"${disabled}>${esc(t('proto.creer.plan_launch'))}</button>
      <button type="button" class="ai-btn-secondary" id="plan-night"${disabled}>${esc(t('proto.creer.plan_night'))}</button>
      <button type="button" class="ai-btn-secondary" id="plan-edit">${esc(t('proto.creer.plan_edit'))}</button>
    </div>
    ${switchImage ? `<div class="plan-switch">${switchImage}</div>` : ''}
  </div>`;
}

/** The choice chips of a plan: the variants (image) or the frames (animate). */
function choicesHtml(flowKey) {
  if (flowKey === 'image') {
    const cur = planVariants();
    return `<div class="plan-choice"><span class="plan-choice-label">${esc(t('proto.creer.variants_label'))}</span>
      <div class="plan-chips">${[1, 2, 4].map((n) => (
        `<button type="button" class="chip${n === cur ? ' is-on' : ''}" data-variants="${n}">${n}</button>`
      )).join('')}</div></div>`;
  }
  if (flowKey === 'animate') {
    const cur = planFrames();
    return `<div class="plan-choice"><span class="plan-choice-label">${esc(t('proto.creer.frames_label'))}</span>
      <div class="plan-chips">${[8, 16, 24].map((n) => (
        `<button type="button" class="chip${n === cur ? ' is-on' : ''}" data-frames="${n}">${n}</button>`
      )).join('')}</div></div>`;
  }
  return '';
}

/** The number of variants asked for (1, 2 or 4). */
function planVariants() {
  const n = Number(state.plan && state.plan.variants);
  return [1, 2, 4].includes(n) ? n : 1;
}

/** The number of frames asked for (8, 16 or 24). */
function planFrames() {
  const n = Number(state.plan && state.plan.frames);
  return [8, 16, 24].includes(n) ? n : 16;
}

/** The reading of the request, in plain words: no raw ids ("none", "feu"). */
function readingText(interp) {
  const parts = [];
  const kind = interp && interp.kind;
  if (kind && kind !== 'none') parts.push(t('proto.reading.kind.' + kind));
  const species = interp && interp.species;
  if (species && species !== 'none' && species !== 'absent') parts.push(species);
  const element = interp && interp.element;
  if (element && element !== 'none') parts.push(t('proto.reading.element.' + element));
  return parts.length ? parts.join(' · ') : t('proto.reading.unknown');
}

/** The name of the card, as measured by the hardware probe. */
function gpuLabel() {
  const profile = machineProfile;
  if (profile && profile.gpu && profile.gpu.name) {
    const vram = profile.gpu.vram_gb ? ` (${profile.gpu.vram_gb} Go)` : '';
    return `${profile.gpu.name}${vram}`;
  }
  return t('proto.creer.plan_time_on_default');
}

function renderPlanCard() {
  const node = document.getElementById('plan-card');
  if (!node || !state.plan) return;
  const fresh = document.createElement('div');
  fresh.innerHTML = planHtml(state.plan.flow, state.plan.description, state.plan.interpretation);
  const replacement = fresh.firstElementChild;
  node.replaceWith(replacement);
  bindPlanCard(replacement);
  scrollLogToEnd();
}

function bindPlanCard(card) {
  const launch = card.querySelector('#plan-launch');
  const night = card.querySelector('#plan-night');
  const edit = card.querySelector('#plan-edit');
  const engines = card.querySelector('#plan-engines');
  const switchImage = card.querySelector('#plan-switch-image');

  card.querySelectorAll('[data-variants]').forEach((chip) => {
    chip.addEventListener('click', () => {
      if (!state.plan) return;
      state.plan.variants = Number(chip.dataset.variants);
      renderPlanCard();
    });
  });
  card.querySelectorAll('[data-frames]').forEach((chip) => {
    chip.addEventListener('click', () => {
      if (!state.plan) return;
      state.plan.frames = Number(chip.dataset.frames);
      renderPlanCard();
    });
  });

  if (launch) {
    launch.addEventListener('click', () => {
      launch.disabled = true;
      if (night) night.disabled = true;
      startFlow(state.plan.flow, state.plan.description, state.plan.interpretation, false);
    });
  }
  if (night) {
    night.addEventListener('click', () => {
      launch.disabled = true;
      night.disabled = true;
      startFlow(state.plan.flow, state.plan.description, state.plan.interpretation, true);
    });
  }
  if (edit) {
    edit.addEventListener('click', () => {
      const input = $('#creer-input');
      if (input) input.focus();
      addMessage('bot', `<p>${esc(t('proto.creer.plan_edit_reply'))}</p>`);
    });
  }
  if (engines) {
    engines.addEventListener('click', () => {
      currentMode = 'advanced';
      renderModeSwitch();
      renderAdvanced();
      renderPlanCard();
    });
  }
  // Standalone: the blocked plan points to Mes créations (where the workflow is added, or ComfyUI's folder is given).
  const addWorkflow = card.querySelector('#plan-add-workflow');
  if (addWorkflow) addWorkflow.addEventListener('click', () => openPrefs('creations'));
  const comfyOpen = card.querySelector('#plan-comfy');
  if (comfyOpen) comfyOpen.addEventListener('click', () => openPrefs('creations'));
  if (switchImage) {
    switchImage.addEventListener('click', () => {
      // One click to trade the long flow for the short one.
      currentFlow = 'image';
      flowTouched = true;
      if (state.plan) state.plan.flow = 'image';
      renderFlowSelect();
      renderAdvanced();
      renderPlanCard();
    });
  }
}

/**
 * The chat: the request goes through the `interpret` job (rules engine), then
 * the plan card appears. No GPU job runs before the user presses Lancer.
 */
async function sendMessage() {
  const input = $('#creer-input');
  if (!input) return;
  const typed = input.value.trim();
  if (!typed) return;
  input.value = '';
  addMessage('me', `<p>${esc(typed)}</p>`);

  // Several subjects in one message ("un rat de glace et une épée de feu"): one plan at a time, the others are
  // announced and offered next — never dropped in silence (scenario Max, 2026-11-27).
  const subjects = splitSubjects(typed);
  const text = subjects[0];
  state.nextSubjects = subjects.slice(1);
  if (subjects.length > 1) {
    addMessage('bot', `<p>${esc(t('proto.creer.several_subjects', {
      n: subjects.length, first: subjects[0], rest: subjects.slice(1).join(' · '),
    }))}</p>`);
  }

  const flow = FLOWS[currentFlow];
  if (flow.soon) {
    setTimeout(() => addMessage('bot', `<p>${esc(t('proto.creer.tileset.soon'))}</p>`), 250);
    return;
  }

  // "Animer mon calque" needs something to animate: an empty active layer is
  // a plain message, not a plan. (Checked before the reading: the answer is
  // the same whatever the request.)
  if (currentFlow === 'animate' && !activeLayerHasPixels()) {
    addMessage('bot', `<p>${esc(t('proto.creer.animate_empty_layer'))}</p>`);
    scrollLogToEnd();
    return;
  }

  addMessage('bot', `<p>${esc(t('proto.creer.thinking'))}</p>`);
  let interpretation = null;
  try {
    interpretation = await interpretRequest(text);
  } catch (err) {
    addMessage('bot', `<p>${esc(t('proto.creer.interpret_failed', { error: err.message }))}</p>`);
    interpretation = { kind: 'monstre', species: 'absent', element: 'none' };
  }
  state.interpretation = interpretation;

  // The flow follows the interpretation when the user has not chosen one.
  if (!flowTouched && (currentFlow === 'monster' || currentFlow === 'character' || currentFlow === 'image')) {
    let want = currentFlow;
    let why = '';
    if (interpretation.kind === 'personnage') {
      want = 'character';
    } else if (interpretation.kind === 'objet') {
      want = 'image';
    } else if (interpretation.kind === 'monstre') {
      const chain = await chainOf(interpretation);
      if (chain === 'blob') {
        want = 'monster';
      } else {
        want = 'image';
        why = t('proto.creer.no_chain', { species: speciesLabel(interpretation) });
      }
    }
    if (want !== currentFlow) {
      currentFlow = want;
      renderFlowSelect();
      renderAdvanced();
    }
    if (why) addMessage('bot', `<p>${esc(why)}</p>`);
  }

  state.plan = { flow: currentFlow, description: text, interpretation };
  retirePlanCards();
  const node = addMessage('bot', planHtml(currentFlow, text, interpretation));
  const card = node.querySelector('.plan-card');
  if (card) bindPlanCard(card);
  if (subjects.length > 1) offerNextSubject();
  scrollLogToEnd();
}

/** True when the active layer holds at least one visible pixel. */
function activeLayerHasPixels() {
  const project = Pixeliate.project;
  if (!project) return false;
  const frame = project.frames[project.activeFrame];
  const buf = frame && frame.layerPixels && frame.layerPixels[project.activeLayer];
  if (!buf) return false;
  for (let i = 3; i < buf.length; i += 4) if (buf[i] !== 0) return true;
  return false;
}

/** Which animated chain exists for the species of this request ('blob' or null). CPU job, reads a PNG. */
async function chainOf(interpretation) {
  const species = interpretation && interpretation.species;
  if (!species || species === 'absent' || species === 'none') return null;
  try {
    const { promise } = await Pixeliate.runPipelineJob('guide', { species });
    const res = await promise;
    return res.runnable_chain || null;
  } catch (err) {
    return null;
  }
}

function speciesLabel(interpretation) {
  const sp = interpretation && interpretation.species;
  return sp && sp !== 'absent' && sp !== 'none' ? sp : t('proto.creer.this_subject');
}

/** 'auto' = fine-tuned Gemma then rules; the e2e suite pins 'rules' (no model server in tests). */
function interpretEngine() {
  try { return localStorage.getItem('pixeliate.interpEngine') || 'auto'; } catch (e) { return 'auto'; }
}

/**
 * "un rat de glace et une épée de feu" -> ["un rat de glace", "une épée de feu"]. Splits on "et", ",", ";", "+",
 * "puis" only when EVERY part starts with an article or a number, so "une robe bleue et blanche" stays one subject.
 */
const ARTICLE = /^(un|une|des|le|la|les|l'|deux|trois|quatre|cinq|a|an|the|two|three|uno|una|unos|unas|el|los|las)\b/i;
function splitSubjects(text) {
  const parts = text.split(/\s*(?:,|;|\+|\bet\b|\bpuis\b|\band\b|\by\b)\s*/i).map((p) => p.trim()).filter(Boolean);
  if (parts.length < 2 || !parts.every((p) => ARTICLE.test(p))) return [text];
  return parts.slice(0, 6);
}

/** Only the newest plan card owns the ids (#plan-card, #plan-launch…): older ones keep their own handlers. */
function retirePlanCards() {
  document.querySelectorAll('#plan-card').forEach((card) => {
    card.removeAttribute('id');
    card.classList.add('plan-card-old');
    card.querySelectorAll('[id^="plan-"]').forEach((n) => n.removeAttribute('id'));
  });
}

/** After a plan card: one button per subject still waiting, which prepares its own plan. */
function offerNextSubject() {
  const next = state.nextSubjects && state.nextSubjects[0];
  if (!next) return;
  const node = addMessage('bot', `<div class="plan-next"><button type="button" class="ai-btn-secondary plan-next-btn">${esc(t('proto.creer.next_subject', { what: next }))}</button></div>`);
  const btn = node && node.querySelector('.plan-next-btn');
  if (!btn) return;
  btn.addEventListener('click', () => {
    btn.disabled = true;
    const input = $('#creer-input');
    if (!input) return;
    const rest = state.nextSubjects.slice(1);
    input.value = next;
    sendMessage().then(() => {
      state.nextSubjects = rest;
      offerNextSubject();
    });
  });
}

/** The `interpret` job: the fine-tuned Gemma on the CPU (~0.7 s), falling back on the rules engine. */
async function interpretRequest(text) {
  const r = await runJob('interpret', { text, engine: interpretEngine(), stop_after: true });
  const res = r.promise ? await r.promise : r;
  return { kind: res.kind, species: res.species, element: res.element };
}

// ════════════════════════════════════════════════════════════
// JOB QUEUE — one GPU job at a time, CPU jobs in parallel
// ════════════════════════════════════════════════════════════

const jobs = [];
let jobSeq = 0;

function enqueueJob(spec) {
  const id = ++jobSeq;
  const job = {
    id,
    label: spec.label,
    flow: spec.flow,
    steps: spec.steps || [],
    step: '',
    pct: 0,
    status: spec.night ? 'night' : 'wait',
    gpu: !!spec.gpu,
    est: spec.est || 0,
    jobId: null,
    thumb: null,
    run: spec.run,
    night: !!spec.night,
    nightAt: spec.night ? nightDelay() : null,
    pendingAsk: null,
    nightDefaults: [],
    timer: null,
  };
  jobs.push(job);
  renderJobs();
  updateJobsStatus();
  if (spec.night) {
    Pixeliate.showToast(t('proto.jobs.night_scheduled', { hour: NIGHT_HOUR }), 'info');
  } else {
    Pixeliate.showToast(t('proto.jobs.added', { what: job.label }), 'info');
  }
  return job;
}

/** Milliseconds until the next 23:00 local. */
function nightDelay() {
  const now = new Date();
  const target = new Date(now.getFullYear(), now.getMonth(), now.getDate(), NIGHT_HOUR, 0, 0, 0);
  if (target.getTime() <= now.getTime()) target.setDate(target.getDate() + 1);
  return target.getTime() - now.getTime();
}

function activeJob() {
  return jobs.find((j) => j.status === 'run');
}

function tickJobs() {
  const gpuRunning = jobs.some((j) => j.status === 'run' && j.gpu);
  if (!gpuRunning) {
    const nextGpu = jobs.find((j) => j.status === 'wait' && j.gpu);
    if (nextGpu) nextGpu.status = 'run';
  }
  // The CPU jobs never wait for the card.
  jobs.forEach((j) => {
    if (j.status === 'wait' && !j.gpu) j.status = 'run';
  });
  jobs.filter((j) => j.status === 'run').forEach((j) => {
    if (!j.started) startJob(j);
  });
  renderJobs();
  updateJobsStatus();
}

async function startJob(job) {
  job.started = true;
  try {
    await job.run(job);
    job.status = 'done';
    job.pct = 100;
  } catch (err) {
    if (err && err.cancelled) {
      job.status = 'cancel';
    } else {
      job.status = 'error';
      job.error = err && err.message ? err.message : String(err);
      rememberJobError(job.error);
      Pixeliate.showToast(t('proto.jobs.failed', { what: job.label, error: job.error }), 'error');
      Pixeliate.log(`[jobs] ${job.label}: ${job.error}`, 'error');
    }
  }
  // the job is over: it waits for nobody any more
  job.pendingAsk = null;
  sayNightSummary(job);
  renderJobs();
  updateJobsStatus();
}

function updateJobsStatus() {
  const txt = $('#status-jobs-text');
  if (!txt) return;
  const run = activeJob();
  const pending = jobs.filter((j) => j.status === 'wait' || j.status === 'night');
  if (run) {
    const stepIdx = Math.min(run.steps.length - 1, Math.floor((run.pct / 100) * run.steps.length));
    const stepName = run.step || run.steps[stepIdx] || '';
    txt.textContent = t('proto.jobs.running', {
      step: stepName,
      n: stepIdx + 1,
      total: run.steps.length || 1,
      extra: pending.length ? ` +${pending.length}` : '',
    });
  } else if (pending.length) {
    txt.textContent = t('proto.jobs.queued', { n: pending.length });
  } else {
    txt.textContent = t('proto.jobs.idle');
  }
}

function renderJobs() {
  const list = $('#jobs-list');
  if (!list) return;
  if (!jobs.length) {
    list.innerHTML = `<p class="hint">${esc(t('proto.jobs.empty'))}</p>`;
    return;
  }
  list.innerHTML = jobs
    .slice()
    .reverse()
    .map((j) => {
      const status = {
        run: t('proto.jobs.status_run'),
        wait: t('proto.jobs.status_wait'),
        night: t('proto.jobs.status_night'),
        done: t('proto.jobs.status_done'),
        cancel: t('proto.jobs.status_cancel'),
        error: t('proto.jobs.status_error'),
      }[j.status] || j.status;
      const cancellable = j.status === 'run' || j.status === 'wait' || j.status === 'night';
      const stepText = j.status === 'run' && j.step ? ` · ${esc(j.step)}` : '';
      const thumb = j.thumb
        ? `<img class="job-thumb" src="data:image/png;base64,${j.thumb}" alt="${esc(t('proto.partial.preview'))}" />`
        : '';
      const askLine = j.pendingAsk
        ? `<div class="job-ask"><span>${esc(t('proto.ask.waiting'))}</span>
             <button type="button" class="job-ask-link" data-ask-goto="${esc(j.pendingAsk)}">${esc(t('proto.ask.goto'))}</button></div>`
        : '';
      return `<div class="job-row" data-job="${j.id}">
        <div class="job-head"><b>${esc(j.label)}</b><span class="job-meta">${esc(j.gpu ? t('proto.jobs.gpu') : t('proto.jobs.cpu'))}${j.est ? ` · ~${j.est} min` : ''}</span></div>
        ${thumb}
        <div class="job-bar"><i style="width:${Math.round(j.pct)}%"></i></div>
        <div class="job-status">${esc(status)}${stepText}${j.error ? ` — ${esc(j.error)}` : ''}</div>
        ${askLine}
        ${cancellable ? `<button type="button" class="ai-btn-secondary job-cancel" data-cancel="${j.id}">${esc(t('proto.jobs.cancel'))}</button>` : ''}
      </div>`;
    })
    .join('');
  list.querySelectorAll('[data-cancel]').forEach((b) => {
    b.addEventListener('click', () => cancelJob(Number(b.dataset.cancel)));
  });
  list.querySelectorAll('[data-ask-goto]').forEach((b) => {
    b.addEventListener('click', () => gotoAsk(b.dataset.askGoto));
  });
  list.querySelectorAll('.job-thumb').forEach((img) => {
    img.addEventListener('click', () => {
      const src = img.getAttribute('src') || '';
      const b64 = src.split(',')[1] || '';
      if (b64) showBigImage(b64, '');
    });
  });
}

async function cancelJob(id) {
  const job = jobs.find((j) => j.id === id);
  if (!job) return;
  if (job.timer) {
    clearTimeout(job.timer);
    job.timer = null;
  }
  if (job.jobId) await Pixeliate.cancelPipelineJob(job.jobId);
  job.status = 'cancel';
  renderJobs();
  updateJobsStatus();
  Pixeliate.showToast(t('proto.jobs.cancelled', { what: job.label }), 'warn');
}

// ════════════════════════════════════════════════════════════
// The flows — the real jobs
// ════════════════════════════════════════════════════════════

/**
 * Start a flow. `night` puts the first job in the night queue (23:00 local).
 */
function startFlow(flowKey, description, interpretation, night) {
  const flow = FLOWS[flowKey];
  // Standalone: a flow that cannot run says why, in the chat, instead of failing in the queue.
  const block = planBlock(flowKey);
  if (block) {
    const text = block.kind === 'comfy' ? t('proto.standalone.comfy_needed') : t('proto.standalone.no_workflow');
    addMessage('bot', `<p>${esc(text)}</p>`);
    scrollLogToEnd();
    return;
  }
  if (flow.local) {
    // "Variante de couleurs": pure JS, no job at all.
    runVariantJob(description);
    return;
  }
  const steps = jobSteps(flowKey);
  const spec = {
    label: description || t(flow.labelKey),
    flow: flowKey,
    steps,
    gpu: true,
    // four variants cost four times one image
    est: flowKey === 'image' ? flow.minutes * planVariants() : flow.minutes,
    night,
    run: (job) => runFlowJob(job, flowKey, description, interpretation),
  };
  const job = enqueueJob(spec);
  if (night) {
    job.timer = setTimeout(() => {
      job.timer = null;
      job.status = 'wait';
      renderJobs();
      updateJobsStatus();
    }, nightDelay());
  }
}

/**
 * The job of a flow, step by step. A flow whose archetype has no workflow
 * chosen runs the built-in 3D chain, as before; any other runs its workflow
 * through `run_archetype`.
 */
async function runFlowJob(job, flowKey, description, interpretation) {
  if (usesBuiltin(flowKey)) {
    if (flowKey === 'monster') return runMonsterFlow(job, description, interpretation);
    return runCharacterFlow(job, description, interpretation);
  }
  return runArchetypeFlow(job, flowKey, description, interpretation);
}

/** "Monstre animé" — interpret, guide, then blob_monster (as the Creature tab). */
async function runMonsterFlow(job, description, interpretation) {
  const species = interpretation && interpretation.species ? interpretation.species : 'absent';
  const element = interpretation && interpretation.element ? interpretation.element : 'none';

  // 1 — the clay guide (CPU job, reads a PNG).
  job.step = t('proto.stage.guide');
  const guide = await runJob('guide', { species }, {
    onProgress: (p) => { job.step = plainStep(p); job.pct = 10; },
  });
  const guideRes = guide.promise ? await guide.promise : guide;
  const guideB64 = guideRes.guide_png_b64;

  // No animated chain for this body (only the blob has one): paint a still image instead of a wrong blob.
  if (guideRes.runnable_chain !== 'blob') {
    addMessage('bot', `<p>${esc(t('proto.creer.no_chain', { species: speciesLabel(interpretation) }))}</p>`);
    return runArchetypeFlow(job, 'image', description, interpretation);
  }

  // 2 — the silhouette is validated in the chat before the card is used.
  const ok = await askSilhouette(guideB64, 'S');
  if (!ok) return null;

  // 3 — the GPU chain.
  job.step = t('proto.stage.krea');
  const { jobId, promise } = await Pixeliate.runPipelineJob('blob_monster', { element, description, ...(job.night ? { night: true } : {}) }, {
    onProgress: (p) => { job.step = plainStep(p); job.pct = Math.max(15, Math.min(95, Number(p.pct) || 20)); },
    onLog: (p) => { if (p.message) Pixeliate.log(`[${element}] ${p.message}`); },
    ...askHandlers(job),
  });
  job.jobId = jobId;
  const res = await promise;
  job.pct = 96;
  await importClips(res.clips || [], {
    label: description || t(FLOWS.monster.labelKey),
    jobDir: res.out_dir || '',
    kind: 'blob',
  });
  job.pct = 100;
  return res;
}

/** "Personnage 5 vues" — character_views (guide), then character_views (paint). */
async function runCharacterFlow(job, description, interpretation) {
  job.step = t('proto.stage.guide');
  const { jobId, promise } = await Pixeliate.runPipelineJob('character_views', { phase: 'guide', description, ...(job.night ? { night: true } : {}) }, {
    onProgress: (p) => { job.step = plainStep(p); job.pct = Math.max(5, Math.min(45, Number(p.pct) || 10)); },
    ...askHandlers(job),
  });
  job.jobId = jobId;
  const res = await promise;
  const guideB64 = res.guide_png_b64 || res.front_png_b64;

  const ok = await askSilhouette(guideB64, 'S');
  if (!ok) return null;

  job.step = t('proto.stage.paint');
  const paint = await Pixeliate.runPipelineJob('character_views', { phase: 'paint', job_dir: res.job_dir, ...(job.night ? { night: true } : {}) }, {
    onProgress: (p) => { job.step = plainStep(p); job.pct = Math.max(50, Math.min(95, Number(p.pct) || 60)); },
    ...askHandlers(job),
  });
  const painted = await paint.promise;
  await importClips(painted.clips || [], {
    label: description || t(FLOWS.character.labelKey),
    jobDir: res.job_dir || '',
    kind: 'character',
  });
  job.pct = 100;
  return painted;
}

/** The kind a generated layer is marked with (propagation reads it). */
const KIND_OF_ARCHETYPE = { image: 'image', views: 'character', animation: 'anim', creature: 'blob' };

/**
 * A flow whose archetype has a ComfyUI workflow chosen: one `run_archetype`
 * job. The archetype fixes what goes in (a body guide, or the active layer for
 * an animation) and what comes out (its clips, imported as ✨ layers).
 * The Simple mode sends the defaults of the params, Avancé the remembered values.
 */
async function runArchetypeFlow(job, flowKey, description, interpretation) {
  const flow = FLOWS[flowKey];
  const archetype = archetypeOfFlow(flowKey);
  const engine = flowEngine(flowKey);
  if (!engine) throw new Error(t('proto.creer.engine_missing'));
  const params = {
    engine: engine.id,
    description: description || '',
    params: paramValuesFor(engine, currentMode === 'advanced', requestParamValues(description, engine).values),
    seed: Math.floor(Math.random() * 100000),
  };
  // the night run tells the workflow: its questions answer themselves
  if (job.night) params.night = true;
  job.step = t('proto.stage.paint');

  if (archetype === 'animation') {
    const project = Pixeliate.project;
    const frame = project.frames[project.activeFrame];
    const buf = frame && frame.layerPixels && frame.layerPixels[project.activeLayer];
    if (!buf) {
      addMessage('bot', `<p>${esc(t('proto.creer.animate_empty_layer'))}</p>`);
      return null;
    }
    params.png_b64 = frameToBase64(buf);
    params.frames = planFrames();
    job.step = t('proto.stage.anim');
  } else {
    params.body = interpretationBody(interpretation);
    const element = interpretation && interpretation.element;
    if (element && element !== 'none') params.element = element;
  }

  const label = description || t(flow.labelKey);
  // Four variants of an image: one run each (seed + i), merged into one clip as before.
  const count = archetype === 'image' ? planVariants() : 1;
  const strip = openPartialStrip();
  const handlers = {
    onProgress: (p) => { job.step = plainStep(p); job.pct = Math.max(5, Math.min(90, Number(p.pct) || 20)); },
    onPartial: (p) => { addPartial(strip, p); job.thumb = (p && p.png_b64) || job.thumb; renderJobs(); },
    ...askHandlers(job),
  };
  const runs = [];
  for (let i = 0; i < count; i++) {
    const r = await runJob('run_archetype', { ...params, seed: params.seed + i }, handlers);
    job.jobId = r.jobId || null;
    runs.push(r.promise ? await r.promise : r);
    job.pct = Math.round((90 * (i + 1)) / count);
  }
  const res = runs[0];
  job.pct = 96;
  if (count > 1) {
    await importVariants(runs, { label, jobDir: res.out_dir || '', kind: KIND_OF_ARCHETYPE[archetype] });
  } else {
    await importClips(res.clips || [], {
      label,
      jobDir: res.out_dir || '',
      kind: KIND_OF_ARCHETYPE[archetype],
      preview: res.preview_png_b64 || '',
    });
  }
  job.pct = 100;
  closePartialStrip(strip);
  if (archetype === 'animation') sayAnimatedWith(res);
  else sayPaintedWith(res);
  return res;
}

/** The chat says which engine painted, and how long it takes here. */
function sayPaintedWith(res) {
  const eng = engineById(res && res.engine);
  const label = (res && res.engine_label) || (eng ? engineLabel(eng) : '');
  if (!label) return;
  const per = eng ? engineMinutes(eng) : 0;
  const text = per > 0
    ? t('proto.creer.painted_with', { engine: label, time: t('proto.unit.min', { v: Math.max(1, Math.round(per)) }) })
    : t('proto.creer.painted_with_notime', { engine: label });
  addMessage('bot', `<p>${esc(text)}</p>`);
  scrollLogToEnd();
}

/** The chat says which engine animated the layer. */
function sayAnimatedWith(res) {
  const eng = engineById(res && res.engine);
  const label = (res && res.engine_label) || (eng ? engineLabel(eng) : '');
  if (!label) return;
  addMessage('bot', `<p>${esc(t('proto.creer.animated_with', { engine: label }))}</p>`);
  scrollLogToEnd();
}

// ════════════════════════════════════════════════════════════
// PARTIAL RESULTS — the pictures that arrive while the job runs
// ════════════════════════════════════════════════════════════

/** The chat message that holds the strip of thumbnails. */
function openPartialStrip() {
  const node = addMessage('bot', `<div class="partial-strip">
      <div class="partial-head"><span class="partial-count">${esc(t('proto.partial.waiting'))}</span></div>
      <div class="partial-thumbs"></div>
    </div>`);
  return node ? node.querySelector('.partial-strip') : null;
}

/** One more picture in the strip. */
function addPartial(strip, payload) {
  if (!strip || !payload || !payload.png_b64) return;
  const thumbs = strip.querySelector('.partial-thumbs');
  const count = strip.querySelector('.partial-count');
  const img = el('button', 'partial-thumb');
  img.type = 'button';
  img.title = payload.label || t('proto.partial.preview');
  const pic = el('img');
  pic.src = `data:image/png;base64,${payload.png_b64}`;
  pic.alt = payload.label || t('proto.partial.preview');
  img.appendChild(pic);
  img.addEventListener('click', () => showBigImage(payload.png_b64, payload.label || ''));
  thumbs.appendChild(img);
  const total = Number(payload.total) || 0;
  const index = Number(payload.index) || thumbs.children.length;
  if (count) count.textContent = total ? `${index} / ${total}` : String(index);
  scrollLogToEnd();
}

/** The strip is done: it keeps the pictures, it stops waiting. */
function closePartialStrip(strip) {
  if (!strip) return;
  strip.classList.add('is-done');
}

/** A picture, big. */
function showBigImage(pngB64, label) {
  let box = document.getElementById('partial-lightbox');
  if (!box) {
    box = el('div', 'partial-lightbox');
    box.id = 'partial-lightbox';
    document.body.appendChild(box);
    box.addEventListener('click', () => { box.style.display = 'none'; });
  }
  box.innerHTML = `<img src="data:image/png;base64,${pngB64}" alt="${esc(label || t('proto.partial.preview'))}" />`;
  box.style.display = 'flex';
}

/** The body of the request: a species id, or "humanoid". */
function interpretationBody(interpretation) {
  if (!interpretation || interpretation.kind === 'personnage') return 'humanoid';
  if (interpretation.kind === 'monstre') {
    return interpretation.species && interpretation.species !== 'absent' ? interpretation.species : 'monstre';
  }
  return 'objet';      // objects and anything else: a neutral body (the job says so in its note)
}

// ════════════════════════════════════════════════════════════
// THE ASKS — the questions a workflow asks the user
//
// A ComfyUI workflow (standard v2, §3) can pause the graph and ask
// something: the job emits an `ask` event, the chat shows the question
// with the right controls, and the answer goes back to the workflow
// through the CPU job `comfy_answer`.
//
// The same card renders the old hard-coded silhouette question of the
// character / monster flows: both look the same.
// ════════════════════════════════════════════════════════════

/** ask_id → the ask (its card, its timer, its job). */
const asks = new Map();

/** A night run answers itself fast (the node pack clamps the timeout the same way). */
const NIGHT_ASK_TIMEOUT = 5;

/**
 * The question of an ask, in the language of the interface.
 * The workflow may send a plain text or a {en, fr, es} object (as JSON).
 */
function askQuestionText(ask) {
  let q = ask ? ask.question : '';
  if (q && typeof q === 'object') {
    const lang = getLang();
    q = q[lang] || q.en || q.fr || q.es || '';
  } else if (typeof q === 'string') {
    const trimmed = q.trim();
    if (trimmed.startsWith('{')) {
      try {
        const obj = JSON.parse(trimmed);
        if (obj && typeof obj === 'object' && !Array.isArray(obj)) {
          const lang = getLang();
          q = obj[lang] || obj.en || obj.fr || obj.es || q;
        }
      } catch (e) { /* not a JSON question: keep the text */ }
    }
  }
  return String(q || '');
}

/** The options of an ask (a list of strings). */
function askOptions(ask) {
  const list = ask && Array.isArray(ask.options) ? ask.options : [];
  return list.filter((o) => o !== null && o !== undefined).map((o) => String(o));
}

/** The images of an ask (base64 PNGs). */
function askImages(ask) {
  const list = ask && Array.isArray(ask.images_b64) ? ask.images_b64 : [];
  return list.filter((b) => typeof b === 'string' && b.length > 0);
}

/** The label of an answer, in the language of the interface. */
function askAnswerLabel(mode, answer) {
  if (mode === 'confirm') {
    return String(answer) === 'redo' ? t('proto.ask.redo') : t('proto.ask.yes');
  }
  return String(answer === undefined || answer === null ? '' : answer);
}

/** The line written in the card once the question is answered. */
function askAnswerLine(mode, answer) {
  if (mode === 'confirm' && String(answer) === 'redo') return t('proto.ask.redo_reply');
  return t('proto.ask.answered', { answer: askAnswerLabel(mode, answer) });
}

/**
 * Build the card of a question.
 * `opts.onAnswer(answer)` is called when the user answers.
 */
function buildAskCard(ask, opts = {}) {
  const mode = String(ask.mode || 'confirm');
  const card = el('div', `ask-card ask-${mode}`);
  if (ask.ask_id) card.id = `ask-${ask.ask_id}`;

  const q = el('div', 'ask-q');
  q.textContent = askQuestionText(ask);
  card.appendChild(q);

  const images = askImages(ask);
  if (images.length) {
    const box = el('div', `ask-imgs${mode === 'choose' ? ' ask-imgs-grid' : ''}`);
    images.forEach((b64, i) => {
      const btn = el('button', 'ask-img');
      btn.type = 'button';
      btn.dataset.askIndex = String(i);
      const img = el('img');
      img.src = `data:image/png;base64,${b64}`;
      img.alt = t('proto.ask.image_alt');
      btn.appendChild(img);
      // The index of the picture is the answer the workflow gets.
      if (mode === 'choose') btn.appendChild(el('span', 'ask-img-n', String(i)));
      box.appendChild(btn);
    });
    card.appendChild(box);
  }

  const countdown = el('div', 'ask-countdown');
  card.appendChild(countdown);

  const actions = el('div', 'ask-actions');
  card.appendChild(actions);

  const answerLine = el('div', 'ask-answer');
  card.appendChild(answerLine);

  const finish = (answer) => {
    if (opts.onAnswer) opts.onAnswer(String(answer), card);
  };

  if (mode === 'confirm') {
    const yes = el('button', 'ai-btn ask-yes', t('proto.ask.yes'));
    yes.type = 'button';
    yes.dataset.askAnswer = 'yes';
    const redo = el('button', 'ai-btn-secondary ask-redo', t('proto.ask.redo'));
    redo.type = 'button';
    redo.dataset.askAnswer = 'redo';
    yes.addEventListener('click', () => finish('yes'));
    redo.addEventListener('click', () => finish('redo'));
    actions.appendChild(yes);
    actions.appendChild(redo);
    card.querySelectorAll('.ask-img').forEach((btn) => {
      btn.addEventListener('click', () => {
        const img = btn.querySelector('img');
        const b64 = img ? String(img.getAttribute('src') || '').split(',')[1] : '';
        if (b64) showBigImage(b64, '');
      });
    });
  } else if (mode === 'choose') {
    // "multi" in the options: several pictures can be picked.
    const multi = askOptions(ask).some((o) => o.trim().toLowerCase() === 'multi');
    const picked = new Set();
    card.querySelectorAll('.ask-img').forEach((btn) => {
      btn.addEventListener('click', () => {
        const i = Number(btn.dataset.askIndex);
        if (!multi) { finish(String(i)); return; }
        if (picked.has(i)) picked.delete(i); else picked.add(i);
        btn.classList.toggle('is-picked', picked.has(i));
        const v = card.querySelector('.ask-validate');
        if (v) v.disabled = picked.size === 0;
      });
    });
    if (multi) {
      const validate = el('button', 'ai-btn ask-validate', t('proto.ask.validate'));
      validate.type = 'button';
      validate.disabled = true;
      validate.addEventListener('click', () => {
        const list = Array.from(picked).sort((a, b) => a - b);
        if (list.length) finish(list.join(','));
      });
      actions.appendChild(validate);
    }
  } else if (mode === 'text') {
    const input = el('input', 'ask-text');
    input.type = 'text';
    input.placeholder = t('proto.ask.text_placeholder');
    const send = el('button', 'ai-btn ask-send', t('proto.ask.send'));
    send.type = 'button';
    const doSend = () => {
      const value = input.value.trim();
      if (!value) return;
      finish(value);
    };
    send.addEventListener('click', doSend);
    input.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter') { ev.preventDefault(); doSend(); }
    });
    actions.appendChild(input);
    actions.appendChild(send);
  } else {
    askOptions(ask).forEach((opt) => {
      const b = el('button', 'ai-btn-secondary ask-option', opt);
      b.type = 'button';
      b.dataset.askOption = opt;
      b.addEventListener('click', () => finish(opt));
      actions.appendChild(b);
    });
  }

  return card;
}

/** Freeze the card and write the answer in it. */
function markAskAnswered(card, mode, answer) {
  if (!card) return;
  card.querySelectorAll('button, input, textarea, select').forEach((n) => { n.disabled = true; });
  card.classList.add('is-answered');
  const line = card.querySelector('.ask-answer');
  if (line) line.textContent = askAnswerLine(mode, answer);
  const cd = card.querySelector('.ask-countdown');
  if (cd) cd.textContent = '';
}

/** A bot message that holds a node (a card). */
function addChatNode(node) {
  const log = $('#creer-log');
  if (!log) return null;
  const msg = el('div', 'creer-msg creer-msg-bot');
  // a question takes the whole width, so its picture grid can spread out
  if (node.classList && node.classList.contains('ask-card')) msg.classList.add('creer-msg-ask');
  msg.appendChild(node);
  log.appendChild(msg);
  state.messages.push({ who: 'bot', html: '' });
  log.scrollTop = log.scrollHeight;
  return msg;
}

/** The countdown of a question that has a default answer. */
function startAskCountdown(ask, card, job) {
  let secs = Number(ask.timeout_s) || 0;
  if (job && job.night) secs = Math.min(secs, NIGHT_ASK_TIMEOUT);
  if (secs <= 0) return null;
  const box = card.querySelector('.ask-countdown');
  if (!box) return null;
  let left = secs;
  const tick = () => {
    const m = Math.floor(left / 60);
    const s = String(left % 60).padStart(2, '0');
    box.textContent = t('proto.ask.countdown', { time: `${m}:${s}` });
    if (left <= 0) { box.classList.add('is-over'); return; }
    left -= 1;
  };
  tick();
  return setInterval(tick, 1000);
}

/** A workflow asks something: the card appears in the chat. */
function showAsk(job, ask) {
  if (!ask || !ask.ask_id) return null;
  const card = buildAskCard(ask, {
    onAnswer: (answer) => answerAsk(ask.ask_id, answer),
  });
  const node = addChatNode(card);
  const st = {
    id: ask.ask_id,
    mode: String(ask.mode || 'confirm'),
    question: askQuestionText(ask),
    raw: ask,
    card,
    node,
    job: job || null,
    done: false,
    timer: null,
  };
  asks.set(ask.ask_id, st);
  st.timer = startAskCountdown(ask, card, job);
  if (job) {
    job.pendingAsk = ask.ask_id;
    job.step = t('proto.ask.waiting');
  }
  renderJobs();
  updateJobsStatus();
  scrollLogToEnd();
  return st;
}

/** Answer a question: freeze the card, write the answer, tell the workflow. */
async function answerAsk(askId, answer) {
  const st = asks.get(askId);
  if (!st || st.done) return;
  st.done = true;
  if (st.timer) { clearInterval(st.timer); st.timer = null; }
  markAskAnswered(st.card, st.mode, answer);
  if (st.job) {
    st.job.pendingAsk = null;
    renderJobs();
    updateJobsStatus();
  }
  try {
    const r = await runJob('comfy_answer', { ask_id: askId, answer: String(answer) });
    if (r && r.promise) await r.promise;
  } catch (err) {
    const message = err && err.message ? err.message : String(err);
    Pixeliate.showToast(t('proto.ask.answer_failed', { error: message }), 'error');
    Pixeliate.log(`[ask] ${askId}: ${message}`, 'error');
  }
}

/** Nobody answered in time: the default answer is taken. */
function onAskTimeout(job, payload) {
  const id = payload && payload.ask_id;
  const st = asks.get(id);
  const answer = String((payload && payload.answer) !== undefined && payload.answer !== null ? payload.answer : '');
  if (st) {
    st.done = true;
    if (st.timer) { clearInterval(st.timer); st.timer = null; }
    st.card.querySelectorAll('button, input, textarea, select').forEach((n) => { n.disabled = true; });
    st.card.classList.add('is-timeout');
    const line = st.card.querySelector('.ask-answer');
    if (line) line.textContent = t('proto.ask.timeout', { answer: askAnswerLabel(st.mode, answer) });
    const cd = st.card.querySelector('.ask-countdown');
    if (cd) cd.textContent = '';
  }
  if (job) {
    job.pendingAsk = null;
    // A night run gathers them: the summary comes when the job ends.
    if (job.night) {
      if (!job.nightDefaults) job.nightDefaults = [];
      job.nightDefaults.push({
        question: st ? st.question : String((payload && payload.question) || ''),
        answer: askAnswerLabel(st ? st.mode : 'confirm', answer),
      });
    }
  }
  renderJobs();
  updateJobsStatus();
}

/** The questions a night run answered by itself, told in one message. */
function sayNightSummary(job) {
  const list = job && job.nightDefaults ? job.nightDefaults : [];
  if (!list.length) return;
  const items = list
    .map((it) => t('proto.ask.night_item', { question: it.question, answer: it.answer }))
    .join(' · ');
  const text = list.length === 1
    ? t('proto.ask.night_summary_one', { list: items })
    : t('proto.ask.night_summary', { n: list.length, list: items });
  addMessage('bot', `<p>${esc(text)}</p>`);
  scrollLogToEnd();
}

/** Scroll the chat to a question. */
function gotoAsk(askId) {
  const card = document.getElementById(`ask-${askId}`);
  if (!card) return;
  card.scrollIntoView({ behavior: 'smooth', block: 'center' });
  card.classList.add('is-flash');
  setTimeout(() => card.classList.remove('is-flash'), 1800);
}

/** The handlers that show the questions of a job in the chat. */
function askHandlers(job) {
  return {
    onAsk: (ask) => showAsk(job, ask),
    onAskTimeout: (payload) => onAskTimeout(job, payload),
  };
}

/**
 * Show the clay guide in the chat and wait for the answer.
 * The card is the one of the workflow questions: the two look the same.
 * @returns {Promise<boolean>} true when the user says yes
 */
function askSilhouette(guideB64, dir) {
  return new Promise((resolve) => {
    const card = buildAskCard({
      ask_id: `shape-${Date.now()}`,
      mode: 'confirm',
      question: t('proto.creer.shape_question'),
      options: [],
      default: 'yes',
      timeout_s: 0,
      images_b64: guideB64 ? [guideB64] : [],
    }, {
      onAnswer: (answer, node) => {
        markAskAnswered(node, 'confirm', answer);
        if (answer === 'redo') {
          addMessage('bot', `<p>${esc(t('proto.creer.shape_no_reply'))}</p>`);
          scrollLogToEnd();
          resolve(false);
        } else {
          resolve(true);
        }
      },
    });
    card.classList.add('plan-shape');
    // the old attributes of the silhouette question
    const yes = card.querySelector('[data-ask-answer="yes"]');
    const redo = card.querySelector('[data-ask-answer="redo"]');
    if (yes) yes.setAttribute('data-shape', 'yes');
    if (redo) redo.setAttribute('data-shape', 'no');
    const node = addChatNode(card);
    if (!node) { resolve(true); return; }
    scrollLogToEnd();
  });
}

// ════════════════════════════════════════════════════════════
// Importing the results — the real import path
// ════════════════════════════════════════════════════════════

/**
 * Import the clips of a job result into the open sprite: a new "✨" layer,
 * frames and tags, through the existing import path.
 */
async function importClips(clips, { label, jobDir, kind, preview }) {
  const imported = [];
  for (const clip of clips) {
    const name = clip.clip || clip.name || 'sprites';
    try {
      const res = await loadSprites(clip.path, name);
      const info = await Pixeliate.importSpriteSequence({
        width: res.width,
        height: res.height,
        directions: res.directions,
        clipName: name,
        keepUndo: true,
      });
      imported.push({ clip: name, info });
    } catch (err) {
      Pixeliate.showToast(t('proto.jobs.import_failed', { error: err.message }), 'error');
      Pixeliate.log(`[jobs] import ${name}: ${err.message}`, 'error');
    }
  }
  // The preview is only a fallback: the clip already holds the same picture (it was imported twice).
  if (preview && !imported.length) {
    try {
      await importPreview(preview, label);
    } catch (err) {
      Pixeliate.log(`[jobs] preview: ${err.message}`, 'error');
    }
  }
  if (imported.length) {
    markGeneratedLayers(label, jobDir, kind);
    try { Pixeliate.zoomFit(); } catch (e) { /* the view stays as it was */ }
    Pixeliate.showToast(t('proto.jobs.import_done', { count: imported.length }), 'success');
  }
  return imported;
}

/**
 * The variants of one image (several runs): their S frames become ONE clip
 * ("image", one frame per variant), as the image job used to give.
 */
async function importVariants(runs, { label, jobDir, kind }) {
  const frames = [];
  let width = 0;
  let height = 0;
  for (const res of runs) {
    for (const clip of res.clips || []) {
      const loaded = await loadSprites(clip.path, clip.clip || 'image');
      width = loaded.width;
      height = loaded.height;
      (loaded.directions || [])
        .filter((d) => d.dir === 'S')
        .forEach((d) => frames.push(...d.frames));
    }
  }
  if (!frames.length) return [];
  await Pixeliate.importSpriteSequence({
    width,
    height,
    directions: [{ dir: 'S', frames }],
    clipName: 'image',
    keepUndo: true,
  });
  markGeneratedLayers(label, jobDir, kind);
  try { Pixeliate.zoomFit(); } catch (e) { /* the view stays as it was */ }
  Pixeliate.showToast(t('proto.creer.variants_added', { count: frames.length }), 'success');
  return [{ clip: 'image', frames: frames.length }];
}

/** The `load_sprites` job: reads a sprites folder and returns the frames. */
async function loadSprites(path, clipName) {
  const r = await runJob('load_sprites', { path, clip_name: clipName, clip: clipName });
  return r.promise ? await r.promise : r;
}

/** A single image (preview_png_b64) becomes a one-frame layer. */
async function importPreview(pngB64, label) {
  const b64 = pngB64.replace(/^data:image\/png;base64,/, '');
  const img = await decodePng(b64);
  await Pixeliate.importSpriteSequence({
    width: img.width,
    height: img.height,
    directions: [{ dir: 'S', frames: [b64] }],
    clipName: 'image',
    keepUndo: true,
  });
  const layer = Pixeliate.project.layers.find((l) => l.name === 'Sprites image');
  if (layer) layer.name = `${SPARKLE} ${label} · image`;
}

function decodePng(b64) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const blob = new Blob([bytes], { type: 'image/png' });
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve({ width: img.naturalWidth, height: img.naturalHeight });
    img.onerror = () => reject(new Error('PNG illisible'));
    img.src = URL.createObjectURL(blob);
  });
}

// ════════════════════════════════════════════════════════════
// GENERATED LAYERS + PROPAGATION
// ════════════════════════════════════════════════════════════

/** generatedLayers: [{ layerIdx, label, jobDir, kind, masters: [...] }] */
const generatedLayers = [];

function markGeneratedLayers(label, jobDir, kind) {
  const project = Pixeliate.project;
  const fresh = project.layers.filter((l) => l.name.startsWith('Sprites '));
  fresh.forEach((layer) => {
    const layerIdx = project.layers.indexOf(layer);
    const clip = layer.name.replace('Sprites ', '');
    layer.name = `${SPARKLE} ${label} · ${clip}`;
    const masters = [];
    project.tags.forEach((tag) => {
      const parts = tag.name.split(' ');
      const dir = parts[parts.length - 1];
      if (!DIRS.includes(dir)) return;
      if (parts[0] !== clip) return;
      const frame = project.frames[tag.start];
      const original = frame
        ? new Uint8ClampedArray(frame.layerPixels[layerIdx])
        : new Uint8ClampedArray(0);
      masters.push({ tag: tag.name, clip: parts[0], dir, frame: tag.start, original });
    });
    generatedLayers.push({ layerIdx, label, jobDir, kind, masters });
  });
  if (generatedLayers.length) {
    const first = generatedLayers[generatedLayers.length - 1];
    Pixeliate.activeLayer = first.layerIdx;
    Pixeliate.activeFrame = first.masters.length ? first.masters[0].frame : Pixeliate.activeFrame;
  }
  Pixeliate.render();
  Pixeliate.renderLayerList();
  Pixeliate.renderTimeline();
  Pixeliate.updateStatusBar();
  refreshPropagationBar();
}

/** The master frame the user is currently editing (if any). */
function currentMaster() {
  const layerIdx = Pixeliate.activeLayer;
  const gen = generatedLayers.find((g) => g.layerIdx === layerIdx);
  if (!gen) return null;
  const frame = Pixeliate.activeFrame;
  const master = gen.masters.find((m) => m.frame === frame);
  if (!master) return null;
  const project = Pixeliate.project;
  const buf = project.frames[frame]?.layerPixels?.[layerIdx];
  if (!buf) return null;
  let dirty = false;
  for (let i = 0; i < buf.length; i++) {
    if (buf[i] !== master.original[i]) { dirty = true; break; }
  }
  return { gen, master, dirty, buf };
}

function refreshPropagationBar() {
  const bar = $('#propag-bar');
  if (!bar) return;
  const info = currentMaster();
  if (!info || !info.dirty) {
    bar.style.display = 'none';
    return;
  }
  bar.style.display = 'flex';
  const text = $('#propag-text');
  if (text) {
    text.textContent = t('proto.propag.intro', { dir: info.master.dir, clip: info.master.clip });
  }
  const real = info.gen.jobDir ? 'real' : 'copy';
  const bDir = $('#propag-dir');
  const bAll = $('#propag-all');
  if (bDir) {
    bDir.textContent = real === 'real'
      ? t('proto.propag.direction')
      : t('proto.propag.copy_only');
  }
  if (bAll) {
    bAll.textContent = real === 'real'
      ? t('proto.propag.all')
      : t('proto.propag.copy_all');
  }
}

/** The pixels that differ between the edited master and its original. */
function masterDelta(master, buf) {
  const delta = [];
  const o = master.original;
  if (!o || o.length !== buf.length) return delta;
  for (let i = 0; i < buf.length; i += 4) {
    if (buf[i] !== o[i] || buf[i + 1] !== o[i + 1] || buf[i + 2] !== o[i + 2] || buf[i + 3] !== o[i + 3]) {
      delta.push([i, buf[i], buf[i + 1], buf[i + 2], buf[i + 3]]);
    }
  }
  return delta;
}

/** The frames of the generated layer that belong to one direction. */
function framesOfDirection(gen, dir) {
  const project = Pixeliate.project;
  const frames = [];
  gen.masters.forEach((m) => {
    if (m.dir !== dir) return;
    const tag = project.tags.find((tg) => tg.name === m.tag);
    if (!tag) return;
    for (let i = tag.start; i <= tag.end; i++) frames.push(i);
  });
  return frames;
}

/**
 * Propagate the retouch of the master frame.
 *  - a layer that came from a job → the real `propagate_master` job;
 *  - any other layer → a plain copy of the changed pixels on the frames.
 */
async function propagate(scope) {
  const info = currentMaster();
  if (!info) return;
  const { gen, master } = info;
  const project = Pixeliate.project;
  const layerIdx = gen.layerIdx;
  const delta = masterDelta(master, info.buf);
  if (!delta.length) return;

  const direction = scope === 'all' ? 'all' : master.dir;

  if (!gen.jobDir) {
    // "Copie simple": the changed pixels are copied onto the frames of the tag.
    const frames = scope === 'all'
      ? project.frames.map((_, i) => i).filter((i) => project.frames[i].layerPixels[layerIdx])
      : framesOfDirection(gen, master.dir);
    Pixeliate.pushUndoScoped({ layer: layerIdx, frames });
    frames.forEach((i) => applyDelta(project.frames[i].layerPixels[layerIdx], delta));
    master.original = new Uint8ClampedArray(info.buf);
    Pixeliate.render();
    Pixeliate.renderTimeline();
    Pixeliate.renderLayerList();
    refreshPropagationBar();
    renderQuality();
    Pixeliate.showToast(t('proto.propag.copy_done', { dir: direction === 'all' ? t('proto.propag.all_dirs') : direction }), 'success');
    return;
  }

  // The real job: the edited frame goes in, the job gives the frames back.
  const editedB64 = frameToBase64(info.buf);
  Pixeliate.showToast(t('proto.propag.running', { dir: direction }), 'info');
  const { jobId, promise } = await Pixeliate.runPipelineJob('propagate_master', {
    job_dir: gen.jobDir,
    direction,
    clip: 'all',
    edited_png_b64: editedB64,
  }, {
    onProgress: (p) => { Pixeliate.log(`[propag] ${p.message || ''}`); },
  });
  const res = await promise;
  const clips = res.clips || [];
  for (const clip of clips) {
    const name = clip.clip || master.clip;
    const loaded = await loadSprites(clip.path, name);
    await replaceTagFrames(layerIdx, `${name} ${master.dir}`, loaded.directions);
  }
  master.original = new Uint8ClampedArray(project.frames[master.frame].layerPixels[layerIdx]);
  Pixeliate.render();
  Pixeliate.renderTimeline();
  Pixeliate.renderLayerList();
  refreshPropagationBar();
  renderQuality();
  Pixeliate.showToast(t('proto.propag.done_real', { dir: direction }), 'success');
}

/** A layer buffer → PNG base64 at the sprite size. */
function frameToBase64(buf) {
  const w = Pixeliate.canvasW;
  const h = Pixeliate.canvasH;
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  const g = c.getContext('2d');
  const img = g.createImageData(w, h);
  img.data.set(buf);
  g.putImageData(img, 0, 0);
  return c.toDataURL('image/png').split(',')[1];
}

/** Replace the frames of a tag by new ones (same count → in place). */
async function replaceTagFrames(layerIdx, tagName, directions) {
  const project = Pixeliate.project;
  const tag = project.tags.find((tg) => tg.name === tagName);
  if (!tag) return;
  const dir = (directions || []).find((d) => String(d.dir || '').toUpperCase() === masterDirOf(tagName));
  if (!dir) return;
  const old = [];
  for (let i = tag.start; i <= tag.end; i++) old.push(i);
  const decoded = [];
  for (const b64 of dir.frames) {
    const img = await decodeToBuffer(b64);
    decoded.push(img);
  }
  if (decoded.length === old.length) {
    old.forEach((frameIdx, k) => {
      project.frames[frameIdx].layerPixels[layerIdx].set(decoded[k]);
    });
    return;
  }
  // A different number of frames: rebuild the tag.
  project.frames.splice(tag.start, old.length);
  const inserted = decoded.map((buf) => {
    const layerPixels = project.layers.map(() => new Uint8ClampedArray(Pixeliate.canvasW * Pixeliate.canvasH * 4));
    layerPixels[layerIdx].set(buf);
    return { layerPixels, duration: 125 };
  });
  project.frames.splice(tag.start, 0, ...inserted);
  const delta = inserted.length - old.length;
  tag.end = tag.start + inserted.length - 1;
  project.tags.forEach((tg) => {
    if (tg !== tag && tg.start > tag.start) {
      tg.start += delta;
      tg.end += delta;
    }
  });
}

function masterDirOf(tagName) {
  const parts = tagName.split(' ');
  return parts[parts.length - 1];
}

function decodeToBuffer(b64) {
  return new Promise((resolve, reject) => {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const blob = new Blob([bytes], { type: 'image/png' });
    const img = new Image();
    img.onload = () => {
      const c = document.createElement('canvas');
      c.width = img.naturalWidth;
      c.height = img.naturalHeight;
      const g = c.getContext('2d');
      g.imageSmoothingEnabled = false;
      g.drawImage(img, 0, 0);
      const w = Pixeliate.canvasW;
      const h = Pixeliate.canvasH;
      const out = new Uint8ClampedArray(w * h * 4);
      for (let y = 0; y < h; y++) {
        for (let x = 0; x < w; x++) {
          const sx = Math.min(c.width - 1, Math.floor((x * c.width) / w));
          const sy = Math.min(c.height - 1, Math.floor((y * c.height) / h));
          const si = (sy * c.width + sx) * 4;
          const di = (y * w + x) * 4;
          out[di] = g.getImageData(0, 0, c.width, c.height).data[si];
          out[di + 1] = g.getImageData(0, 0, c.width, c.height).data[si + 1];
          out[di + 2] = g.getImageData(0, 0, c.width, c.height).data[si + 2];
          out[di + 3] = g.getImageData(0, 0, c.width, c.height).data[si + 3];
        }
      }
      resolve(out);
    };
    img.onerror = () => reject(new Error('PNG illisible'));
    img.src = URL.createObjectURL(blob);
  });
}

function applyDelta(buf, delta) {
  delta.forEach(([i, r, g, b, a]) => {
    buf[i] = r;
    buf[i + 1] = g;
    buf[i + 2] = b;
    buf[i + 3] = a;
  });
}

// ════════════════════════════════════════════════════════════
// "Variante de couleurs" — pure JS, one undo step
// ════════════════════════════════════════════════════════════

function runVariantJob(description) {
  const project = Pixeliate.project;
  const layerIdx = Pixeliate.activeLayer;
  const layer = project.layers[layerIdx];
  if (!layer) {
    Pixeliate.showToast(t('proto.quality.no_layer'), 'warn');
    return;
  }
  const frames = project.frames.map((_, i) => i);
  Pixeliate.pushUndoScoped({ layer: layerIdx, frames });
  const name = `${SPARKLE} ${layer.name} — ${description || t('proto.flow.variant')}`;
  Pixeliate.addLayer(name);
  const newIdx = project.layers.length - 1;
  project.frames.forEach((frame) => {
    const src = frame.layerPixels[layerIdx];
    const dst = frame.layerPixels[newIdx];
    dst.set(src);
  });
  for (const frame of project.frames) {
    const buf = frame.layerPixels[newIdx];
    for (let i = 0; i < buf.length; i += 4) {
      if (buf[i + 3] === 0) continue;
      const [r, g, b] = rgbToHsl(buf[i], buf[i + 1], buf[i + 2]);
      const [nr, ng, nb] = hslToRgb((r + 150) % 360, g, b);
      buf[i] = nr;
      buf[i + 1] = ng;
      buf[i + 2] = nb;
    }
  }
  layer.visible = false;
  Pixeliate.activeLayer = newIdx;
  Pixeliate.render();
  Pixeliate.renderLayerList();
  Pixeliate.renderTimeline();
  Pixeliate.updateStatusBar();
  Pixeliate.showToast(t('proto.jobs.variant_note'), 'success');
}

function rgbToHsl(r, g, b) {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b);
  let h = 0, s = 0;
  const l = (max + min) / 2;
  const d = max - min;
  if (d) {
    s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    if (max === r) h = ((g - b) / d + (g < b ? 6 : 0)) * 60;
    else if (max === g) h = ((b - r) / d + 2) * 60;
    else h = ((r - g) / d + 4) * 60;
  }
  return [h, s, l];
}

function hslToRgb(h, s, l) {
  const c = (1 - Math.abs(2 * l - 1)) * s;
  const hp = (h % 360) / 60;
  const x = c * (1 - Math.abs((hp % 2) - 1));
  let r = 0, g = 0, b = 0;
  if (hp < 1) [r, g, b] = [c, x, 0];
  else if (hp < 2) [r, g, b] = [x, c, 0];
  else if (hp < 3) [r, g, b] = [0, c, x];
  else if (hp < 4) [r, g, b] = [0, x, c];
  else if (hp < 5) [r, g, b] = [x, 0, c];
  else [r, g, b] = [c, 0, x];
  const m = l - c / 2;
  return [
    Math.round((r + m) * 255),
    Math.round((g + m) * 255),
    Math.round((b + m) * 255),
  ];
}

// ════════════════════════════════════════════════════════════
// QUALITÉ — real measures on the pixels of a whole tag
// ════════════════════════════════════════════════════════════

function layerPixelsOf(frameIdx, layerIdx) {
  const frame = Pixeliate.project.frames[frameIdx];
  return frame ? frame.layerPixels[layerIdx] : null;
}

/** A pixel is isolated when none of the 8 pixels around it carries the same colour. */
function isolatedPixels(buf, w, h) {
  const out = [];
  const key = (i) => (buf[i] << 24) ^ (buf[i + 1] << 16) ^ (buf[i + 2] << 8) ^ buf[i + 3];
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const i = (y * w + x) * 4;
      if (buf[i + 3] === 0) continue;
      const k = key(i);
      let same = false;
      for (let dy = -1; dy <= 1 && !same; dy++) {
        for (let dx = -1; dx <= 1; dx++) {
          if (dx === 0 && dy === 0) continue;
          const nx = x + dx;
          const ny = y + dy;
          if (nx < 0 || ny < 0 || nx >= w || ny >= h) continue;
          if (key((ny * w + nx) * 4) === k) { same = true; break; }
        }
      }
      if (!same) out.push([x, y]);
    }
  }
  return out;
}

function colourSet(buf) {
  const s = new Set();
  for (let i = 0; i < buf.length; i += 4) {
    if (buf[i + 3] > 0) s.add((buf[i] << 16) | (buf[i + 1] << 8) | buf[i + 2]);
  }
  return s;
}

function centroid(buf, w, h) {
  let sx = 0, sy = 0, n = 0;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const i = (y * w + x) * 4;
      if (buf[i + 3] > 0) { sx += x; sy += y; n++; }
    }
  }
  return n ? { x: sx / n, y: sy / n, n } : { x: 0, y: 0, n: 0 };
}

/** Flicker between two frames: pixels that change colour while the sprite does not move. */
function flickerBetween(a, b) {
  let changed = 0;
  let opaque = 0;
  for (let i = 0; i < a.length; i += 4) {
    if (a[i + 3] === 0 || b[i + 3] === 0) continue;
    opaque++;
    if (a[i] !== b[i] || a[i + 1] !== b[i + 1] || a[i + 2] !== b[i + 2]) changed++;
  }
  return { changed, opaque };
}

function qualityScopeFrames() {
  const project = Pixeliate.project;
  const sel = $('#quality-scope');
  const value = sel ? sel.value : 'all';
  if (value === 'all') return project.frames.map((_, i) => i);
  const tag = project.tags[Number(value)];
  if (!tag) return project.frames.map((_, i) => i);
  const out = [];
  for (let i = tag.start; i <= tag.end; i++) out.push(i);
  return out;
}

function renderQualityScopeSelect() {
  const sel = $('#quality-scope');
  if (!sel) return;
  const project = Pixeliate.project;
  const current = sel.value;
  sel.innerHTML = '';
  const all = document.createElement('option');
  all.value = 'all';
  all.textContent = t('proto.quality.scope_all');
  sel.appendChild(all);
  project.tags.forEach((tag, i) => {
    const o = document.createElement('option');
    o.value = String(i);
    o.textContent = `${tag.name} (${tag.end - tag.start + 1} frames)`;
    sel.appendChild(o);
  });
  if (current && sel.querySelector(`option[value="${current}"]`)) {
    sel.value = current;
    return;
  }
  const activeIdx = Pixeliate.activeTagIdx;
  if (activeIdx >= 0 && sel.querySelector(`option[value="${activeIdx}"]`)) {
    sel.value = String(activeIdx);
  } else {
    sel.value = 'all';
  }
}

let qualityResult = null;
let paletteTarget = 32;

function refreshMasterReferences(layerIdx, frames) {
  generatedLayers.forEach((gen) => {
    if (gen.layerIdx !== layerIdx) return;
    gen.masters.forEach((m) => {
      if (!frames.includes(m.frame)) return;
      const buf = layerPixelsOf(m.frame, layerIdx);
      if (buf) m.original = new Uint8ClampedArray(buf);
    });
  });
}

function renderQuality() {
  const body = $('#quality-body');
  if (!body) return;
  renderQualityScopeSelect();
  const project = Pixeliate.project;
  const layerIdx = Pixeliate.activeLayer;
  const layer = project.layers[layerIdx];
  const frames = qualityScopeFrames();
  const w = Pixeliate.canvasW;
  const h = Pixeliate.canvasH;

  if (!layer || !frames.length) {
    body.innerHTML = `<p class="hint">${esc(t('proto.quality.no_layer'))}</p>`;
    qualityResult = null;
    clearQualityOverlay();
    return;
  }

  const perFrame = frames.map((f) => {
    const buf = layerPixelsOf(f, layerIdx);
    return {
      frame: f,
      buf,
      isolated: buf ? isolatedPixels(buf, w, h).length : 0,
      colours: buf ? colourSet(buf).size : 0,
      centroid: buf ? centroid(buf, w, h) : { x: 0, y: 0, n: 0 },
    };
  });

  const unionColours = new Set();
  let totalOpaque = 0;
  perFrame.forEach((f) => {
    if (!f.buf) return;
    colourSet(f.buf).forEach((c) => unionColours.add(c));
    totalOpaque += f.centroid.n;
  });

  const pairs = [];
  let movingPairs = 0;
  let flickerTotal = 0;
  let flickerDenom = 0;
  for (let i = 0; i < perFrame.length - 1; i++) {
    if (!perFrame[i].buf || !perFrame[i + 1].buf) continue;
    const r = flickerBetween(perFrame[i].buf, perFrame[i + 1].buf);
    const ca = perFrame[i].centroid;
    const cb = perFrame[i + 1].centroid;
    const shift = Math.hypot(ca.x - cb.x, ca.y - cb.y);
    const moved = shift >= 1;
    if (moved) movingPairs++;
    else {
      flickerTotal += r.changed;
      flickerDenom += r.opaque;
    }
    if (r.changed > 0) pairs.push({ a: perFrame[i].frame, b: perFrame[i + 1].frame, moved, ...r });
  }
  const flickerPct = flickerDenom ? (flickerTotal / flickerDenom) * 100 : 0;

  const cs = perFrame.filter((f) => f.centroid.n > 0).map((f) => f.centroid);
  let jitter = 0;
  if (cs.length) {
    const mx = cs.reduce((a, c) => a + c.x, 0) / cs.length;
    const my = cs.reduce((a, c) => a + c.y, 0) / cs.length;
    jitter = Math.max(...cs.map((c) => Math.hypot(c.x - mx, c.y - my)));
  }

  const isoTotal = perFrame.reduce((a, f) => a + f.isolated, 0);
  const isoPct = totalOpaque ? (isoTotal / totalOpaque) * 100 : 0;
  const isoVerdict = isoPct > 4
    ? t('proto.quality.verdict_lots')
    : isoPct >= 1
      ? t('proto.quality.verdict_watch')
      : t('proto.quality.verdict_good');

  const worst = perFrame.filter((f) => f.isolated > 0).sort((a, b) => b.isolated - a.isolated).slice(0, 6);
  const worstPairs = pairs.filter((p) => !p.moved).sort((a, b) => b.changed - a.changed).slice(0, 4);

  qualityResult = { perFrame, frames, layerIdx, unionColours, worst, worstPairs };

  let html = `<p class="quality-scope-note">${esc(t('proto.quality.scope_note', {
    layer: layer.name,
    scope: selScopeName(),
    n: frames.length,
  }))}</p>`;

  html += `<div class="quality-metric">
    <div class="qm-name">${esc(t('proto.quality.colours'))}<span class="qm-hint">${esc(t('proto.quality.colours_hint'))}</span></div>
    <div class="qm-value">${unionColours.size}</div>
  </div>`;

  html += `<div class="quality-metric">
    <div class="qm-name">${esc(t('proto.quality.isolated'))}<span class="qm-hint">${esc(t('proto.quality.isolated_hint'))}</span></div>
    <div class="qm-value">${isoTotal}<span class="qm-unit">${esc(t('proto.quality.isolated_pct', { pct: isoPct.toFixed(2) }))}</span></div>
  </div>
  <div class="quality-verdict">${esc(isoVerdict)}</div>`;

  if (worst.length) {
    html += `<div class="quality-list"><div class="ql-title">${esc(t('proto.quality.worst'))}</div>`;
    worst.forEach((f) => {
      html += `<button type="button" class="quality-frame" data-frame="${f.frame}"><span>${esc(t('proto.quality.frame_n', { n: f.frame + 1 }))}</span><b>${f.isolated}</b></button>`;
    });
    html += `</div>`;
  }

  html += `<div class="quality-metric">
    <div class="qm-name">${esc(t('proto.quality.flicker'))}<span class="qm-hint">${esc(t('proto.quality.flicker_hint'))}</span></div>
    <div class="qm-value">${flickerPct.toFixed(2)}%<span class="qm-unit">${flickerTotal} px</span></div>
  </div>
  <div class="quality-verdict">${esc(t('proto.quality.flicker_pairs', { moving: movingPairs, total: Math.max(0, perFrame.length - 1) }))}</div>`;
  if (worstPairs.length) {
    html += `<div class="quality-list"><div class="ql-title">${esc(t('proto.quality.worst_pairs'))}</div>`;
    worstPairs.forEach((p) => {
      html += `<button type="button" class="quality-frame" data-frame="${p.b}"><span>${esc(t('proto.quality.pair_n', { a: p.a + 1, b: p.b + 1 }))}</span><b>${p.changed}</b></button>`;
    });
    html += `</div>`;
  }

  html += `<div class="quality-metric">
    <div class="qm-name">${esc(t('proto.quality.jitter'))}<span class="qm-hint">${esc(t('proto.quality.jitter_hint'))}</span></div>
    <div class="qm-value">${jitter.toFixed(2)}<span class="qm-unit">px</span></div>
  </div>`;

  html += `<div class="quality-fixes">
    <button type="button" class="ai-btn" id="quality-clean">${esc(t('proto.quality.clean_all'))}</button>
    <div class="quality-palette-row">
      <label class="field-label" for="quality-colours">${esc(t('proto.quality.palette_target'))}</label>
      <select id="quality-colours" class="dropdown">
        <option value="16">16</option><option value="24">24</option><option value="32">32</option><option value="48">48</option>
      </select>
      <button type="button" class="ai-btn-secondary" id="quality-palette">${esc(t('proto.quality.palette_all'))}</button>
    </div>
  </div>`;

  body.innerHTML = html;

  body.querySelectorAll('[data-frame]').forEach((b) => {
    b.addEventListener('click', () => {
      const f = Number(b.dataset.frame);
      Pixeliate.activeFrame = f;
      Pixeliate.render();
      Pixeliate.renderTimeline();
      Pixeliate.updateStatusBar();
      drawQualityOverlay();
    });
  });

  const clean = body.querySelector('#quality-clean');
  if (clean) clean.addEventListener('click', cleanWholeAnimation);
  const pal = body.querySelector('#quality-palette');
  if (pal) pal.addEventListener('click', reducePaletteWholeAnimation);
  const coloursSel = body.querySelector('#quality-colours');
  if (coloursSel) {
    coloursSel.value = String(paletteTarget);
    coloursSel.addEventListener('change', () => { paletteTarget = Number(coloursSel.value) || 32; });
  }

  drawQualityOverlay();
}

function selScopeName() {
  const sel = $('#quality-scope');
  if (!sel || sel.value === 'all') return t('proto.quality.scope_all');
  const tag = Pixeliate.project.tags[Number(sel.value)];
  return tag ? tag.name : t('proto.quality.scope_all');
}

function drawQualityOverlay() {
  const canvas = document.getElementById('quality-overlay-canvas');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const toggle = $('#quality-overlay-toggle');
  if (!toggle || !toggle.checked || !qualityResult) return;
  const w = Pixeliate.canvasW;
  const h = Pixeliate.canvasH;
  const buf = layerPixelsOf(Pixeliate.activeFrame, qualityResult.layerIdx);
  if (!buf) return;
  const iso = isolatedPixels(buf, w, h);
  ctx.fillStyle = 'rgba(243, 139, 168, 0.9)';
  iso.forEach(([x, y]) => ctx.fillRect(x, y, 1, 1));
}

function clearQualityOverlay() {
  const canvas = document.getElementById('quality-overlay-canvas');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
}

/** Clean the isolated pixels of every frame of the scope — ONE undo step. */
function cleanWholeAnimation() {
  if (!qualityResult) return;
  const { frames, layerIdx } = qualityResult;
  const w = Pixeliate.canvasW;
  const h = Pixeliate.canvasH;
  Pixeliate.pushUndoScoped({ layer: layerIdx, frames });
  let removed = 0;
  frames.forEach((f) => {
    const buf = layerPixelsOf(f, layerIdx);
    if (!buf) return;
    const iso = isolatedPixels(buf, w, h);
    iso.forEach(([x, y]) => {
      const i = (y * w + x) * 4;
      const counts = new Map();
      for (let dy = -1; dy <= 1; dy++) {
        for (let dx = -1; dx <= 1; dx++) {
          if (dx === 0 && dy === 0) continue;
          const nx = x + dx;
          const ny = y + dy;
          if (nx < 0 || ny < 0 || nx >= w || ny >= h) continue;
          const j = (ny * w + nx) * 4;
          if (buf[j + 3] === 0) continue;
          const k = (buf[j] << 16) | (buf[j + 1] << 8) | buf[j + 2];
          counts.set(k, (counts.get(k) || 0) + 1);
        }
      }
      if (!counts.size) {
        buf[i + 3] = 0;
      } else {
        let best = null;
        let bestN = -1;
        counts.forEach((n, k) => { if (n > bestN) { bestN = n; best = k; } });
        buf[i] = (best >> 16) & 255;
        buf[i + 1] = (best >> 8) & 255;
        buf[i + 2] = best & 255;
        buf[i + 3] = 255;
      }
      removed++;
    });
  });
  Pixeliate.render();
  Pixeliate.renderTimeline();
  refreshMasterReferences(layerIdx, frames);
  renderQuality();
  refreshPropagationBar();
  Pixeliate.showToast(t('proto.quality.cleaned', { n: removed }), 'success');
}

/** Median-cut palette reduction over the scope, applied to every frame. */
function reducePaletteWholeAnimation() {
  if (!qualityResult) return;
  const target = paletteTarget;
  const { frames, layerIdx } = qualityResult;
  const colours = [...qualityResult.unionColours];
  if (colours.length <= target) {
    Pixeliate.showToast(t('proto.quality.palette_nothing', { n: colours.length }), 'info');
    return;
  }
  const palette = medianCut(colours, target);
  Pixeliate.pushUndoScoped({ layer: layerIdx, frames });
  frames.forEach((f) => {
    const buf = layerPixelsOf(f, layerIdx);
    if (!buf) return;
    for (let i = 0; i < buf.length; i += 4) {
      if (buf[i + 3] === 0) continue;
      let best = palette[0];
      let bestD = Infinity;
      for (const c of palette) {
        const dr = buf[i] - ((c >> 16) & 255);
        const dg = buf[i + 1] - ((c >> 8) & 255);
        const db = buf[i + 2] - (c & 255);
        const d = dr * dr + dg * dg + db * db;
        if (d < bestD) { bestD = d; best = c; }
      }
      buf[i] = (best >> 16) & 255;
      buf[i + 1] = (best >> 8) & 255;
      buf[i + 2] = best & 255;
    }
  });
  Pixeliate.render();
  Pixeliate.renderTimeline();
  refreshMasterReferences(layerIdx, frames);
  renderQuality();
  refreshPropagationBar();
  Pixeliate.showToast(t('proto.quality.palette_done', { n: target }), 'success');
}

function medianCut(colours, target) {
  let boxes = [colours.map((c) => [((c >> 16) & 255), ((c >> 8) & 255), c & 255])];
  while (boxes.length < target) {
    let idx = -1;
    let bestRange = -1;
    boxes.forEach((box, i) => {
      if (box.length < 2) return;
      for (let ch = 0; ch < 3; ch++) {
        const vals = box.map((p) => p[ch]);
        const range = Math.max(...vals) - Math.min(...vals);
        if (range > bestRange) { bestRange = range; idx = i; }
      }
    });
    if (idx < 0 || bestRange <= 0) break;
    const box = boxes[idx];
    let bestCh = 0;
    let boxRange = -1;
    for (let ch = 0; ch < 3; ch++) {
      const vals = box.map((p) => p[ch]);
      const range = Math.max(...vals) - Math.min(...vals);
      if (range > boxRange) { boxRange = range; bestCh = ch; }
    }
    box.sort((a, b) => a[bestCh] - b[bestCh]);
    const mid = box.length >> 1;
    boxes.splice(idx, 1, box.slice(0, mid), box.slice(mid));
  }
  return boxes.map((box) => {
    let r = 0, g = 0, b = 0;
    box.forEach((p) => { r += p[0]; g += p[1]; b += p[2]; });
    const n = box.length || 1;
    return ((Math.round(r / n) << 16) | (Math.round(g / n) << 8) | Math.round(b / n));
  });
}

// ════════════════════════════════════════════════════════════
// FIRST LAUNCH — "Analyse de ta machine"
// ════════════════════════════════════════════════════════════

const TIERS = [
  {
    id: 'high', labelKey: 'proto.tier.high', icon: '🎬', rec: false,
    lines: ['proto.tier.high.l1', 'proto.tier.high.l2', 'proto.tier.high.l3'],
    req: 'proto.tier.high.req',
  },
  {
    id: 'full', labelKey: 'proto.tier.full', icon: '✨', rec: true,
    lines: ['proto.tier.full.l1', 'proto.tier.full.l2'],
    req: 'proto.tier.full.req',
  },
  {
    id: 'light', labelKey: 'proto.tier.light', icon: '🖼️', rec: false,
    lines: ['proto.tier.light.l1', 'proto.tier.light.l2'],
    req: 'proto.tier.light.req',
  },
  {
    id: 'none', labelKey: 'proto.tier.none', icon: '✏️', rec: false,
    lines: ['proto.tier.none.l1', 'proto.tier.none.l2'],
    req: 'proto.tier.none.req',
  },
];

let machineProfile = null;
let selectedTier = 'full';

function currentTier() {
  try {
    const stored = localStorage.getItem(TIER_KEY);
    if (stored && TIERS.some((tier) => tier.id === stored)) return stored;
  } catch (e) { /* private mode */ }
  return machineProfile && machineProfile.tier ? machineProfile.tier : 'full';
}

function saveTier(tier) {
  selectedTier = tier;
  try { localStorage.setItem(TIER_KEY, tier); } catch (e) { /* private mode */ }
}

function renderMachineModal(profile) {
  const hw = $('#machine-hw');
  if (hw) {
    const gpu = profile && profile.gpu
      ? `${profile.gpu.name}${profile.gpu.vram_gb ? ` · ${profile.gpu.vram_gb} Go` : ''}`
      : t('proto.machine.no_gpu');
    const ram = profile && profile.ram_gb ? `${profile.ram_gb} Go` : '—';
    const cpu = profile && profile.cpu
      ? `${profile.cpu.name}${profile.cpu.cores ? ` · ${profile.cpu.cores} cœurs` : ''}`
      : '—';
    const disk = profile && profile.disk_free_gb ? `${profile.disk_free_gb} Go libres` : '—';
    hw.innerHTML = [
      ['proto.machine.gpu', gpu],
      ['proto.machine.ram', ram],
      ['proto.machine.cpu', cpu],
      ['proto.machine.disk', disk],
    ]
      .map(([k, v]) => `<div class="machine-cell"><span>${esc(t(k))}</span><b>${esc(v)}</b></div>`)
      .join('');
  }
  const measured = $('#machine-measured');
  if (measured) {
    const reasons = profile && profile.reasons && profile.reasons.length
      ? `<ul>${profile.reasons.map((r) => `<li>${esc(r)}</li>`).join('')}</ul>`
      : '';
    measured.innerHTML = `<b>${esc(t('proto.machine.measured_title'))}</b> ${esc(t('proto.machine.measured'))}${reasons}`;
  }
  const tiers = $('#machine-tiers');
  if (tiers) {
    const recommended = profile && profile.tier ? profile.tier : 'full';
    tiers.innerHTML = TIERS.map((tier) => `
      <div class="machine-tier${tier.rec ? ' is-rec' : ''}${tier.id === recommended ? ' is-rec' : ''}" data-tier="${tier.id}">
        ${tier.rec ? `<span class="machine-rec">${esc(t('proto.tier.rec'))}</span>` : ''}
        <div class="machine-tier-title"><span aria-hidden="true">${tier.icon}</span> ${esc(t(tier.labelKey))}</div>
        <ul>${tier.lines.map((l) => `<li>${esc(t(l))}</li>`).join('')}</ul>
        <div class="machine-tier-req">${esc(t(tier.req))}</div>
      </div>`).join('');
    tiers.querySelectorAll('[data-tier]').forEach((n) => {
      n.addEventListener('click', () => {
        tiers.querySelectorAll('[data-tier]').forEach((x) => x.classList.remove('is-on'));
        n.classList.add('is-on');
        selectedTier = n.dataset.tier;
      });
    });
    const rec = tiers.querySelector(`[data-tier="${recommended}"]`) || tiers.querySelector('[data-tier="full"]');
    if (rec) {
      rec.classList.add('is-on');
      selectedTier = rec.dataset.tier;
    }
  }
}

function openMachineModal() {
  const modal = $('#machine-modal');
  if (!modal) return;
  renderMachineModal(machineProfile);
  modal.style.display = 'flex';
  // The CPU probe fills the modal in.
  probeMachine();
}

async function probeMachine() {
  const measured = $('#machine-measured');
  try {
    const { promise } = await Pixeliate.runPipelineJob('hardware_probe', {});
    const res = await promise;
    machineProfile = res;
    renderMachineModal(res);
    const rec = $('#machine-tiers')?.querySelector(`[data-tier="${res.tier}"]`);
    if (rec) selectedTier = res.tier;
  } catch (err) {
    if (measured) {
      measured.innerHTML = `<b>${esc(t('proto.machine.measured_title'))}</b> ${esc(t('proto.machine.probe_failed', { error: err.message }))}`;
    }
  }
}

function closeMachineModal() {
  const modal = $('#machine-modal');
  if (modal) modal.style.display = 'none';
  try { localStorage.setItem(FIRST_RUN_KEY, '1'); } catch (e) { /* private mode */ }
}

// ════════════════════════════════════════════════════════════
// INSTALL REPORT — « Partager un rapport d'installation » (W27)
// Nothing is sent: the job builds the report, the dialog shows it in full, and the user posts it on GitHub.
// ════════════════════════════════════════════════════════════

/**
 * The only address a report may open: the prefilled issue form of this repository. Anything else is refused
 * (see openReportOnGithub), whatever the job answered.
 */
const REPORT_URL_PREFIX = 'https://github.com/Chamawix/pixeliate/';
const RECENT_ERRORS_MAX = 5;
/** The last failed job messages of this session, sent with a report (the job removes paths and user names). */
const recentJobErrors = [];
const REPORT_OUTCOMES = [
  { value: 'It works', key: 'proto.report.outcome_works' },
  { value: 'It partly works', key: 'proto.report.outcome_partly' },
  { value: 'It does not work', key: 'proto.report.outcome_not' },
];
/** The report on screen: its text and its issue URL (from the job), the answer in flight, the note's timer. */
const installReport = { text: '', url: '', seq: 0, inflight: null, timer: null, opener: null };

function rememberJobError(message) {
  if (!message) return;
  recentJobErrors.push(String(message));
  while (recentJobErrors.length > RECENT_ERRORS_MAX) recentJobErrors.shift();
}

function reportModal() { return $('#report-modal'); }

function reportIsOpen() {
  const modal = reportModal();
  return !!modal && modal.style.display !== 'none';
}

function isReportUrl(url) {
  // Refused unless it is a link of the repository: the app never opens another address for a report.
  return typeof url === 'string' && url.startsWith(REPORT_URL_PREFIX);
}

function setReportStatus(message, isError = false) {
  const node = $('#report-status');
  if (!node) return;
  node.textContent = message || '';
  node.className = `hint report-status${isError && message ? ' is-error' : ''}`;
}

function renderReportOutcome(value = '') {
  const sel = $('#report-outcome');
  if (!sel) return;
  sel.innerHTML = [`<option value="">${esc(t('proto.report.outcome_choose'))}</option>`]
    .concat(REPORT_OUTCOMES.map((o) => `<option value="${esc(o.value)}">${esc(t(o.key))}</option>`))
    .join('');
  sel.value = value;
}

/** The app version, for the report (empty when the shell does not answer). */
async function reportAppVersion() {
  try {
    const { getVersion } = await import('@tauri-apps/api/app');
    return await getVersion();
  } catch (e) {
    return '';
  }
}

/**
 * Builds the report through the job (the same text for the same choices, so the format lives in one place).
 * Only the newest answer is shown: an older one that arrives late is dropped.
 */
function refreshReport() {
  const seq = ++installReport.seq;
  const outcome = $('#report-outcome') ? $('#report-outcome').value : '';
  const note = $('#report-note') ? $('#report-note').value : '';
  setReportStatus(t('proto.report.building'));
  installReport.inflight = (async () => {
    let res;
    try {
      res = await jobResult('install_report', {
        app_version: await reportAppVersion(),
        errors: recentJobErrors.slice(),
        outcome,
        note,
      });
    } catch (err) {
      if (seq !== installReport.seq) return;
      installReport.text = '';
      installReport.url = '';
      const text = $('#report-text');
      if (text) text.value = '';
      setReportStatus(t('proto.report.failed', { error: (err && err.message) || String(err) }), true);
      Pixeliate.log(`[report] ${(err && err.message) || err}`, 'error');
      return;
    }
    if (seq !== installReport.seq) return;
    installReport.text = (res && res.report) || '';
    installReport.url = (res && res.url) || '';
    const text = $('#report-text');
    if (text) text.value = installReport.text;
    setReportStatus('');
  })();
  return installReport.inflight;
}

function openReportDialog() {
  const modal = reportModal();
  if (!modal) return;
  installReport.opener = document.activeElement;
  renderReportOutcome('');
  const note = $('#report-note');
  if (note) note.value = '';
  const text = $('#report-text');
  if (text) text.value = '';
  installReport.text = '';
  installReport.url = '';
  modal.style.display = 'flex';
  refreshReport();
  const first = $('#report-outcome');
  if (first) first.focus();          // focus goes into the dialog
}

function closeReportDialog() {
  const modal = reportModal();
  if (modal) modal.style.display = 'none';
  clearTimeout(installReport.timer);
  installReport.seq += 1;            // a report still being built is dropped
  const back = installReport.opener;
  installReport.opener = null;
  if (back && typeof back.focus === 'function' && document.contains(back)) back.focus();
}

/** Copy the text on screen (the clipboard API, else a selection and execCommand). */
function copyReport(btn) {
  const text = installReport.text;
  if (!text) return;
  const done = () => {
    if (!btn) return;
    const old = btn.textContent;
    btn.textContent = t('proto.report.copied');
    setTimeout(() => { btn.textContent = old; }, 1500);
  };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done, () => {});
    return;
  }
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    ta.remove();
    done();
  } catch (e) { /* the clipboard is not available: the report stays on screen to select by hand */ }
}

/** Opens the prefilled issue form in the browser (tauri-plugin-shell, shell:allow-open). Other links are refused. */
async function openReportOnGithub() {
  if (!$('#report-outcome').value) {
    setReportStatus(t('proto.report.need_outcome'), true);
    return;
  }
  if (installReport.inflight) await installReport.inflight;   // the URL must match the outcome on screen
  const url = installReport.url;
  if (!isReportUrl(url)) {
    setReportStatus(t('proto.report.refused'), true);
    Pixeliate.log('[report] link refused: not a link of the Pixeliate repository', 'error');
    return;
  }
  try {
    if (fakeOpener) {
      await fakeOpener(url);
    } else {
      const { invoke } = await import('@tauri-apps/api/core');
      await invoke('plugin:shell|open', { path: url });
    }
    setReportStatus('');
  } catch (err) {
    setReportStatus(t('proto.report.open_failed', { error: (err && err.message) || String(err) }), true);
  }
}

// ════════════════════════════════════════════════════════════
// PREFERENCES
// ════════════════════════════════════════════════════════════

const PREFS_TABS = [
  { id: 'general', labelKey: 'proto.prefs.general' },
  { id: 'machine', labelKey: 'proto.prefs.machine' },
  { id: 'creations', labelKey: 'proto.prefs.creations' },
  { id: 'web', labelKey: 'proto.prefs.web' },
  { id: 'export', labelKey: 'proto.prefs.export' },
];

/** The names and hints of the archetype cards of "Mes créations". */
const ARCHETYPE_KEYS = {
  image: { name: 'proto.archetype.image.name', hint: 'proto.archetype.image.hint' },
  views: { name: 'proto.archetype.views.name', hint: 'proto.archetype.views.hint' },
  animation: { name: 'proto.archetype.animation.name', hint: 'proto.archetype.animation.hint' },
  creature: { name: 'proto.archetype.creature.name', hint: 'proto.archetype.creature.hint' },
};

/**
 * One card per archetype (Mes créations): one select, the workflow that fills
 * it (its engines only), its status beside it, and the questions line when the
 * backend says the workflow asks some.
 */
function archetypeCardHtml(archetype) {
  const keys = ARCHETYPE_KEYS[archetype];
  const chosenId = engineIdOf(archetype);
  const eng = engineById(chosenId);
  const builtin = BUILTIN_ARCHETYPES.has(archetype) && !chosenId && researchOn();
  const d = builtin ? describeBuiltin(FLOW_OF_ARCHETYPE[archetype]) : (eng ? describeReal(eng) : null);
  // Without the research tree and with no workflow for this type: the built-in chain is not offered; one line says so.
  const noWorkflow = BUILTIN_ARCHETYPES.has(archetype) && !chosenId && !researchOn();
  // "Ce workflow pose des questions" comes from the backend's `asks` field, and only from it.
  const asks = eng && typeof eng.asks === 'boolean'
    ? `<div class="creation-asks">${esc(t('proto.engines.asks_line', {
      answer: eng.asks ? t('proto.engines.asks_yes') : t('proto.engines.asks_no'),
    }))}</div>`
    : '';
  // data-creation keeps the flow key of the Créer list (image, character, monster, animate) for older selectors
  return `<div class="creation-card" data-archetype="${archetype}" data-creation="${FLOW_OF_ARCHETYPE[archetype]}">
      <div class="creation-head">
        <b>${esc(t(keys.name))}</b>
        <small>${esc(t(keys.hint))}</small>
      </div>
      <div class="creation-pick">
        <select class="dropdown flow-engine-select" data-archetype="${archetype}">${archetypeOptions(archetype)}</select>
        ${d ? `<span class="flow-status ${descStateClass(d)}">${esc(d.statusText)}</span>` : ''}
        ${eng && missingDepCount(eng)
          ? `<button type="button" class="ai-btn-secondary flow-prepare" data-prepare="${esc(eng.id)}">${esc(t('proto.prep.button'))}</button>`
          : ''}
        ${d && d.note ? noteLineHtml(d.note) : ''}
      </div>
      ${noWorkflow ? noWorkflowLineHtml(archetype) : ''}
      ${asks}
    </div>`;
}

// ════════════════════════════════════════════════════════════
// RETOUCH (archetype « retouch ») — the editor's AI buttons
// ════════════════════════════════════════════════════════════

/** The workflow chosen for a retouch tool (the default when none is chosen). */
function retouchEngineId(tool) {
  return (registry.retouch && registry.retouch[tool]) || DEFAULT_RETOUCH_ENGINE[tool] || null;
}

/** The retouch workflows of one tool, in the order the registry gave them. */
function retouchEnginesFor(tool) {
  return registry.engines.filter((e) => e.archetype === RETOUCH_ARCHETYPE && e.tool === tool);
}

/** Choose the retouch workflow of a tool, and save it. */
async function setRetouchEngine(tool, engineId) {
  if (!RETOUCH_TOOLS.includes(tool)) return;
  registry.retouch = { ...(registry.retouch || {}), [tool]: engineId || DEFAULT_RETOUCH_ENGINE[tool] };
  await saveFlows();
  refreshEngineViews();
}

/** The card of the retouch archetype (Mes créations): one select per tool, its status beside it. */
function retouchCardHtml() {
  const rows = RETOUCH_TOOLS.map((tool) => {
    const chosen = retouchEngineId(tool);
    const list = retouchEnginesFor(tool);
    const options = list.length
      ? list.map((e) => `<option value="${esc(e.id)}"${e.id === chosen ? ' selected' : ''}>${esc(engineLabel(e))}</option>`).join('')
      : `<option value="" disabled>${esc(t('proto.engines.list_unavailable'))}</option>`;
    const eng = engineById(chosen);
    return `<div class="retouch-row">
        <span class="retouch-tool">${esc(t(RETOUCH_TOOL_KEYS[tool]))}</span>
        <select class="dropdown retouch-tool-select" data-tool="${tool}" aria-label="${esc(t(RETOUCH_TOOL_KEYS[tool]))}">${options}</select>
        ${eng ? `<span class="flow-status ${descStateClass(describeReal(eng))}">${esc(engineStatusText(eng))}</span>` : ''}
      </div>`;
  }).join('');
  return `<div class="creation-card" data-archetype="${RETOUCH_ARCHETYPE}">
      <div class="creation-head">
        <b>${esc(t('proto.archetype.retouch.name'))}</b>
        <small>${esc(t('proto.archetype.retouch.hint'))}</small>
      </div>
      ${rows}
    </div>`;
}

/**
 * The editor's AI tools (inpaint, upscale, remove_background): one job of the queue, which runs the retouch
 * workflow of the tool through run_archetype. Resolves with the result ({png_b64, width, height, ...}); main.js
 * pastes it into a new layer. The e2e fakes answer the same job (creerRunJob).
 */
function runRetouch(tool, payload = {}) {
  if (!RETOUCH_TOOLS.includes(tool)) return Promise.reject(new Error(`outil de retouche inconnu : ${tool}`));
  return new Promise((resolve, reject) => {
    const engine = retouchEngineId(tool);
    const params = {
      engine,
      png_b64: payload.png_b64,
      ...(payload.mask_b64 ? { mask_b64: payload.mask_b64 } : {}),
      ...(payload.prompt ? { description: payload.prompt } : {}),
      ...(payload.params ? { params: payload.params } : {}),
    };
    enqueueJob({
      label: t('proto.retouch.job', { tool: t(RETOUCH_TOOL_KEYS[tool]) }),
      flow: 'retouch',
      steps: [t('proto.retouch.step')],
      gpu: true,
      est: tool === 'inpaint' ? 1 : 0,
      run: async (job) => {
        try {
          const started = await creerRunJob('run_archetype', params, {
            onProgress: (p) => {
              if (p && p.message) job.step = p.message;
              if (p && typeof p.pct === 'number') job.pct = p.pct;
              renderJobs();
              updateJobsStatus();
            },
          });
          let res = started;
          if (started && isPromise(started.promise)) {
            job.jobId = started.jobId;
            res = await started.promise;
          }
          if (!res || res.status !== 'ok' || !res.png_b64) {
            throw new Error((res && res.message) || t('proto.retouch.no_picture'));
          }
          resolve({ ...res, tool, engine });
        } catch (err) {
          reject(err);
          throw err;                                 // the queue shows the job as failed (or cancelled)
        }
      },
    });
  });
}
Pixeliate.retouch = runRetouch;

let prefsTab = 'general';
let gpuLimitPct = null;
let helpOpen = false;

function openPrefs(tab) {
  prefsTab = tab || prefsTab;
  const modal = $('#prefs-modal');
  if (!modal) return;
  modal.style.display = 'flex';
  renderPrefs();
  readGpuLimit();
  loadRegistry(false);
}

function closePrefs() {
  const modal = $('#prefs-modal');
  if (modal) modal.style.display = 'none';
}

async function readGpuLimit() {
  try {
    const { invoke } = await import('@tauri-apps/api/core');
    const res = await invoke('get_gpu_limit');
    if (res && typeof res.gpu_limit_pct === 'number') {
      gpuLimitPct = res.gpu_limit_pct;
      const node = $('#prefs-gpu-value');
      if (node) node.textContent = `${gpuLimitPct} %`;
    }
  } catch (e) {
    const node = $('#prefs-gpu-value');
    if (node && gpuLimitPct === null) node.textContent = '—';
  }
}

async function writeGpuLimit(pct) {
  try {
    const { invoke } = await import('@tauri-apps/api/core');
    const res = await invoke('set_gpu_limit', { pct });
    gpuLimitPct = res && typeof res.gpu_limit_pct === 'number' ? res.gpu_limit_pct : pct;
  } catch (e) {
    gpuLimitPct = pct;
  }
  const node = $('#prefs-gpu-value');
  if (node) node.textContent = `${gpuLimitPct} %`;
}

/** The path of the templates that come with Pixeliate (the starting point). */
function templatesPath() {
  return registry.templatesPath || 'src-tauri/jobs/workflows/templates';
}

/** The small help panel of the preferences: the three rules of the standard. */
function helpPanelHtml() {
  return `<div class="help-panel">
    <b>${esc(t('proto.engines.help_title'))}</b>
    <ol class="help-rules">
      <li><b>${esc(t('proto.engines.rule_titles'))}</b><span>${esc(t('proto.engines.rule_titles_hint'))}</span></li>
      <li><b>${esc(t('proto.engines.rule_export'))}</b><span>${esc(t('proto.engines.rule_export_hint'))}</span></li>
      <li><b>${esc(t('proto.engines.rule_background'))}</b><span>${esc(t('proto.engines.rule_background_hint'))}</span></li>
    </ol>
    <div class="help-path">
      <span class="help-path-label">${esc(t('proto.engines.help_templates'))}</span>
      <code class="help-path-value" id="prefs-help-path">${esc(templatesPath())}</code>
      <button type="button" class="ai-btn-secondary" id="prefs-help-copy">${esc(t('proto.engines.help_copy'))}</button>
    </div>
  </div>`;
}

/** Copy the templates path to the clipboard. */
function copyTemplatesPath(btn) {
  const path = templatesPath();
  const done = () => {
    if (!btn) return;
    const old = btn.textContent;
    btn.textContent = t('proto.engines.help_copied');
    setTimeout(() => { btn.textContent = old; }, 1500);
  };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(path).then(done, () => {});
    return;
  }
  try {
    const ta = document.createElement('textarea');
    ta.value = path;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    ta.remove();
    done();
  } catch (e) { /* the clipboard is not available: the path stays visible */ }
}

/** The ComfyUI folder card (Mes créations): shown while ComfyUI is not found on this machine. */
function comfyCardHtml() {
  if (comfyState() !== false) return '';
  const err = registry.comfyError ? `<div class="comfy-error" role="alert">${esc(registry.comfyError)}</div>` : '';
  return `<div class="creation-card comfy-card">
      <div class="creation-head"><b>${esc(t('proto.standalone.comfy_missing'))}</b></div>
      <div class="comfy-row">
        <input type="text" class="comfy-input" id="comfy-root-input" value="${esc(registry.comfyDraft)}"
          placeholder="${esc(t('proto.standalone.comfy_folder_hint'))}"
          aria-label="${esc(t('proto.standalone.comfy_folder'))}">
        <button type="button" class="ai-btn-secondary" id="comfy-root-check">${esc(t('proto.standalone.comfy_check'))}</button>
      </div>
      ${err}
    </div>`;
}

/** comfy_set_root with the typed folder: found -> the card goes; a wrong folder keeps the card and says why. */
async function checkComfyRoot() {
  const input = $('#comfy-root-input');
  const path = (input ? input.value : registry.comfyDraft).trim();
  registry.comfyDraft = path;
  if (!path) {
    registry.comfyError = t('proto.standalone.comfy_empty');
  } else {
    try {
      const res = await jobResult('comfy_set_root', { path });
      const found = (res && res.comfy) || null;
      registry.caps = { ...(registry.caps || normaliseCaps({})), comfy: found };
      registry.comfyError = '';
      registry.comfyDraft = '';
      Pixeliate.showToast(t('proto.standalone.comfy_ok', { root: found ? found.root : path }), 'success');
    } catch (err) {
      registry.comfyError = (err && err.message) || String(err);
      Pixeliate.log(`[engines] comfy_set_root: ${registry.comfyError}`, 'error');
    }
  }
  renderFlowSelect();
  renderAdvanced();
  renderPrefs();
  if (state.plan) renderPlanCard();
}

function renderPrefs() {
  const tabs = $('#prefs-tabs');
  const body = $('#prefs-body');
  if (!tabs || !body) return;
  tabs.innerHTML = PREFS_TABS.map(
    (tab) => `<button type="button" class="prefs-tab${tab.id === prefsTab ? ' is-on' : ''}" data-tab="${tab.id}">${esc(t(tab.labelKey))}</button>`,
  ).join('');
  tabs.querySelectorAll('[data-tab]').forEach((b) => {
    b.addEventListener('click', () => {
      prefsTab = b.dataset.tab;
      renderPrefs();
    });
  });

  if (prefsTab === 'general') {
    body.innerHTML = `
      <div class="prefs-row"><div><b>${esc(t('proto.prefs.lang'))}</b><small>${esc(t('proto.prefs.lang_hint'))}</small></div>
        <div class="seg" id="prefs-lang">
          <button type="button" class="seg-btn${getLang() === 'en' ? ' active' : ''}" data-lang="en">English</button>
          <button type="button" class="seg-btn${getLang() === 'fr' ? ' active' : ''}" data-lang="fr">Français</button>
          <button type="button" class="seg-btn${getLang() === 'es' ? ' active' : ''}" data-lang="es">Español</button>
        </div></div>
      <div class="prefs-row"><div><b>${esc(t('proto.prefs.mode'))}</b><small>${esc(t('proto.prefs.mode_hint'))}</small></div>
        <div class="seg" id="prefs-mode">
          <button type="button" class="seg-btn${currentMode === 'simple' ? ' active' : ''}" data-mode="simple">${esc(t('proto.creer.mode_simple'))}</button>
          <button type="button" class="seg-btn${currentMode === 'advanced' ? ' active' : ''}" data-mode="advanced">${esc(t('proto.creer.mode_advanced'))}</button>
        </div></div>
      <div class="prefs-row"><div><b>${esc(t('proto.prefs.default_size'))}</b><small>${esc(t('proto.prefs.default_size_hint'))}</small></div>
        <div class="seg"><span class="seg-btn">32</span><span class="seg-btn">64</span><span class="seg-btn active">128</span></div></div>
      <div class="prefs-row"><div><b>${esc(t('proto.prefs.legacy'))}</b><small>${esc(t('proto.prefs.legacy_hint'))}</small></div>
        <label class="legacy-toggle"><input type="checkbox" id="prefs-legacy"${Pixeliate.legacyToolsOn() ? ' checked' : ''}>
          <span>${esc(t('proto.prefs.legacy_on'))}</span></label></div>`;
    body.querySelector('#prefs-legacy')?.addEventListener('change', (e) => {
      Pixeliate.setLegacyTools(!!e.target.checked);
    });
    body.querySelectorAll('#prefs-lang [data-lang]').forEach((b) => {
      b.addEventListener('click', () => {
        setLang(b.dataset.lang);
        renderPrefs();
        renderFlowSelect();
        renderAdvanced();
        renderModeSwitch();
        renderQuality();
      });
    });
    body.querySelectorAll('#prefs-mode [data-mode]').forEach((b) => {
      b.addEventListener('click', () => {
        currentMode = b.dataset.mode;
        renderModeSwitch();
        renderAdvanced();
        renderPrefs();
      });
    });
  } else if (prefsTab === 'machine') {
    body.innerHTML = `
      <div class="machine-hw">
        <div class="machine-cell"><span>${esc(t('proto.machine.gpu'))}</span><b>${esc(gpuLabel())}</b></div>
        <div class="machine-cell"><span>${esc(t('proto.machine.ram'))}</span><b>${esc(machineProfile && machineProfile.ram_gb ? `${machineProfile.ram_gb} Go` : '—')}</b></div>
        <div class="machine-cell"><span>${esc(t('proto.machine.cpu'))}</span><b>${esc(machineProfile && machineProfile.cpu ? machineProfile.cpu.name : '—')}</b></div>
        <div class="machine-cell"><span>${esc(t('proto.machine.disk'))}</span><b>${esc(machineProfile && machineProfile.disk_free_gb ? `${machineProfile.disk_free_gb} Go` : '—')}</b></div>
      </div>
      <div class="prefs-row"><div><b>${esc(t('proto.prefs.tier'))}</b><small>${esc(t('proto.prefs.tier_hint'))}</small></div>
        <span class="prefs-value" id="prefs-tier-value">${esc(t('proto.tier.' + currentTier()))}</span></div>
      <div class="prefs-row"><div><b>${esc(t('proto.prefs.gpu_max'))}</b><small>${esc(t('proto.prefs.gpu_max_hint'))}</small></div>
        <span class="prefs-value" id="prefs-gpu-value">${gpuLimitPct === null ? '—' : `${gpuLimitPct} %`}</span></div>
      <div class="prefs-row"><div><b>${esc(t('proto.prefs.measured'))}</b><small>${esc(t('proto.prefs.measured_hint'))}</small></div>
        <span class="prefs-value">${esc(t('proto.prefs.measured_value'))}</span></div>
      <div class="prefs-actions">
        <button type="button" class="ai-btn-secondary" id="prefs-redo">${esc(t('proto.prefs.redo'))}</button>
        <button type="button" class="ai-btn-secondary" id="prefs-gpu-down">−</button>
        <button type="button" class="ai-btn-secondary" id="prefs-gpu-up">+</button>
      </div>
      <div class="prefs-actions">
        <button type="button" class="ai-btn-secondary" id="prefs-report">${esc(t('proto.report.title'))}</button>
      </div>`;
    body.querySelector('#prefs-report')?.addEventListener('click', openReportDialog);
    const redo = body.querySelector('#prefs-redo');
    if (redo) redo.addEventListener('click', () => { closePrefs(); openMachineModal(); });
    const down = body.querySelector('#prefs-gpu-down');
    if (down) {
      down.addEventListener('click', () => {
        const next = Math.max(20, Math.min(95, (gpuLimitPct === null ? 90 : gpuLimitPct) - 5));
        writeGpuLimit(next);
      });
    }
    const up = body.querySelector('#prefs-gpu-up');
    if (up) {
      up.addEventListener('click', () => {
        const next = Math.max(20, Math.min(95, (gpuLimitPct === null ? 90 : gpuLimitPct) + 5));
        writeGpuLimit(next);
      });
    }
  } else if (prefsTab === 'creations') {
    body.innerHTML = `
      <div class="prefs-creations-head">
        <p class="hint">${esc(t('proto.prefs.creations_hint'))}</p>
        <div class="prefs-creations-actions">
          <button type="button" class="ai-btn-secondary prefs-help-toggle" id="prefs-help-toggle"
            aria-label="${esc(t('proto.engines.help_title'))}" title="${esc(t('proto.engines.help_title'))}">?</button>
          <button type="button" class="ai-btn-secondary" id="prefs-import-workflow">${esc(t('proto.engines.import_button'))}</button>
        </div>
      </div>
      <div class="prefs-help" id="prefs-help"${helpOpen ? '' : ' hidden'}>${helpPanelHtml()}</div>
      ${comfyCardHtml()}
      <div class="prefs-creations">${ARCHETYPES.map((a) => archetypeCardHtml(a)).join('')}${retouchCardHtml()}</div>
      <div class="prefs-engines">
        <div class="prefs-engines-head">
          <div class="adv-title">${esc(t('proto.engines.title'))}</div>
        </div>
        <div class="prefs-engine-list" id="prefs-engine-list"></div>
      </div>`;
    body.querySelectorAll('.flow-engine-select').forEach((sel) => {
      sel.addEventListener('change', () => setArchetypeEngine(sel.dataset.archetype, sel.value));
    });
    body.querySelectorAll('.retouch-tool-select').forEach((sel) => {
      sel.addEventListener('change', () => setRetouchEngine(sel.dataset.tool, sel.value));
    });
    body.querySelectorAll('.prefs-creations [data-prepare]').forEach((b) => {
      b.addEventListener('click', () => openPrepare(b.dataset.prepare));
    });
    renderEngineList(body.querySelector('#prefs-engine-list'));
    const imp = body.querySelector('#prefs-import-workflow');
    if (imp) imp.addEventListener('click', () => openImportDialog('', ''));
    body.querySelectorAll('[data-add-workflow]').forEach((b) => {
      b.addEventListener('click', () => openImportDialog('', ''));
    });
    const comfyInput = body.querySelector('#comfy-root-input');
    if (comfyInput) comfyInput.addEventListener('input', () => { registry.comfyDraft = comfyInput.value; });
    const comfyCheck = body.querySelector('#comfy-root-check');
    if (comfyCheck) comfyCheck.addEventListener('click', () => { checkComfyRoot(); });
    const helpBtn = body.querySelector('#prefs-help-toggle');
    if (helpBtn) {
      helpBtn.addEventListener('click', () => {
        helpOpen = !helpOpen;
        renderPrefs();
      });
    }
    const copy = body.querySelector('#prefs-help-copy');
    if (copy) copy.addEventListener('click', () => copyTemplatesPath(copy));
  } else if (prefsTab === 'web') {
    body.innerHTML = `
      <p class="hint">${esc(t('proto.prefs.web_hint'))}</p>
      <div class="prefs-row"><div><b>${esc(t('proto.prefs.minimax'))}</b><small>${esc(t('proto.prefs.minimax_hint'))}</small></div>
        <span class="prefs-value">${esc(t('proto.prefs.soon'))}</span></div>
      <div class="prefs-row"><div><b>${esc(t('proto.prefs.tripo'))}</b><small>${esc(t('proto.prefs.tripo_hint'))}</small></div>
        <span class="prefs-value">${esc(t('proto.prefs.engine_online'))}</span></div>
      <div class="prefs-row"><div><b>${esc(t('proto.prefs.keychain'))}</b><small>${esc(t('proto.prefs.keychain_hint'))}</small></div>
        <span class="prefs-value">${esc(t('proto.prefs.on'))}</span></div>
      <div class="prefs-row"><div><b>${esc(t('proto.prefs.ask_each'))}</b><small>${esc(t('proto.prefs.ask_each_hint'))}</small></div>
        <span class="prefs-value">${esc(t('proto.prefs.on'))}</span></div>`;
  } else {
    body.innerHTML = `
      <div class="prefs-row"><div><b>${esc(t('proto.prefs.export'))}</b><small>${esc(t('proto.prefs.export_hint'))}</small></div>
        <span class="prefs-value">${esc(t('proto.prefs.format_value'))}</span></div>
      <div class="prefs-row"><div><b>${esc(t('proto.prefs.folder'))}</b><small>${esc(t('proto.prefs.folder_hint'))}</small></div>
        <span class="prefs-value">${esc(t('proto.prefs.folder_value'))}</span></div>
      <div class="prefs-row"><div><b>${esc(t('proto.prefs.scale'))}</b><small>${esc(t('proto.prefs.scale_hint'))}</small></div>
        <span class="prefs-value">1×</span></div>
      <div class="prefs-row"><div><b>${esc(t('proto.prefs.format'))}</b><small>${esc(t('proto.prefs.format_hint'))}</small></div>
        <span class="prefs-value">${esc(t('proto.prefs.format_value'))}</span></div>`;
  }
}

// ════════════════════════════════════════════════════════════
// THE ENGINES — the list, the import, the removal
// ════════════════════════════════════════════════════════════

/** The engine list of the preferences: name, status, time, licence. */
function renderEngineList(container) {
  if (!container) return;
  const list = registry.engines;
  if (!list.length) {
    container.innerHTML = `<p class="hint">${esc(
      registry.error ? t('proto.engines.list_failed', { error: registry.error }) : t('proto.engines.list_unavailable'),
    )}</p>`;
    return;
  }
  container.innerHTML = list
    .map((e) => {
      const d = describeReal(e);
      const remove = e.source === 'user'
        ? `<button type="button" class="ai-btn-secondary prefs-engine-remove" data-remove="${esc(e.id)}">${esc(t('proto.engines.remove'))}</button>`
        : '';
      const need = missingDepCount(e);
      const prepare = need
        ? `<button type="button" class="ai-btn-secondary prefs-engine-prepare" data-prepare="${esc(e.id)}">${esc(t('proto.prep.button'))}</button>`
        : '';
      return `<div class="prefs-engine-row" data-engine="${esc(e.id)}">
        <div class="prefs-engine-row-main">
          <b>${esc(d.label)}</b>
          <span class="prefs-engine-state ${descStateClass(d)}">${esc(d.statusText)}</span>
          ${d.note ? noteLineHtml(d.note, 'prefs-engine-note') : ''}
          <span class="prefs-engine-slot">${esc(ARCHETYPE_KEYS[d.archetype] ? t(ARCHETYPE_KEYS[d.archetype].name) : '')}</span>
        </div>
        <div class="prefs-engine-row-meta">
          <span>${esc(d.time)}</span><span>${esc(d.lic)}</span>
        </div>
        ${prepare}
        ${remove}
      </div>`;
    })
    .join('');
  container.querySelectorAll('[data-remove]').forEach((b) => {
    b.addEventListener('click', () => askRemoveEngine(b.dataset.remove, b));
  });
  container.querySelectorAll('[data-prepare]').forEach((b) => {
    b.addEventListener('click', () => openPrepare(b.dataset.prepare));
  });
}

/**
 * An engine's note on ONE line: cut with an ellipsis, the full text in the
 * title tooltip (Mes créations, next to the status badge).
 */
function noteLineHtml(note, cls = 'creation-note') {
  return `<span class="${cls}" title="${esc(note)}">${esc(note)}</span>`;
}

/** "Retirer" asks first: the confirmation stays in the row. */
function askRemoveEngine(id, btn) {
  const row = btn && btn.closest ? btn.closest('.prefs-engine-row') : null;
  if (!row) return;
  row.innerHTML = `<div class="prefs-engine-confirm">
      <span>${esc(t('proto.engines.remove_confirm'))}</span>
      <button type="button" class="ai-btn-secondary" data-rm-yes>${esc(t('proto.engines.remove_yes'))}</button>
      <button type="button" class="ai-btn-secondary" data-rm-no>${esc(t('proto.engines.remove_no'))}</button>
    </div>`;
  const yes = row.querySelector('[data-rm-yes]');
  const no = row.querySelector('[data-rm-no]');
  if (yes) yes.addEventListener('click', () => removeEngine(id));
  if (no) no.addEventListener('click', () => renderPrefs());
}

async function removeEngine(id) {
  try {
    await jobResult('engine_remove', { id });
    Pixeliate.showToast(t('proto.engines.removed'), 'success');
  } catch (err) {
    const msg = (err && err.message) || String(err);
    Pixeliate.showToast(t('proto.engines.remove_failed', { error: msg }), 'error');
    Pixeliate.log(`[engines] engine_remove: ${msg}`, 'error');
    return;
  }
  await loadRegistry(true);
}

/** Pick the .json of a ComfyUI workflow (File System Access, else a file input). */
async function pickWorkflowFile() {
  let picked = null;
  try {
    if (typeof window.showOpenFilePicker === 'function') {
      const handles = await window.showOpenFilePicker({
        types: [{ description: t('proto.engines.import_button'), accept: { 'application/json': ['.json'] } }],
        multiple: false,
      });
      const handle = handles && handles[0];
      if (!handle) return;
      const file = await handle.getFile();
      picked = { text: await file.text(), label: file.name.replace(/\.json$/i, '') };
    }
  } catch (err) {
    if (err && err.name === 'AbortError') return;   // the user closed the picker
    picked = null;                                  // fall back on the file input
  }
  if (!picked) picked = await pickWorkflowWithInput();
  if (!picked) return;
  await openImportDialog(picked.text, picked.label);
}

/** Fallback for the hosts without the File System Access API. */
function pickWorkflowWithInput() {
  return new Promise((resolve) => {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = '.json,application/json';
    input.style.display = 'none';
    document.body.appendChild(input);
    input.addEventListener('change', async () => {
      const file = input.files && input.files[0];
      input.remove();
      if (!file) { resolve(null); return; }
      const text = await file.text();
      resolve({ text, label: file.name.replace(/\.json$/i, '') });
    });
    input.click();
  });
}

/** Read a node of a workflow: {id, cls} or null. */
function nodeParts(v) {
  if (v === null || v === undefined || v === '') return null;
  if (Array.isArray(v)) {
    const id = v[0];
    return id === undefined || id === null ? null : { id: String(id), cls: '' };
  }
  if (typeof v === 'object') {
    const id = v.id !== undefined ? v.id : v.node;
    const cls = v.class_type || v.classType || v.type || '';
    if (id !== undefined && id !== null) return { id: String(id), cls: cls ? String(cls) : '' };
    const entries = Object.entries(v);
    if (entries.length === 1) return { id: String(entries[0][0]), cls: String(entries[0][1]) };
    return null;
  }
  return { id: String(v), cls: '' };
}

/** The class of a node, read in the workflow itself (LoadImage, SaveImage…). */
function nodeClassOf(workflow, id) {
  if (!workflow || typeof workflow !== 'object') return '';
  const node = workflow[id];
  if (!node || typeof node !== 'object') return '';
  return node.class_type || node.classType || node.type || '';
}

let pendingImport = null;

/** The roles of the standard, in the order they are shown. */
const IMPORT_ROLES = 'prompt negative seed size guide image frames output'.split(' ');

/** The old names of the roles (the backend used to name them after the node). */
const ROLE_ALIASES = {
  prompt: 'text_node',
  negative: 'negative_node',
  seed: 'seed_node',
  size: 'size_node',
  guide: 'guide_node',
  image: 'image_node',
  frames: 'frames_node',
  output: 'output_node',
};

/** The roles without which a workflow cannot work (the same table as the backend's REQUIRED_ROLES). */
function requiredRoles(archetype) {
  return archetype === 'animation' ? 'prompt image output'.split(' ') : 'prompt output'.split(' ');
}

/** The archetype a package declares: v2 "archetype", else the v1 "slot" (image by default). */
function packageArchetype(pkg) {
  if (ARCHETYPES.includes(pkg.archetype)) return pkg.archetype;
  return pkg.slot === SLOT_ANIMATION ? 'animation' : 'image';
}

/** The wizard's step-2 choice of each archetype (what the workflow draws or does). */
const WIZARD_CHOICE_KEYS = {
  image: 'proto.engines.slot_image',
  views: 'proto.engines.slot_views',
  animation: 'proto.engines.slot_animation',
  creature: 'proto.engines.slot_creature',
};

/** The sentence that says where a workflow is used, by archetype. */
const USE_LABEL_KEY = {
  image: 'proto.engines.use_for_image',
  views: 'proto.engines.use_for_views',
  animation: 'proto.engines.use_for_animate',
  creature: 'proto.engines.use_for_creature',
};

/**
 * The import wizard: three short steps in one dialog.
 *   1 — pick the .json (a dry run reads it)
 *   2 — what this workflow is (the slot), what it holds (the roles)
 *   3 — its name, and where to use it
 */
async function openImportDialog(text, label) {
  const modal = $('#engine-import-modal');
  const body = $('#engine-import-body');
  if (!modal || !body) return;
  pendingImport = {
    text: text || '',
    label: label || '',
    workflow: null,
    isPackage: false,
    step: 1,
    res: null,
    archetype: 'image',
    archetypeLocked: false,
    name: label || t('proto.engines.import_default_name'),
    error: '',
  };
  try {
    pendingImport.workflow = JSON.parse(pendingImport.text);
  } catch (e) {
    pendingImport.workflow = null;      // the backend will say what is wrong with it
  }
  // A Pixeliate package says which archetype it fills: the archetype is then locked.
  const pkg = pendingImport.workflow && pendingImport.workflow.pixeliate;
  if (pkg && typeof pkg === 'object') {
    pendingImport.isPackage = true;
    pendingImport.archetypeLocked = true;
    pendingImport.archetype = packageArchetype(pkg);
  }
  modal.style.display = 'flex';
  if (!text) {
    renderImportDialog();
    return;
  }
  await dryRunImport();
}

/** The dry run: the backend reads the workflow and says what it found. */
async function dryRunImport() {
  const body = $('#engine-import-body');
  if (!body || !pendingImport) return;
  body.innerHTML = `<p class="hint">${esc(t('proto.engines.import_checking'))}</p>`;
  let res;
  try {
    res = await jobResult('engine_import_workflow', {
      json_text: pendingImport.text,
      label: pendingImport.label,
      dry_run: true,
    });
  } catch (err) {
    const msg = (err && err.message) || String(err);
    pendingImport.error = msg;
    renderImportDialog();
    return;
  }
  if (res && res.error) {
    pendingImport.error = String(res.error);
    renderImportDialog();
    return;
  }
  pendingImport.res = res || {};
  pendingImport.error = '';
  // The backend's guess of the archetype (its own answer first, then the v1 slot). A package keeps its own.
  const res0 = pendingImport.res;
  const guess = res0.archetype || (res0.engine && res0.engine.archetype) || res0.slot_guess;
  if (!pendingImport.archetypeLocked) {
    pendingImport.archetype = ARCHETYPES.includes(guess) ? guess : 'image';
  }
  const eng = pendingImport.res.engine || {};
  const name = engineLabel(eng) || pendingImport.label || t('proto.engines.import_default_name');
  pendingImport.name = name;
  pendingImport.step = 2;
  renderImportDialog();
}

/** The three steps of the wizard. */
function renderImportDialog() {
  const body = $('#engine-import-body');
  if (!body || !pendingImport) return;
  const step = pendingImport.step;
  let html = `<div class="wizard-steps">
      <span class="wizard-step${step === 1 ? ' is-on' : ''}"><b>1</b> ${esc(t('proto.engines.wizard_step_file'))}</span>
      <span class="wizard-step${step === 2 ? ' is-on' : ''}"><b>2</b> ${esc(t('proto.engines.wizard_step_slot'))}</span>
      <span class="wizard-step${step === 3 ? ' is-on' : ''}"><b>3</b> ${esc(t('proto.engines.wizard_step_use'))}</span>
      <span class="wizard-step${step === 4 ? ' is-on' : ''}"><b>4</b> ${esc(t('proto.engines.wizard_step_try'))}</span>
    </div>`;
  if (pendingImport.error) {
    html += `<p class="engine-import-error">${esc(pendingImport.error)}</p>`;
  }
  if (step === 1) html += importStepFileHtml();
  else if (step === 2) html += importStepSlotHtml();
  else if (step === 3) html += importStepUseHtml();
  else html += importStepTryHtml();
  body.innerHTML = html;
  body.scrollTop = 0;
  if (step === 1) bindImportStepFile(body);
  else if (step === 2) bindImportStepSlot(body);
  else if (step === 3) bindImportStepUse(body);
  else bindImportStepTry(body);
}

/** Step 1 — the file. */
function importStepFileHtml() {
  return `<p class="hint">${esc(t('proto.engines.import_intro'))}</p>
    <div class="wizard-file">
      <button type="button" class="ai-btn-secondary" id="engine-import-pick">${esc(t('proto.engines.wizard_pick_file'))}</button>
      <span class="wizard-file-name">${esc(pendingImport.label || '')}</span>
    </div>
    <p class="hint">${esc(t('proto.engines.wizard_file_hint'))}</p>`;
}

/** The roles a workflow cannot do without, and are not there. */
function missingRequiredRoles() {
  const res = pendingImport.res || {};
  const roles = res.roles || res.detected || {};
  const missing = res.missing_roles || [];
  const out = [];
  requiredRoles(pendingImport.archetype).forEach((role) => {
    const listed = missing.some((m) => (
      typeof m === 'string' ? m === role : !!(m && (m.role === role || m.id === role))
    ));
    const alias = ROLE_ALIASES[role];
    const value = (roles[role] !== undefined && roles[role] !== null)
      ? roles[role]
      : (alias ? roles[alias] : undefined);
    if (!listed && nodeParts(value)) return;      // found
    let reason = t('proto.engines.role_missing_reason.' + role);
    for (const m of missing) {
      if (typeof m === 'string') continue;
      if (m && (m.role === role || m.id === role)) {
        reason = m.reason || m.message || reason;
        break;
      }
    }
    out.push({ role, reason });
  });
  return out;
}

/** Step 2 — the slot, the roles, the models, the cloud. */
function importStepSlotHtml() {
  const res = pendingImport.res || {};
  const eng = res.engine || {};
  const roles = res.roles || res.detected || {};
  const archetype = pendingImport.archetype;
  const ko = missingRequiredRoles();
  const koRoles = ko.map((r) => r.role);
  const reasonOf = (role) => {
    const found = ko.find((r) => r.role === role);
    return found ? found.reason : t('proto.engines.role_missing_reason.' + role);
  };
  const roleItems = IMPORT_ROLES.map((role) => {
    const alias = ROLE_ALIASES[role];
    const value = (roles[role] !== undefined && roles[role] !== null)
      ? roles[role]
      : (alias ? roles[alias] : undefined);
    const p = nodeParts(value);
    const cls = p ? (p.cls || nodeClassOf(pendingImport.workflow || {}, p.id)) : '';
    if (p && !koRoles.includes(role)) {
      const node = ` ${t('proto.engines.det_node', { id: p.id })}`;
      return `<li class="is-ok"><b>✓</b> ${esc(t('proto.engines.role.' + role))}<span>${esc(node.trim())}${cls ? ` (${esc(cls)})` : ''}</span></li>`;
    }
    if (koRoles.includes(role)) {
      return `<li class="is-ko"><b>✗</b> ${esc(t('proto.engines.role.' + role))}<span>${esc(reasonOf(role))}</span></li>`;
    }
    return `<li class="is-none"><b>·</b> ${esc(t('proto.engines.role.' + role))}</li>`;
  }).join('');

  const warnings = (Array.isArray(res.warnings) ? res.warnings : []).map((w) => (
    typeof w === 'string' ? w : ((w && (w.message || w.text)) || String(w))
  ));

  const models = (Array.isArray(eng.models) ? eng.models : []).map((m) => {
    const rel = m.folder ? `${m.folder}/${m.file}` : String(m.file || '');
    const gone = (eng.missing || []).some((f) => f === rel || f === m.file);
    return `<li class="${gone ? 'is-ko' : 'is-ok'}">
      <b>${gone ? '✗' : '✓'}</b> ${esc(String(m.file || ''))}
      <span>${esc(m.licence || '')}${m.folder ? ` · ${esc(String(m.folder))}` : ''}</span>
    </li>`;
  }).join('');

  const cloud = eng.cloud
    ? `<div class="wizard-cloud"><b>${esc(t('proto.engines.cloud_badge'))}</b>
        <span>${esc(String(eng.cloud.provider || ''))}${eng.cloud.billing ? ` · ${esc(String(eng.cloud.billing))}` : ''}</span></div>`
    : '';

  const lockHint = pendingImport.archetypeLocked
    ? `<p class="hint wizard-locked">${esc(t('proto.engines.slot_locked'))}</p>`
    : '';
  // The four archetypes of the standard (§1), one radio each; a package locks them all.
  const choices = ARCHETYPES.map((value) => `<label class="wizard-radio"><input type="radio" name="import-slot" value="${value}"${archetype === value ? ' checked' : ''}${pendingImport.archetypeLocked ? ' disabled' : ''} />
        <span>${esc(t(WIZARD_CHOICE_KEYS[value]))}</span></label>`).join('');

  return `<div class="wizard-slot">
      <span class="field-label">${esc(t('proto.engines.slot_label'))}</span>
      ${choices}
      ${lockHint}
    </div>
    <div class="wizard-roles"><b>${esc(t('proto.engines.roles_title'))}</b>
      <ul>${roleItems}</ul>
    </div>
    ${models ? `<div class="wizard-models"><b>${esc(t('proto.engines.models_title'))}</b><ul>${models}</ul></div>` : ''}
    ${cloud}
    ${warnings.length
      ? `<div class="engine-import-warnings"><b>${esc(t('proto.engines.warnings'))}</b><ul>${warnings.map((w) => `<li>${esc(w)}</li>`).join('')}</ul></div>`
      : ''}
    <div class="engine-import-actions">
      <button type="button" class="ai-btn-secondary" id="engine-import-cancel">${esc(t('proto.engines.import_cancel'))}</button>
      <button type="button" class="ai-btn" id="engine-import-next">${esc(t('proto.engines.wizard_next'))}</button>
    </div>`;
}

/** Step 3 — the name, and where to use it. */
function importStepUseHtml() {
  const useLabel = t(USE_LABEL_KEY[pendingImport.archetype] || 'proto.engines.use_for_image');
  const ko = missingRequiredRoles();
  const blocked = ko.length
    ? `<div class="engine-import-ko">${ko.map((r) => (
        `<p><b>✗</b> ${esc(t('proto.engines.role.' + r.role))} — ${esc(r.reason)}</p>`
      )).join('')}</div>`
    : '';
  return `<label class="field-label" for="engine-import-name">${esc(t('proto.engines.import_name'))}</label>
    <input type="text" id="engine-import-name" class="engine-import-input" value="${esc(pendingImport.name || '')}" />
    <label class="engine-import-use">
      <input type="checkbox" id="engine-import-use" /><span>${esc(useLabel)}</span>
    </label>
    ${blocked}
    <div class="engine-import-actions">
      <button type="button" class="ai-btn-secondary" id="engine-import-back">${esc(t('proto.engines.wizard_back'))}</button>
      <button type="button" class="ai-btn-secondary" id="engine-import-cancel">${esc(t('proto.engines.import_cancel'))}</button>
      <button type="button" class="ai-btn" id="engine-import-add"${ko.length ? ' disabled' : ''}>${esc(t('proto.engines.import_add'))}</button>
    </div>`;
}

function bindImportStepFile(body) {
  const pick = body.querySelector('#engine-import-pick');
  if (pick) pick.addEventListener('click', () => pickWorkflowFile());
  const cancel = body.querySelector('#engine-import-cancel');
  if (cancel) cancel.addEventListener('click', closeImportDialog);
}

function bindImportStepSlot(body) {
  body.querySelectorAll('input[name="import-slot"]').forEach((radio) => {
    radio.addEventListener('change', () => {
      pendingImport.archetype = radio.value;
      renderImportDialog();
    });
  });
  const next = body.querySelector('#engine-import-next');
  if (next) {
    next.addEventListener('click', () => {
      pendingImport.step = 3;
      renderImportDialog();
    });
  }
  const cancel = body.querySelector('#engine-import-cancel');
  if (cancel) cancel.addEventListener('click', closeImportDialog);
}

function bindImportStepUse(body) {
  const cancel = body.querySelector('#engine-import-cancel');
  if (cancel) cancel.addEventListener('click', closeImportDialog);
  const back = body.querySelector('#engine-import-back');
  if (back) {
    back.addEventListener('click', () => {
      pendingImport.step = 2;
      renderImportDialog();
    });
  }
  const addBtn = body.querySelector('#engine-import-add');
  if (addBtn) addBtn.addEventListener('click', addImportedEngine);
}

/** "Ajouter": the real import, then the list is refreshed. */
async function addImportedEngine() {
  if (!pendingImport) return;
  const nameEl = document.getElementById('engine-import-name');
  const useEl = document.getElementById('engine-import-use');
  const label = (nameEl && nameEl.value.trim()) || pendingImport.label;
  const useNow = !!(useEl && useEl.checked);
  const archetype = pendingImport.archetype;
  const btn = document.getElementById('engine-import-add');
  if (btn) btn.disabled = true;
  let res;
  try {
    res = await jobResult('engine_import_workflow', {
      json_text: pendingImport.text,
      label,
      archetype,
      // the v1 slot too, for a backend that does not know the archetypes yet
      ...(archetype === 'image' || archetype === 'animation'
        ? { slot: archetype === 'animation' ? SLOT_ANIMATION : SLOT_IMAGE }
        : {}),
    });
  } catch (err) {
    if (btn) btn.disabled = false;
    const msg = (err && err.message) || String(err);
    Pixeliate.showToast(t('proto.engines.import_failed', { error: msg }), 'error');
    return;
  }
  const eng = (res && res.engine) || null;
  await loadRegistry(true);
  // the registry is reloaded first: a just-imported engine must be known before it can be chosen
  if (eng && eng.id && !engineById(eng.id)) {
    registry.engines = [...(registry.engines || []), eng];
  }
  if (!eng || !eng.id) {
    closeImportDialog();
    return;
  }
  if (useNow) await setArchetypeEngine(archetype, eng.id);
  Pixeliate.showToast(t('proto.engines.import_done', { label: engineLabel(eng) || label }), 'success');
  // Step 4: the wizard stays open, so the new workflow can be tried on the example.
  if (pendingImport) {
    pendingImport.imported = { id: eng.id, archetype };
    pendingImport.trial = null;
    pendingImport.step = 4;
    renderImportDialog();
  }
}

function closeImportDialog() {
  const modal = $('#engine-import-modal');
  if (modal) modal.style.display = 'none';
  pendingImport = null;
}

// ────────────────────────────────────────────────────────────
// PREPARE — the missing models and custom nodes of a workflow (2026-12-09)
// The rule the author asked for: nothing downloads before its licence is
// ticked, then one button installs what was ticked.
// ────────────────────────────────────────────────────────────

let prepareState = null;      // {engineId, checked:Set, busy, pct, message, failed, warnings, done}
let prepareRenderAt = 0;

/** How many files / nodes a workflow still lacks. */
function missingDepCount(eng) {
  return ((eng && eng.missing) ? eng.missing.length : 0) + ((eng && eng.missing_nodes) ? eng.missing_nodes.length : 0);
}

/** "folder/file" of a model, the backend's spelling. */
function modelRel(m) {
  return m && m.folder ? `${m.folder}/${m.file}` : String((m && m.file) || '');
}

function openLink(url) {
  const text = String(url || '');
  if (!/^https:\/\//i.test(text)) return;
  if (fakeOpener) { fakeOpener(text); return; }
  import('@tauri-apps/api/core')
    .then(({ invoke }) => invoke('plugin:shell|open', { path: text }))
    .catch((err) => Pixeliate.log(`[open] ${(err && err.message) || err}`, 'error'));
}

function openPrepare(engineId) {
  const eng = engineById(engineId);
  if (!eng) return;
  prepareState = { engineId, checked: new Set(), busy: false, pct: null, message: '', failed: [], warnings: [], done: false };
  const modal = $('#engine-prepare-modal');
  if (modal) modal.style.display = 'flex';
  renderPrepare();
}

function closePrepare() {
  const modal = $('#engine-prepare-modal');
  if (modal) modal.style.display = 'none';
  prepareState = null;
}

/** The missing models of an engine, in the order of its package. */
function missingModelsOf(eng) {
  const gone = new Set((eng && eng.missing) || []);
  return ((eng && eng.models) || []).filter((m) => gone.has(modelRel(m)));
}

function renderPrepare() {
  const body = $('#engine-prepare-body');
  if (!body || !prepareState) return;
  const eng = engineById(prepareState.engineId);
  if (!eng) { body.innerHTML = `<p class="hint">${esc(t('proto.prep.engine_gone'))}</p>`; return; }
  const models = missingModelsOf(eng);
  const nodes = eng.missing_nodes || [];
  const busy = prepareState.busy;
  const comfy = (registry.caps && registry.caps.comfy) || null;

  let html = `<p class="hint">${esc(t('proto.prep.intro'))}</p>`;
  if (!models.length && !nodes.length && !prepareState.done) {
    html += `<p class="prep-ok">${esc(t('proto.prep.nothing_to_do'))}</p>`;
  }

  if (models.length) {
    const rows = models.map((m) => {
      const key = `model:${modelRel(m)}`;
      const checked = prepareState.checked.has(key) ? ' checked' : '';
      const sep = comfy && comfy.models && comfy.models.includes('\\') ? '\\' : '/';
      const dir = comfy && comfy.models ? `${comfy.models}${sep}${m.folder || ''}` : m.folder || '';
      const open = m.url ? `<button type="button" class="prep-link" data-open="${esc(m.url)}">${esc(t('proto.prep.open'))}</button>` : '';
      const install = m.download
        ? `<label class="prep-accept"><input type="checkbox" data-accept="${esc(key)}"${checked}${busy ? ' disabled' : ''} />
            <span>${esc(t('proto.prep.accept_model'))}</span></label>`
        : `<p class="prep-manual">${esc(t('proto.prep.manual', { path: `${dir}${m.file ? sep + m.file : ''}` }))}</p>`;
      return `<li class="prep-item" data-key="${esc(key)}">
          <div class="prep-item-head"><b>${esc(String(m.file || ''))}</b>
            <span class="prep-licence">${esc(m.licence || '')}</span>${open}</div>
          ${install}
        </li>`;
    }).join('');
    html += `<div class="prep-group"><b>${esc(t('proto.prep.models'))}</b><ul>${rows}</ul></div>`;
  }

  if (nodes.length) {
    const rows = nodes.map((n) => {
      const key = `node:${n.name}`;
      const checked = prepareState.checked.has(key) ? ' checked' : '';
      const open = n.url ? `<button type="button" class="prep-link" data-open="${esc(n.url)}">${esc(t('proto.prep.open'))}</button>` : '';
      const install = n.url
        ? `<label class="prep-accept"><input type="checkbox" data-accept="${esc(key)}"${checked}${busy ? ' disabled' : ''} />
            <span>${esc(t('proto.prep.accept_node'))}</span></label>`
        : `<p class="prep-manual">${esc(t('proto.prep.manual_node'))}</p>`;
      return `<li class="prep-item" data-key="${esc(key)}">
          <div class="prep-item-head"><b>${esc(n.name)}</b>${open}</div>
          ${install}
        </li>`;
    }).join('');
    html += `<div class="prep-group"><b>${esc(t('proto.prep.nodes'))}</b><ul>${rows}</ul></div>`;
  }

  const failures = prepareState.failed.length
    ? `<div class="prep-fail"><b>${esc(t('proto.prep.failed', { count: prepareState.failed.length }))}</b><ul>${
        prepareState.failed.map((f) => `<li>${esc(f.message || f.key)}</li>`).join('')}</ul></div>`
    : '';
  const ok = prepareState.done && !prepareState.failed.length
    ? `<p class="prep-ok">${esc(t('proto.prep.done'))}</p>` : '';
  const bar = busy
    ? `<div class="prep-progress"><div class="prep-bar"><span style="width:${Math.max(2, Math.min(100, prepareState.pct || 2))}%"></span></div>
        <p class="hint">${esc(prepareState.message || t('proto.prep.installing'))}</p></div>`
    : '';
  const install = (models.some((m) => m.download) || nodes.some((n) => n.url))
    ? `<div class="engine-import-actions">
        <button type="button" class="ai-btn-secondary" id="prep-close">${esc(t('proto.prep.close'))}</button>
        <button type="button" class="ai-btn" id="prep-install"${busy ? ' disabled' : ''}>${esc(t('proto.prep.install'))}</button>
      </div>` : '';

  body.innerHTML = html + bar + failures + ok + install;
  body.querySelectorAll('[data-accept]').forEach((box) => {
    box.addEventListener('change', () => {
      if (box.checked) prepareState.checked.add(box.dataset.accept);
      else prepareState.checked.delete(box.dataset.accept);
    });
  });
  body.querySelectorAll('[data-open]').forEach((b) => {
    b.addEventListener('click', () => openLink(b.dataset.open));
  });
  const close = body.querySelector('#prep-close');
  if (close) close.addEventListener('click', closePrepare);
  const go = body.querySelector('#prep-install');
  if (go) go.addEventListener('click', runPrepareInstall);
}

/** Install the ticked items. One job; its progress lines fill the bar. */
async function runPrepareInstall() {
  if (!prepareState || prepareState.busy) return;
  const keys = Array.from(prepareState.checked);
  if (!keys.length) {
    Pixeliate.showToast(t('proto.prep.select_one'), 'error');
    return;
  }
  prepareState.busy = true;
  prepareState.pct = 0;
  prepareState.message = t('proto.prep.installing');
  prepareState.failed = [];
  prepareState.warnings = [];
  prepareState.done = false;
  renderPrepare();
  try {
    const r = await runJob('install_deps', { engine_id: prepareState.engineId, accept: keys }, {
      onProgress: (p) => {
        if (!prepareState || !p) return;
        if (p.pct !== undefined && p.pct !== null) prepareState.pct = Number(p.pct);
        if (p.message) prepareState.message = p.message;
        const now = Date.now();
        if (now - prepareRenderAt > 250) { prepareRenderAt = now; renderPrepare(); }
      },
    });
    const res = r.promise ? await r.promise : r;
    prepareState.failed = (res && res.failed) || [];
    prepareState.warnings = (res && res.warnings) || [];
    prepareState.done = true;
    await loadRegistry(true);
    if (prepareState) {
      prepareState.busy = false;
      prepareState.pct = 100;
    }
  } catch (err) {
    if (prepareState) {
      prepareState.busy = false;
      prepareState.failed = [{ message: (err && err.message) || String(err) }];
    }
  }
  if (prepareState) {
    if (!prepareState.failed.length) Pixeliate.showToast(t('proto.prep.done'), 'success');
    renderPrepare();
  }
}

// ────────────────────────────────────────────────────────────
// Step 4 — « Essayer »: the imported workflow runs once on the fixed example
// ────────────────────────────────────────────────────────────

/** The request of a trial: the example, seed 1, the default params (never the remembered ones). */
function trialRequest(engine) {
  const request = {
    engine: engine.id,
    description: TRIAL_DESCRIPTION,
    seed: TRIAL_SEED,
    params: paramValuesFor(engine, false),
  };
  if (engine.archetype === 'animation') {
    // an animation needs a start picture: the active layer (a fixed example can not draw one)
    if (!activeLayerHasPixels()) throw new Error(t('proto.engines.try_no_layer'));
    const project = Pixeliate.project;
    const frame = project.frames[project.activeFrame];
    request.png_b64 = frameToBase64(frame.layerPixels[project.activeLayer]);
    request.frames = TRIAL_FRAMES;
  } else {
    request.body = TRIAL_BODY;
  }
  return request;
}

/** The first frame of a result, read from its sprites folder (the thumbnail when the workflow sent no preview). */
async function firstFrameOf(res) {
  const clip = res && Array.isArray(res.clips) ? res.clips[0] : null;
  if (!clip || !clip.path) return '';
  try {
    const loaded = await loadSprites(clip.path, clip.clip || 'trial');
    const dir = (loaded.directions || [])[0];
    return (dir && dir.frames && dir.frames[0]) || '';
  } catch (err) {
    return '';
  }
}

/**
 * The trial job: one run_archetype on the example. It is a GPU job like any
 * other (queued behind the running one). Its state is written in `trial`, and
 * the wizard shows it while it is still open.
 */
async function runTrialJob(job, engine, trial, session) {
  const refresh = () => {
    if (pendingImport === session && session.trial === trial) renderImportDialog();
  };
  trial.status = 'run';
  refresh();
  try {
    const request = trialRequest(engine);
    const r = await runJob('run_archetype', request, {
      onProgress: (p) => { trial.step = plainStep(p); job.step = trial.step; refresh(); },
      onPartial: (p) => { if (p && p.png_b64) { trial.thumb = p.png_b64; refresh(); } },
      ...askHandlers(job),
    });
    job.jobId = r.jobId || null;
    const res = r.promise ? await r.promise : r;
    trial.thumb = (res && res.preview_png_b64) || trial.thumb || await firstFrameOf(res);
    trial.status = 'done';
    refresh();
  } catch (err) {
    trial.status = err && err.cancelled ? 'cancel' : 'error';
    trial.error = (err && err.message) || String(err);
    refresh();
    throw err;     // the job queue shows it too (its row says why)
  }
}

/** « Essayer »: queue the trial of the engine just imported. */
function startTrial() {
  const session = pendingImport;
  const id = session && session.imported && session.imported.id;
  const engine = engineById(id);
  if (!engine) return;
  const trial = { status: 'wait', step: '', thumb: '', error: '' };
  session.trial = trial;
  enqueueJob({
    label: t('proto.engines.trial_job', { name: engineLabel(engine) }),
    steps: [],
    gpu: true,
    run: (job) => runTrialJob(job, engine, trial, session),
  });
  renderImportDialog();
}

/** What the trial says: queued, running (+ the step), « ça tourne », or the readable error. */
function trialStatusHtml(trial) {
  if (!trial) return '';
  let text = '';
  let cls = '';
  if (trial.status === 'wait') text = t('proto.engines.try_queued');
  else if (trial.status === 'run') text = `${t('proto.engines.try_running')}${trial.step ? ` · ${trial.step}` : ''}`;
  else if (trial.status === 'done') { text = t('proto.engines.try_ok'); cls = ' is-ok'; }
  else if (trial.status === 'cancel') text = t('proto.engines.try_cancelled');
  else { text = t('proto.engines.try_fail', { error: trial.error || '' }); cls = ' is-ko'; }
  const thumb = trial.thumb
    ? `<img class="wizard-try-thumb" data-try-thumb src="data:image/png;base64,${trial.thumb}" alt="${esc(t('proto.partial.preview'))}" title="${esc(t('proto.partial.preview'))}" />`
    : '';
  return `<div class="wizard-try-status${cls}" role="status">${esc(text)}</div>${thumb}`;
}

/** Step 4 — the imported workflow, tried once on the example. */
function importStepTryHtml() {
  const trial = pendingImport.trial;
  const busy = trial && (trial.status === 'wait' || trial.status === 'run');
  const importedId = pendingImport.imported && pendingImport.imported.id;
  const imported = importedId ? engineById(importedId) : null;
  const need = imported ? missingDepCount(imported) : 0;
  // The workflow is added, but ComfyUI still lacks its files: one button, right here, opens the installer.
  const prepare = need
    ? `<div class="wizard-prepare"><p class="hint">${esc(t('proto.prep.need_line', { count: need }))}</p>
        <button type="button" class="ai-btn-secondary" id="engine-import-prepare">${esc(t('proto.prep.button'))}</button></div>`
    : '';
  return `<p class="hint">${esc(t('proto.engines.imported_next'))}</p>
    ${prepare}
    <div class="wizard-try">
      <p class="hint wizard-try-example">${esc(t('proto.engines.try_intro', { example: TRIAL_DESCRIPTION }))}</p>
      <button type="button" class="ai-btn" id="engine-import-try"${busy ? ' disabled' : ''}>${esc(t('proto.engines.try_button'))}</button>
      ${trialStatusHtml(trial)}
    </div>
    <div class="engine-import-actions">
      <button type="button" class="ai-btn-secondary" id="engine-import-try-close">${esc(t('proto.engines.try_close'))}</button>
    </div>`;
}

function bindImportStepTry(body) {
  const tryBtn = body.querySelector('#engine-import-try');
  if (tryBtn) tryBtn.addEventListener('click', startTrial);
  const prepBtn = body.querySelector('#engine-import-prepare');
  if (prepBtn && pendingImport && pendingImport.imported) {
    prepBtn.addEventListener('click', () => {
      const id = pendingImport.imported.id;
      closeImportDialog();
      openPrepare(id);
    });
  }
  const close = body.querySelector('#engine-import-try-close');
  if (close) close.addEventListener('click', closeImportDialog);
  const thumb = body.querySelector('[data-try-thumb]');
  if (thumb) {
    thumb.addEventListener('click', () => {
      const src = thumb.getAttribute('src') || '';
      showBigImage(src.split(',')[1] || '', '');
    });
  }
}

// ════════════════════════════════════════════════════════════
// GUIDED TOUR
// ════════════════════════════════════════════════════════════

const TOUR = [
  { sel: '.panel-tab[data-tab="creer"]', text: 'proto.tour.1', enter: () => openTabPanel('creer') },
  { sel: '#creer-flow', text: 'proto.tour.2', enter: () => openTabPanel('creer') },
  { sel: '#creer-mode', text: 'proto.tour.3', enter: () => openTabPanel('creer') },
  {
    sel: '#plan-card',
    text: 'proto.tour.4',
    enter: () => {
      openTabPanel('creer');
      if (!document.getElementById('plan-card')) {
        state.plan = { flow: currentFlow, description: t('proto.tour.demo'), interpretation: null };
        const node = addMessage('bot', planHtml(currentFlow, t('proto.tour.demo'), null));
        const card = node.querySelector('.plan-card');
        if (card) bindPlanCard(card);
      }
    },
  },
  { sel: '#status-jobs', text: 'proto.tour.5' },
  { sel: '.panel-tab[data-tab="quality"]', text: 'proto.tour.6', enter: () => openTabPanel('quality') },
  {
    sel: '#propag-bar',
    text: 'proto.tour.7',
    enter: () => {
      const bar = $('#propag-bar');
      if (bar) { bar.style.display = 'flex'; bar.classList.add('tour-force'); }
    },
  },
  {
    sel: '.menu-item[data-menu="file"]',
    text: 'proto.tour.8',
    enter: () => {
      const bar = $('#propag-bar');
      if (bar) bar.classList.remove('tour-force');
    },
  },
];

let tourIndex = -1;

function openTabPanel(name) {
  const tab = document.querySelector(`.panel-tab[data-tab="${name}"]`);
  if (tab) tab.click();
}

function startTour() {
  tourIndex = -1;
  nextTour();
}

function nextTour() {
  const tip = $('#tour-tip');
  document.querySelectorAll('.tour-hl').forEach((n) => n.classList.remove('tour-hl'));
  tourIndex++;
  if (tourIndex >= TOUR.length) {
    tip.style.display = 'none';
    return;
  }
  const step = TOUR[tourIndex];
  if (step.enter) step.enter();
  const node = document.querySelector(step.sel);
  if (!node) { nextTour(); return; }
  node.classList.add('tour-hl');
  const r = node.getBoundingClientRect();
  const count = $('#tour-count');
  const text = $('#tour-text');
  if (count) count.textContent = `${tourIndex + 1}/${TOUR.length}`;
  if (text) text.textContent = t(step.text);
  const next = $('#tour-next');
  if (next) next.textContent = tourIndex === TOUR.length - 1 ? t('proto.tour.done') : t('proto.tour.next');
  tip.style.display = 'block';
  let x = r.left;
  let y = r.bottom + 12;
  if (y + 170 > window.innerHeight) y = Math.max(10, r.top - 180);
  if (x + 340 > window.innerWidth) x = Math.max(10, window.innerWidth - 350);
  tip.style.left = Math.max(10, x) + 'px';
  tip.style.top = Math.max(10, y) + 'px';
}

// ════════════════════════════════════════════════════════════
// WIRING
// ════════════════════════════════════════════════════════════

function wire() {
  const flowSel = $('#creer-flow');
  if (flowSel) {
    flowSel.addEventListener('change', () => {
      currentFlow = flowSel.value;
      flowTouched = true;
      renderAdvanced();
      if (state.plan) {
        state.plan.flow = currentFlow;
        renderPlanCard();
      }
    });
  }
  document.querySelectorAll('#creer-mode .seg-btn').forEach((b) => {
    b.addEventListener('click', () => {
      currentMode = b.dataset.mode;
      renderModeSwitch();
      renderAdvanced();
      if (state.plan) renderPlanCard();
    });
  });
  const send = $('#creer-send');
  if (send) send.addEventListener('click', () => { sendMessage(); });
  const input = $('#creer-input');
  if (input) {
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        sendMessage();
      }
    });
  }

  // Job queue
  const jobsBtn = $('#status-jobs');
  const pop = $('#jobs-popover');
  if (jobsBtn && pop) {
    jobsBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      pop.style.display = pop.style.display === 'block' ? 'none' : 'block';
      renderJobs();
    });
    document.addEventListener('click', (e) => {
      if (!e.target.closest('#jobs-popover') && !e.target.closest('#status-jobs')) {
        pop.style.display = 'none';
      }
    });
  }
  const jobsClose = $('#jobs-close');
  if (jobsClose) jobsClose.addEventListener('click', () => { pop.style.display = 'none'; });

  // Propagation bar
  const pDir = $('#propag-dir');
  if (pDir) pDir.addEventListener('click', () => { propagate('dir'); });
  const pAll = $('#propag-all');
  if (pAll) pAll.addEventListener('click', () => { propagate('all'); });
  const pClose = $('#propag-close');
  if (pClose) pClose.addEventListener('click', () => { const bar = $('#propag-bar'); if (bar) bar.style.display = 'none'; });

  // Quality
  const scope = $('#quality-scope');
  if (scope) scope.addEventListener('change', () => renderQuality());
  const overlayToggle = $('#quality-overlay-toggle');
  if (overlayToggle) overlayToggle.addEventListener('change', () => drawQualityOverlay());

  // Preferences
  const prefsBtn = $('#btn-preferences');
  if (prefsBtn) prefsBtn.addEventListener('click', () => openPrefs('general'));
  const prefsClose = $('#prefs-close');
  if (prefsClose) prefsClose.addEventListener('click', closePrefs);

  // Import a ComfyUI workflow (engine)
  const impClose = $('#engine-import-close');
  if (impClose) impClose.addEventListener('click', closeImportDialog);
  // Prepare a workflow (its missing models / custom nodes)
  const prepClose = $('#engine-prepare-close');
  if (prepClose) prepClose.addEventListener('click', closePrepare);

  // Machine modal
  const machineGo = $('#machine-go');  if (machineGo) {
    machineGo.addEventListener('click', () => {
      saveTier(selectedTier);
      closeMachineModal();
      Pixeliate.showToast(t('proto.machine.started'), 'success');
    });
  }
  const machineLater = $('#machine-later');
  if (machineLater) {
    machineLater.addEventListener('click', () => {
      saveTier(selectedTier);
      closeMachineModal();
    });
  }

  // Install report (W27): the secondary link of the machine analysis, and the dialog
  const machineReport = $('#machine-report');
  if (machineReport) machineReport.addEventListener('click', openReportDialog);
  const reportOutcome = $('#report-outcome');
  if (reportOutcome) reportOutcome.addEventListener('change', () => { refreshReport(); });
  const reportNote = $('#report-note');
  if (reportNote) {
    reportNote.addEventListener('input', () => {
      clearTimeout(installReport.timer);
      installReport.timer = setTimeout(refreshReport, 300);
    });
  }
  const reportCopy = $('#report-copy');
  if (reportCopy) reportCopy.addEventListener('click', (e) => copyReport(e.currentTarget));
  const reportOpen = $('#report-open');
  if (reportOpen) reportOpen.addEventListener('click', () => { openReportOnGithub(); });
  const reportClose = $('#report-close');
  if (reportClose) reportClose.addEventListener('click', closeReportDialog);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && reportIsOpen()) {
      e.preventDefault();
      closeReportDialog();
    } else if (e.key === 'Escape' && prepareState) {
      e.preventDefault();
      closePrepare();
    }
  });

  // Tour
  document.addEventListener('pixeliate:tour', () => { startTour(); });
  const tourNext = $('#tour-next');
  if (tourNext) tourNext.addEventListener('click', nextTour);
  const tourEnd = $('#tour-end');
  if (tourEnd) {
    tourEnd.addEventListener('click', () => {
      tourIndex = TOUR.length;
      const tip = $('#tour-tip');
      if (tip) tip.style.display = 'none';
      const bar = $('#propag-bar');
      if (bar) bar.classList.remove('tour-force');
    });
  }

  document.addEventListener('langchange', () => {
    renderFlowSelect();
    renderAdvanced();
    renderModeSwitch();
    renderQuality();
    renderJobs();
    updateJobsStatus();
    renderPrefs();
    greetIfEmpty();
    if (reportIsOpen()) renderReportOutcome($('#report-outcome').value);
  });

  document.addEventListener('pixeliate:tab', (e) => {
    const tab = e.detail && e.detail.tab;
    if (tab === 'quality') renderQuality();
    if (tab === 'creer') {
      renderFlowSelect();
      renderAdvanced();
      renderModeSwitch();
      greetIfEmpty();
      loadRegistry(false);
    }
  });

  const refreshAfterUndo = () => {
    setTimeout(() => {
      const qualityTab = $('#tab-quality');
      if (qualityTab && qualityTab.style.display !== 'none') renderQuality();
      refreshPropagationBar();
    }, 0);
  };
  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && (e.key === 'z' || e.key === 'y')) refreshAfterUndo();
  });
  document.addEventListener('click', (e) => {
    const item = e.target.closest(
      '#menu-dropdown [data-i18n-key="menu.edit.undo"], #menu-dropdown [data-i18n-key="menu.edit.redo"]',
    );
    if (item) refreshAfterUndo();
  });

  const canvas = document.getElementById('pixel-canvas');
  if (canvas) canvas.addEventListener('pointerup', () => setTimeout(refreshPropagationBar, 0));
  setInterval(() => {
    refreshPropagationBar();
    const qualityTab = $('#tab-quality');
    if (qualityTab && qualityTab.style.display !== 'none') drawQualityOverlay();
    else clearQualityOverlay();
  }, 500);

  renderFlowSelect();
  renderModeSwitch();
  renderAdvanced();
  greetIfEmpty();
  renderJobs();
  updateJobsStatus();
  loadRegistry(false);
  setInterval(tickJobs, 250);
}

function firstLaunchDone() {
  try { return !!localStorage.getItem(FIRST_RUN_KEY); } catch (e) { return false; }
}

document.addEventListener('DOMContentLoaded', () => {
  wire();
  if (!firstLaunchDone()) setTimeout(openMachineModal, 400);
});

/** Back to a fresh state (e2e resetProject): chat, flow, mode, queue, propagation bar, overlays. */
function resetCreer() {
  fakeJobs.clear();
  fakeOpener = null;
  registry.engines = [];
  registry.flows = {};
  registry.choice = {};
  registry.retouch = {};
  registry.templatesPath = '';
  registry.loaded = false;
  registry.error = '';
  registry.caps = null;
  registry.comfyError = '';
  registry.comfyDraft = '';
  registry.generation += 1;      // a load in flight is dropped
  for (let i = jobs.length - 1; i >= 0; i--) {
    if (jobs[i].status !== 'run') jobs.splice(i, 1);
  }
  generatedLayers.length = 0;
  asks.forEach((st) => { if (st.timer) clearInterval(st.timer); });
  asks.clear();
  state.messages = [];
  state.plan = null;
  state.interpretation = null;
  const log = $('#creer-log');
  if (log) log.innerHTML = '';
  currentFlow = 'monster';
  flowTouched = false;
  currentMode = 'simple';
  const input = $('#creer-input');
  if (input) input.value = '';
  renderFlowSelect();
  renderModeSwitch();
  renderAdvanced();
  greetIfEmpty();
  const bar = document.getElementById('propag-bar');
  if (bar) bar.style.display = 'none';
  const pop = document.getElementById('jobs-popover');
  if (pop) pop.style.display = 'none';
  for (const id of ['machine-modal', 'prefs-modal', 'engine-import-modal', 'engine-prepare-modal', 'report-modal']) {
    const m = document.getElementById(id);
    if (m) m.style.display = 'none';
  }
  recentJobErrors.length = 0;
  installReport.seq += 1;
  installReport.text = '';
  installReport.url = '';
  pendingImport = null;
  prepareState = null;
  renderJobs();
  updateJobsStatus();
  try { clearQualityOverlay(); } catch (e) { /* no overlay yet */ }
}
document.addEventListener('pixeliate:reset', resetCreer);

// An open question follows the language of the interface.
document.addEventListener('langchange', () => {
  asks.forEach((st) => {
    const q = st.card.querySelector('.ask-q');
    if (q) q.textContent = askQuestionText(st.raw);
  });
});

// A small handle for the e2e suite and for the verification script.
window.__CREER__ = {
  sendMessage,
  enqueueJob,
  startFlow,
  propagate,
  renderQuality,
  openPrefs,
  openMachineModal,
  startTour,
  setFlow(f) { currentFlow = f; flowTouched = true; renderFlowSelect(); renderAdvanced(); },
  setMode(m) { currentMode = m; renderModeSwitch(); renderAdvanced(); },
  setFakeJob(name, result) { fakeJobs.set(name, result); },
  clearFakeJobs() { fakeJobs.clear(); },
  setFakeOpener(fn) { fakeOpener = typeof fn === 'function' ? fn : null; },
  importWorkflowText(text, label) { return openImportDialog(text, label || 'workflow'); },
  reloadEngines() { return loadRegistry(true); },
  runJob,
  askHandlers,
  showAsk,
  get asks() { return asks; },
  get jobs() { return jobs; },
  get generatedLayers() { return generatedLayers; },
  get machineProfile() { return machineProfile; },
  get tier() { return currentTier(); },
  get engines() { return registry.engines; },
  get flows() { return registry.flows; },
  get choice() { return registry.choice; },
  get retouch() { return registry.retouch; },
  get caps() { return registry.caps; },
  get engineError() { return registry.error; },
  get templatesPath() { return templatesPath(); },
};

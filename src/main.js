/**
 * Pixeliate — Pixel editor with Tauri IPC to Python sidecar (real AI).
 *
 * Canvas: dynamic W×H pixels, rendered via HTML5 Canvas with nearest-neighbor zoom.
 * Tools: pencil, eraser, fill, eyedropper, line, rectangle, ellipse, inpaint mask.
 * AI: calls Tauri command `generate_pixel_art` which talks to the Python sidecar.
 */

import { ICONS } from './icons.js';
import { t, setLang, getLang, initI18n, applyI18n } from './i18n.js';

// ── Apply SVG icons to all buttons ──────────────────────────
// Built on demand: the labels are translated, so the map is rebuilt
// every time the language changes.
function buildIconMap() {
  return {
    // Menu bar
    'btn-undo': ICONS.undo,
    'btn-redo': ICONS.redo,
    'btn-grid': ICONS.grid,
    'btn-tile-preview': ICONS.grid,
    'btn-chat-toggle': ICONS.chat,
    'btn-model-manager': ICONS.package,
    'btn-preferences': ICONS.settings,
    'btn-generate': ICONS.sparkles + '<span>' + t('menu.ai.generate') + '</span>',
    'btn-inpaint-go': ICONS.wandAI + '<span>' + t('inpaint.go') + '</span>',
    // Tool dock — draw
    'btn-pencil': ICONS.pencil,
    'btn-eraser': ICONS.eraser,
    'btn-fill': ICONS.fill,
    'btn-eyedropper': ICONS.eyedropper,
    'btn-line': ICONS.line,
    'btn-rect': ICONS.rect,
    'btn-ellipse': ICONS.ellipse,
    // Tool dock — select
    'btn-rect-select': ICONS.rectSelect,
    'btn-lasso': ICONS.lasso,
    'btn-magic-wand': ICONS.magicWand,
    // Tool dock — edit
    'btn-inpaint': ICONS.inpaint,
    // Tool dock — overflow "..." menu trigger
    'btn-dock-more': ICONS.moreHoriz,
    // (color-replace, outline, dither, clear, flipH, flipV, rotate,
    //  shift, symmetry are now in the overflow dropdown — see openDockMore)
    // Right panel tabs
    // Layer buttons
    'btn-layer-add': ICONS.addLayer,
    'btn-layer-dup': ICONS.duplicate,
    'btn-layer-del': ICONS.deleteFrame,
    'btn-layer-up': ICONS.layerUp,
    'btn-layer-down': ICONS.layerDown,
    'btn-layer-merge': ICONS.mergeDown,
    // AI tools
    'btn-remove-bg': ICONS.removeBg + '<span>' + t('tools.remove_bg') + '</span>',
    'btn-set-bg-color': ICONS.removeBg + '<span>' + t('tools.set_bg_color') + '</span>',
    'btn-upscale': ICONS.upscale + '<span>' + t('tools.upscale') + '</span>',
    // Zoom
    'btn-zoom-in': ICONS.zoomIn,
    'btn-zoom-out': ICONS.zoomOut,
    'btn-zoom-fit': ICONS.zoomFit,
    // File ops (visible in menubar)
    'btn-save': ICONS.saveFile,
    'btn-export': ICONS.png,
    // Selection actions
    'btn-sel-all': ICONS.selectAll + '<span>' + t('select.btn.all') + '</span>',
    'btn-sel-none': ICONS.deselect + '<span>' + t('select.btn.none') + '</span>',
    'btn-sel-invert': ICONS.invert + '<span>' + t('select.btn.invert') + '</span>',
    'btn-sel-grow': ICONS.grow + '<span>' + t('select.btn.grow') + '</span>',
    'btn-sel-shrink': ICONS.shrink + '<span>' + t('select.btn.shrink') + '</span>',
    'btn-sel-feather': ICONS.feather + '<span>' + t('select.btn.feather') + '</span>',
    // Palette
    'btn-palette-save': ICONS.saveFile,
    'btn-palette-load': ICONS.openFile,
    'btn-palette-quantize': ICONS.palette,
    // Timeline
    'btn-frame-add': ICONS.addFrame,
    'btn-frame-dup': ICONS.duplicateFrame,
    'btn-frame-del': ICONS.deleteFrame,
    'btn-frame-left': ICONS.frameLeft,
    'btn-frame-right': ICONS.frameRight,
    'btn-play': ICONS.play,
    'btn-onion': ICONS.onionSkin,
    'btn-tag-add': ICONS.tag,
  };
}

function applyIcons() {
  const iconMap = buildIconMap();
  for (const [id, svg] of Object.entries(iconMap)) {
    const el = document.getElementById(id);
    if (el) el.innerHTML = svg;
  }
  // Panel tabs
  const tabs = document.querySelectorAll('.panel-tab');
  const tabIcons = { layers: ICONS.layers, select: ICONS.rectSelect, creer: ICONS.sparkles, quality: ICONS.check };
  const tabKeys = { layers: 'tab.layers', select: 'tab.select', creer: 'tab.creer', quality: 'tab.quality', ai: 'tab.ai', chat: 'tab.chat' };
  tabs.forEach(tab => {
    const key = tab.dataset.tab;
    tab.innerHTML = (tabIcons[key] || '') + '<span>' + t(tabKeys[key] || key) + '</span>';
  });
}

// ── Canvas state (dynamic) ──────────────────────────────────
let CANVAS_W = 64;
let CANVAS_H = 64;
let PIXEL_SIZE = 10; // on-screen size of each pixel (zoom level)
let _zoomAuto = true; // the zoom still follows the visible area

const canvas = document.getElementById("pixel-canvas");
const ctx = canvas.getContext("2d");
const overlayCanvas = document.getElementById("overlay-canvas");
const overlayCtx = overlayCanvas.getContext("2d");
const previewCanvas = document.getElementById("preview-canvas");
const previewCtx = previewCanvas.getContext("2d");

// ── Project data model (layers + frames + tags) ─────────────
// layers: [{ name, visible, opacity }]  — top of array = top of stack
// frames: [{ layerPixels: [Uint8ClampedArray, ...], duration }]
//   Each frame has one W*H*4 buffer per layer.
// tags: [{ name, color, start, end, fps }]
// layers: [{ name, visible, opacity, blendMode }]
// blendModes: "normal" | "multiply" | "screen" | "overlay" | "add" | "subtract" | "difference"
let project = {
  layers: [],
  frames: [],
  tags: [],
  activeLayer: 0,
  activeFrame: 0,
  fps: 8,
  onionSkin: false,
};

// Tag state (declared early to avoid TDZ with updateStatusBar)
let activeTagIdx = -1;
let editingTagIdx = -1;

// Blend mode definitions
const BLEND_MODES = ["normal", "multiply", "screen", "overlay", "add", "lighten", "darken"];

function applyBlend(mode, srcR, srcG, srcB, dstR, dstG, dstB) {
  switch (mode) {
    case "multiply": return [srcR * dstR / 255, srcG * dstG / 255, srcB * dstB / 255];
    case "screen":   return [255 - (255 - srcR) * (255 - dstR) / 255, 255 - (255 - srcG) * (255 - dstG) / 255, 255 - (255 - srcB) * (255 - dstB) / 255];
    case "overlay": {
      const o = (s, d) => d < 128 ? (2 * s * d / 255) : (255 - 2 * (255 - s) * (255 - d) / 255);
      return [o(srcR, dstR), o(srcG, dstG), o(srcB, dstB)];
    }
    case "add":      return [Math.min(255, srcR + dstR), Math.min(255, srcG + dstG), Math.min(255, srcB + dstB)];
    case "lighten":  return [Math.max(srcR, dstR), Math.max(srcG, dstG), Math.max(srcB, dstB)];
    case "darken":   return [Math.min(srcR, dstR), Math.min(srcG, dstG), Math.min(srcB, dstB)];
    default:         return [srcR, srcG, srcB]; // normal
  }
}

// Composited pixels (what the canvas displays) — cached by render()
let compositedData = null;
let compositedPixels = null;

// Inpaint mask buffer (separate from layers)
let maskData = null;       // ImageData
let maskPixels = null;     // .data
let maskCanvas = null;
let maskCtx = null;

let aiGenCounter = 0;

// ── Initialize project with 1 layer + 1 frame ───────────────
function initProject(w, h) {
  CANVAS_W = w;
  CANVAS_H = h;
  project.layers = [{ name: "Layer 1", visible: true, opacity: 1.0, blendMode: "normal" }];
  project.frames = [{ layerPixels: [createTransparentBuffer(w, h)], duration: 125 }];
  project.tags = [];
  project.activeLayer = 0;
  project.activeFrame = 0;
  resizeCanvases(w, h);
}

function createTransparentBuffer(w, h) {
  const buf = new Uint8ClampedArray(w * h * 4);
  // Already all zeros (transparent) — Uint8ClampedArray initializes to 0
  return buf;
}

// Get the pixel buffer for the active layer of the active frame
function activeLayerPixels() {
  return project.frames[project.activeFrame].layerPixels[project.activeLayer];
}

// Resize internal canvas elements (not the project data)
function resizeCanvases(w, h) {
  canvas.width = w;
  canvas.height = h;
  overlayCanvas.width = w;
  overlayCanvas.height = h;
  selectionCanvas.width = w;
  selectionCanvas.height = h;
  previewCanvas.width = w;
  previewCanvas.height = h;
  const qualityCanvas = document.getElementById("quality-overlay-canvas");
  if (qualityCanvas) {
    qualityCanvas.width = w;
    qualityCanvas.height = h;
    qualityCanvas.getContext("2d").imageSmoothingEnabled = false;
  }
  ctx.imageSmoothingEnabled = false;
  overlayCtx.imageSmoothingEnabled = false;
  selectionCtx.imageSmoothingEnabled = false;
  previewCtx.imageSmoothingEnabled = false;

  // Re-create compositing buffer + mask buffer
  compositedData = ctx.createImageData(w, h);
  compositedPixels = compositedData.data;
  maskData = ctx.createImageData(w, h);
  maskPixels = maskData.data;
  maskCanvas = null;
  clearSelection();
  applyZoom();
}

// ── Tool state ──────────────────────────────────────────────
let currentTool = "pencil";
// currentColor is now S.currentColor (see state.js / color-picker.js)
let isDrawing = false;
let lastX = -1;
let lastY = -1;
let shapeStartX = -1;
let shapeStartY = -1;
let shapeSnapshot = null;

// Selection state
let selectionMask = null; // Uint8ClampedArray(W*H) — 1 = selected, 0 = not
let hasSelection = false;
let selStartX = -1, selStartY = -1;
let lassoPoints = [];

const selectionCanvas = document.getElementById("selection-canvas");
const selectionCtx = selectionCanvas.getContext("2d");

// ════════════════════════════════════════════════════════════
// TEST HOOKS — exposed only in development for E2E automation
// ════════════════════════════════════════════════════════════
function exposeTestHooks() {
  Object.defineProperty(window, '__PIXEL_SIZE__', {
    get: () => PIXEL_SIZE,
  });
  Object.defineProperty(window, '__SELECTION_STATE__', {
    get: () => ({
      hasSelection,
      width: CANVAS_W,
      height: CANVAS_H,
      selectedCount: selectionMask ? selectionMask.reduce((a, b) => a + b, 0) : 0,
      maskSum: selectionMask ? selectionMask.reduce((a, b) => a + b, 0) : 0,
      floatingOffset: { ...floatingOffset },
    }),
  });
  window.__getPixel__ = (x, y) => {
    const px = activeLayerPixels();
    const i = (y * CANVAS_W + x) * 4;
    return { r: px[i], g: px[i + 1], b: px[i + 2], a: px[i + 3] };
  };
  window.__LAYER_STATE__ = {
    get: () => ({
      activeLayer: project.activeLayer,
      layerCount: project.layers.length,
      layerNames: project.layers.map((l) => l.name),
      layerVisibilities: project.layers.map((l) => l.visible),
      layerOpacities: project.layers.map((l) => l.opacity),
    }),
    getPixelAtLayer: (x, y, layerIndex = project.activeLayer) => {
      const px = project.frames[project.activeFrame].layerPixels[layerIndex];
      const i = (y * CANVAS_W + x) * 4;
      return { r: px[i], g: px[i + 1], b: px[i + 2], a: px[i + 3] };
    },
    setActiveLayer: (idx) => {
      if (idx >= 0 && idx < project.layers.length) {
        project.activeLayer = idx;
        renderLayerList();
        updateStatusBar();
      }
    },
  };
  window.__getCompositedPixel__ = (x, y) => {
    return getPixel(x, y);
  };
  window.__FRAME_STATE__ = {
    get: () => ({
      frameCount: project.frames.length,
      activeFrame: project.activeFrame,
      fps: project.fps,
      onionSkin: project.onionSkin,
      isPlaying: isPlaying,
    }),
    getPixelAtFrame: (x, y, frameIdx, layerIdx) => {
      const fi = frameIdx ?? project.activeFrame;
      const li = layerIdx ?? project.activeLayer;
      const px = project.frames[fi].layerPixels[li];
      const i = (y * CANVAS_W + x) * 4;
      return { r: px[i], g: px[i + 1], b: px[i + 2], a: px[i + 3] };
    },
  };
  window.__TRANSFORM__ = {
    flipH: () => flipHorizontal(),
    flipV: () => flipVertical(),
    rotate: () => rotate90CW(),
    shift: (dx, dy, wrap = false, allFrames = false) => shiftContent(dx, dy, wrap, allFrames),
  };
  window.__resetProject__ = () => {
    initProject(64, 64);
    currentTool = 'pencil';
    S.currentColor = { r: 255, g: 0, b: 255, a: 255 };
    isDrawing = false;
    lastX = -1;
    lastY = -1;
    shapeStartX = -1;
    shapeStartY = -1;
    shapeSnapshot = null;
    selectionMask = null;
    hasSelection = false;
    selStartX = -1;
    selStartY = -1;
    lassoPoints = [];
    floatingPixels = null;
    floatingOffset = { x: 0, y: 0 };
    isMovingSelection = false;
    moveStartX = 0;
    moveStartY = 0;
    moveOriginOffset = { x: 0, y: 0 };
    aiGenCounter = 0;
    _batchRemaining = 0;
    _batchParams = null;
    undoStack = [];
    redoStack = [];
    clearOverlay();
    clearSelection();
    renderLayerList();
    renderTimeline();
    render();
    zoomFit();          // a fresh project shows the whole canvas
    updateUndoRedoButtons();
    document.querySelectorAll('.dock-btn').forEach((b) => b.classList.remove('active'));
    const pencilBtn = document.getElementById('btn-pencil');
    if (pencilBtn) pencilBtn.classList.add('active');
    updateToolStatus();
    const importDlg = document.getElementById('import-seq-dialog');
    if (importDlg) importDlg.style.display = 'none';
    updateStatusBar();
    document.dispatchEvent(new CustomEvent('pixeliate:reset'));   // the Créer tab resets its own state
  };
  // Palette helpers for E2E tests
  window.__PALETTE__ = {
    getColors: () => {
      const swatches = document.querySelectorAll('#color-grid .color-swatch');
      return Array.from(swatches).map(sw => sw.dataset.color || sw.title || '');
    },
    setColors: (hexes) => setPaletteColors(hexes),
    resetPalette: () => buildPalette(),
    getActiveColor: () => rgbToHex(S.currentColor.r, S.currentColor.g, S.currentColor.b),
    quantize: () => quantizeToPalette(),
  };
  // Export helpers for E2E tests
  window.__EXPORT__ = {
    sheetJson: (opts) => buildSheetJson(opts),
    png: () => {
      const tmp = document.createElement('canvas');
      tmp.width = CANVAS_W;
      tmp.height = CANVAS_H;
      const tmpCtx = tmp.getContext('2d');
      tmpCtx.putImageData(compositedData, 0, 0);
      return tmp.toDataURL('image/png');
    },
    gif: async () => {
      // Return frame count and dimensions for verification
      return {
        frameCount: project.frames.length,
        width: CANVAS_W,
        height: CANVAS_H,
      };
    },
    sheet: () => {
      const layout = document.querySelector('input[name="sheet-layout"]:checked')?.value || 'per-tag';
      const scale = parseInt(document.getElementById('sheet-scale')?.value || '1') || 1;
      let cols, rows;
      const fw = CANVAS_W;
      const fh = CANVAS_H;
      const usePerTag = layout === 'per-tag' && project.tags.length > 0;
      if (layout === 'horizontal' || (layout === 'per-tag' && project.tags.length === 0)) {
        cols = project.frames.length;
        rows = 1;
      } else if (usePerTag) {
        rows = project.tags.length;
        cols = Math.max(...project.tags.map(t => t.end - t.start + 1));
      } else {
        cols = Math.ceil(Math.sqrt(project.frames.length));
        rows = Math.ceil(project.frames.length / cols);
      }
      return { cols, rows, sheetW: cols * fw * scale, sheetH: rows * fh * scale, frameCount: project.frames.length };
    },
  };
  // AI helpers for E2E tests
  window.__AI__ = {
    isModelLoaded: () => modelLoaded,
    // Trigger a fast 1-step generation and return a promise that resolves
    // when the generate_result event fires. Returns { ok, layerCount, activeLayer, layerName }.
    generate: (prompt = 'test pixel art', steps = 1, useLCM = false) => {
      return new Promise(async (resolve, reject) => {
        // Set up a one-shot listener for the result
        const { listen } = await import('@tauri-apps/api/event');
        const unlisten = await listen('generate_result', (event) => {
          unlisten();
          const payload = event.payload || {};
          if (payload.error || !payload.ok) {
            resolve({ ok: false, error: payload.error || 'unknown' });
            return;
          }
          const result = payload.result;
          if (result?.status === 'ok') {
            // Give the UI a tick to process the result (addLayer, render)
            setTimeout(() => {
              resolve({
                ok: true,
                layerCount: project.layers.length,
                activeLayer: project.activeLayer,
                layerName: project.layers[project.activeLayer]?.name,
                seed: result.seed,
              });
            }, 200);
          } else {
            resolve({ ok: false, error: result?.message || 'generation failed' });
          }
        });
        // Set the prompt and steps
        const promptEl = document.getElementById('prompt-input');
        if (promptEl) promptEl.value = prompt;
        const stepsEl = document.getElementById('steps-input');
        if (stepsEl) stepsEl.value = String(steps);
        // When useLCM is true, inject LCM-LoRA + low guidance for fast coherent generation
        if (useLCM) {
          // Temporarily override guidance for LCM (needs ~1.0-2.0)
          const guidanceEl = document.getElementById('guidance-input');
          if (guidanceEl) {
            window.__AI__._savedGuidance = guidanceEl.value;
            guidanceEl.value = '1.5';
          }
          // Inject LCM-LoRA into the selected LoRAs via a monkey-patch
          window.__AI__._injectLCM = true;
        }
        // Trigger generate
        try {
          await generateArt();
        } catch (err) {
          unlisten();
          resolve({ ok: false, error: String(err) });
        }
      });
    },
    // Trigger inpaint with current mask/selection and return a promise
    // that resolves when doInpaint() completes.
    inpaint: (prompt = 'test pixel art', steps = 1) => {
      return (async () => {
        const promptEl = document.getElementById('prompt-input');
        if (promptEl) promptEl.value = prompt;
        const stepsEl = document.getElementById('steps-input');
        if (stepsEl) stepsEl.value = String(steps);
        try {
          await doInpaint();
          return { ok: true };
        } catch (err) {
          return { ok: false, error: String(err) };
        }
      })();
    },
    // Check if there's an inpaint mask or selection
    hasInpaintTarget: () => hasMask() || hasSelection,
    // Get mask pixel count (how many pixels are masked, including selection-derived)
    maskPixelCount: () => {
      // Count painted mask pixels
      let count = 0;
      for (let i = 3; i < maskPixels.length; i += 4) {
        if (maskPixels[i] > 0) count++;
      }
      // If no painted mask but selection exists, count selection pixels
      if (count === 0 && hasSelection && selectionMask) {
        for (let i = 0; i < selectionMask.length; i++) {
          if (selectionMask[i]) count++;
        }
      }
      return count;
    },
  };
}

// Symmetry mode state
let symmetryMode = 0; // 0 = off, 1 = horizontal, 2 = vertical, 3 = both

// ── Undo/Redo (active layer + active frame scoped) ──────────
const MAX_HISTORY = 50;
let undoStack = [];
let redoStack = [];

function snapshotPixels() {
  return new Uint8ClampedArray(activeLayerPixels());
}

/**
 * Capture the pixels an undo entry covers.
 *   scope = undefined                  → active layer of the active frame (classic)
 *   scope = { layer, frames: [idx…] } → those frames of that layer
 * The second form lets a single undo step cover a whole animation.
 */
function captureScope(scope) {
  if (!scope) return { type: "pixels", data: snapshotPixels() };
  const data = [];
  for (const fi of scope.frames) {
    const frame = project.frames[fi];
    if (!frame || !frame.layerPixels[scope.layer]) continue;
    data.push({ frame: fi, data: new Uint8ClampedArray(frame.layerPixels[scope.layer]) });
  }
  return { type: "layerFrames", scope: { layer: scope.layer, frames: scope.frames.slice() }, data };
}

function applyUndoEntry(entry) {
  if (entry && entry.type === "layerFrames") {
    for (const item of entry.data) {
      const frame = project.frames[item.frame];
      if (frame && frame.layerPixels[entry.scope.layer]) {
        frame.layerPixels[entry.scope.layer].set(item.data);
      }
    }
    return;
  }
  if (entry && entry.data) activeLayerPixels().set(entry.data);
}

function pushUndo(scope) {
  undoStack.push(captureScope(scope));
  if (undoStack.length > MAX_HISTORY) undoStack.shift();
  redoStack = [];
  updateUndoRedoButtons();
}

function undo() {
  if (undoStack.length === 0) return;
  const prev = undoStack.pop();
  if (prev.type === "full") {
    redoStack.push({ type: "full", state: captureFullState() });
    restoreFullState(prev.state);
  } else {
    redoStack.push(captureScope(prev.scope));
    applyUndoEntry(prev);
  }
  render();
  updateUndoRedoButtons();
}

function redo() {
  if (redoStack.length === 0) return;
  const next = redoStack.pop();
  if (next.type === "full") {
    undoStack.push({ type: "full", state: captureFullState() });
    restoreFullState(next.state);
  } else {
    undoStack.push(captureScope(next.scope));
    applyUndoEntry(next);
  }
  render();
  updateUndoRedoButtons();
}

/**
 * A whole-project step (retouch: a new layer, a canvas enlarged). The entry keeps the state BEFORE the change;
 * undo puts it back (layers, size, pixels of every frame) and redo takes the state again.
 */
function captureFullState() {
  return {
    w: CANVAS_W,
    h: CANVAS_H,
    layers: project.layers.map((l) => ({ ...l })),
    activeLayer: project.activeLayer,
    frames: project.frames.map((f) => f.layerPixels.map((b) => new Uint8ClampedArray(b))),
  };
}

function restoreFullState(s) {
  CANVAS_W = s.w;
  CANVAS_H = s.h;
  project.layers.splice(0, project.layers.length, ...s.layers.map((l) => ({ ...l })));
  project.frames.forEach((f, i) => {
    f.layerPixels = s.frames[i].map((b) => new Uint8ClampedArray(b));
  });
  project.activeLayer = Math.max(0, Math.min(s.activeLayer, project.layers.length - 1));
  resizeCanvases(CANVAS_W, CANVAS_H);
  if (maskData && (maskData.width !== CANVAS_W || maskData.height !== CANVAS_H)) {
    maskData = ctx.createImageData(CANVAS_W, CANVAS_H);
    maskPixels = maskData.data;
  }
  if (selectionMask && selectionMask.length !== CANVAS_W * CANVAS_H) {
    selectionMask = null;
    hasSelection = false;
  }
  renderLayerList();
  renderTimeline();
  updateStatusBar();
}

function pushFullUndo() {
  undoStack.push({ type: "full", state: captureFullState() });
  if (undoStack.length > MAX_HISTORY) undoStack.shift();
  redoStack = [];
  updateUndoRedoButtons();
}

function updateUndoRedoButtons() {
  document.getElementById("btn-undo").disabled = undoStack.length === 0;
  document.getElementById("btn-redo").disabled = redoStack.length === 0;
}

// ── Canvas resize ───────────────────────────────────────────

// Resize a single buffer, preserving old pixels (top-left aligned)
function resizeBuffer(oldBuf, oldW, oldH, newW, newH) {
  const newBuf = new Uint8ClampedArray(newW * newH * 4);
  for (let y = 0; y < Math.min(oldH, newH); y++) {
    for (let x = 0; x < Math.min(oldW, newW); x++) {
      const oldIdx = (y * oldW + x) * 4;
      const newIdx = (y * newW + x) * 4;
      newBuf[newIdx] = oldBuf[oldIdx];
      newBuf[newIdx + 1] = oldBuf[oldIdx + 1];
      newBuf[newIdx + 2] = oldBuf[oldIdx + 2];
      newBuf[newIdx + 3] = oldBuf[oldIdx + 3];
    }
  }
  return newBuf;
}

function resizeCanvas(newW, newH) {
  pushUndo();
  resizeCanvasData(newW, newH);
}

/** The canvas becomes newW x newH, without an undo step (the caller pushes one). */
function resizeCanvasData(newW, newH) {
  const oldW = CANVAS_W;
  const oldH = CANVAS_H;
  CANVAS_W = newW;
  CANVAS_H = newH;

  // Resize every layer buffer in every frame
  for (const frame of project.frames) {
    frame.layerPixels = frame.layerPixels.map(buf =>
      resizeBuffer(buf, oldW, oldH, newW, newH)
    );
  }

  // Resize mask
  if (maskData) {
    const oldMask = new Uint8ClampedArray(maskPixels);
    maskData = ctx.createImageData(newW, newH);
    maskPixels = maskData.data;
    const resizedMask = resizeBuffer(oldMask, oldW, oldH, newW, newH);
    maskPixels.set(resizedMask);
  }

  resizeCanvases(newW, newH);
  render();
  updateCanvasInfo();
  log(t('log.canvas_resized', { w: newW, h: newH }));
}

function updateCanvasInfo() {
  document.getElementById("canvas-info").textContent = `${CANVAS_W}×${CANVAS_H} — ${PIXEL_SIZE}x`;
  document.getElementById("status-size").textContent = `${CANVAS_W}×${CANVAS_H}`;
  document.getElementById("status-zoom").textContent = t('statusbar.zoom', { zoom: PIXEL_SIZE });
  updateStatusBar();
}

// ── Zoom & Pan ──────────────────────────────────────────────

function applyZoom() {
  canvas.style.width = CANVAS_W * PIXEL_SIZE + "px";
  canvas.style.height = CANVAS_H * PIXEL_SIZE + "px";
  overlayCanvas.style.width = CANVAS_W * PIXEL_SIZE + "px";
  overlayCanvas.style.height = CANVAS_H * PIXEL_SIZE + "px";
  selectionCanvas.style.width = CANVAS_W * PIXEL_SIZE + "px";
  selectionCanvas.style.height = CANVAS_H * PIXEL_SIZE + "px";
  const qualityCanvas = document.getElementById("quality-overlay-canvas");
  if (qualityCanvas) {
    qualityCanvas.style.width = CANVAS_W * PIXEL_SIZE + "px";
    qualityCanvas.style.height = CANVAS_H * PIXEL_SIZE + "px";
  }
  ctx.imageSmoothingEnabled = false;
  overlayCtx.imageSmoothingEnabled = false;
  selectionCtx.imageSmoothingEnabled = false;
  updateCanvasInfo();
}

function setZoom(size, manual = true) {
  PIXEL_SIZE = Math.max(1, Math.min(32, size));
  if (manual) _zoomAuto = false;
  applyZoom();
}

// The canvas scrolls inside #canvas-scroll; #canvas-area is only its frame.
function canvasScrollEl() {
  return document.getElementById("canvas-scroll") || document.getElementById("canvas-area");
}

function zoomFit() {
  const area = canvasScrollEl();
  const availW = area.clientWidth - 80;
  const availH = area.clientHeight - 80;
  const fitW = Math.floor(availW / CANVAS_W);
  const fitH = Math.floor(availH / CANVAS_H);
  _zoomAuto = true;
  setZoom(Math.max(1, Math.min(fitW, fitH, 32)), false);
}

// ── Inpaint mask helpers ────────────────────────────────────

function getMaskCanvas() {
  if (!maskCanvas) {
    maskCanvas = document.createElement("canvas");
    maskCanvas.width = CANVAS_W;
    maskCanvas.height = CANVAS_H;
    maskCtx = maskCanvas.getContext("2d");
    maskCtx.imageSmoothingEnabled = false;
  }
  return maskCanvas;
}

function clearMask() {
  for (let i = 0; i < maskPixels.length; i += 4) {
    maskPixels[i] = 0;
    maskPixels[i + 1] = 0;
    maskPixels[i + 2] = 0;
    maskPixels[i + 3] = 0;
  }
}

function hasMask() {
  for (let i = 3; i < maskPixels.length; i += 4) {
    if (maskPixels[i] > 0) return true;
  }
  return false;
}

function setMaskPixel(x, y) {
  if (x < 0 || x >= CANVAS_W || y < 0 || y >= CANVAS_H) return;
  const idx = (y * CANVAS_W + x) * 4;
  maskPixels[idx] = 255;
  maskPixels[idx + 1] = 0;
  maskPixels[idx + 2] = 0;
  maskPixels[idx + 3] = 255;
}

function drawMaskLine(x0, y0, x1, y1) {
  const dx = Math.abs(x1 - x0);
  const dy = Math.abs(y1 - y0);
  const sx = x0 < x1 ? 1 : -1;
  const sy = y0 < y1 ? 1 : -1;
  let err = dx - dy;
  let x = x0, y = y0;
  while (true) {
    setMaskPixel(x, y);
    if (x === x1 && y === y1) break;
    const e2 = 2 * err;
    if (e2 > -dy) { err -= dy; x += sx; }
    if (e2 < dx) { err += dx; y += sy; }
  }
}

// ── Color: imported from color-picker.js ────────────────────
// All color functions (hsvToRgb, rgbToHex, setColorFromHex, etc.)
// and state (currentColor, currentHue/Sat/Val) now live in color-picker.js.
// We keep backward-compatible references for the rest of main.js.

import {
  hsvToRgb, rgbToHsv, rgbToHex, hexToRgb,
  updateColorFromHsv, setColorFromRgb, setColorFromHex,
  buildPalette, setupColorPickerListeners, addRecentColor,
} from './color-picker.js';
import { S } from './state.js';

// currentColor is now S.currentColor — provide backward-compat alias
function getCurrentColor() { return S.currentColor; }
function setCurrentColor(c) { S.currentColor = c; }

// ── Palette is now in color-picker.js ───────────────────────

// ── Pixel operations (active layer) ─────────────────────────

function setPixel(x, y, color) {
  if (x < 0 || x >= CANVAS_W || y < 0 || y >= CANVAS_H) return;
  const px = activeLayerPixels();
  const idx = (y * CANVAS_W + x) * 4;
  px[idx] = color.r;
  px[idx + 1] = color.g;
  px[idx + 2] = color.b;
  px[idx + 3] = color.a;
}

function getPixel(x, y) {
  // Read from composited pixels (so eyedropper sees all visible layers)
  if (x < 0 || x >= CANVAS_W || y < 0 || y >= CANVAS_H) return { r: 0, g: 0, b: 0, a: 0 };
  const idx = (y * CANVAS_W + x) * 4;
  return {
    r: compositedPixels[idx],
    g: compositedPixels[idx + 1],
    b: compositedPixels[idx + 2],
    a: compositedPixels[idx + 3],
  };
}

function clearCanvas() {
  pushUndo();
  const px = activeLayerPixels();
  for (let i = 0; i < px.length; i += 4) {
    px[i] = 0;
    px[i + 1] = 0;
    px[i + 2] = 0;
    px[i + 3] = 0;
  }
  render();
}

// Composite all visible layers of the active frame into compositedPixels
function compositeFrame() {
  const frame = project.frames[project.activeFrame];
  const layerCount = project.layers.length;
  // Start fully transparent
  compositedPixels.fill(0);

  // Iterate bottom-to-top: last layer in array = bottom = drawn first
  for (let li = layerCount - 1; li >= 0; li--) {
    const layer = project.layers[li];
    if (!layer.visible) continue;
    const layerPx = frame.layerPixels[li];
    const opacity = layer.opacity;
    const blendMode = layer.blendMode || "normal";

    for (let p = 0; p < compositedPixels.length; p += 4) {
      const srcA = (layerPx[p + 3] / 255) * opacity;
      if (srcA === 0) continue;
      const inv = 1 - srcA;
      // Apply blend mode to get the source color
      const [bR, bG, bB] = applyBlend(blendMode, layerPx[p], layerPx[p + 1], layerPx[p + 2], compositedPixels[p], compositedPixels[p + 1], compositedPixels[p + 2]);
      compositedPixels[p]     = bR * srcA + compositedPixels[p]     * inv;
      compositedPixels[p + 1] = bG * srcA + compositedPixels[p + 1] * inv;
      compositedPixels[p + 2] = bB * srcA + compositedPixels[p + 2] * inv;
      compositedPixels[p + 3] = Math.max(compositedPixels[p + 3] / 255, srcA) * 255;
    }
  }
}

let showGrid = false;
let showTilePreview = false;

function render() {
  compositeFrame();
  ctx.putImageData(compositedData, 0, 0);
  // Overlay inpaint mask as semi-transparent red
  if (currentTool === "inpaint") {
    const mc = getMaskCanvas();
    maskCtx.putImageData(maskData, 0, 0);
    ctx.save();
    ctx.globalAlpha = 0.5;
    ctx.drawImage(mc, 0, 0);
    ctx.restore();
  }
  // Render tile preview (3×3 tiling to verify seamlessness)
  if (showTilePreview) {
    renderTilePreview();
  }
  // Grid overlay (on canvas via CSS-less approach: draw on a grid canvas)
  renderGridOverlay();
  // Render preview + timeline thumbs
  renderPreview();
  renderFrameThumbnails();
}

function renderTilePreview() {
  const tc = document.getElementById("tile-preview-canvas");
  if (!tc) return;
  tc.width = CANVAS_W * 3;
  tc.height = CANVAS_H * 3;
  const tctx = tc.getContext("2d");
  tctx.clearRect(0, 0, tc.width, tc.height);
  // Draw the composited image 9 times in a 3×3 grid
  for (let ty = 0; ty < 3; ty++) {
    for (let tx = 0; tx < 3; tx++) {
      tctx.putImageData(compositedData, tx * CANVAS_W, ty * CANVAS_H);
    }
  }
}

function renderGridOverlay() {
  const gridCanvas = document.getElementById("grid-canvas");
  if (!gridCanvas) return;
  if (!showGrid || PIXEL_SIZE < 4) {
    gridCanvas.style.display = "none";
    return;
  }
  gridCanvas.style.display = "block";
  const gctx = gridCanvas.getContext("2d");
  gridCanvas.width = CANVAS_W * PIXEL_SIZE;
  gridCanvas.height = CANVAS_H * PIXEL_SIZE;
  gctx.clearRect(0, 0, gridCanvas.width, gridCanvas.height);
  gctx.strokeStyle = "rgba(255, 255, 255, 0.15)";
  gctx.lineWidth = 1;
  for (let x = 0; x <= CANVAS_W; x++) {
    gctx.beginPath();
    gctx.moveTo(x * PIXEL_SIZE + 0.5, 0);
    gctx.lineTo(x * PIXEL_SIZE + 0.5, gridCanvas.height);
    gctx.stroke();
  }
  for (let y = 0; y <= CANVAS_H; y++) {
    gctx.beginPath();
    gctx.moveTo(0, y * PIXEL_SIZE + 0.5);
    gctx.lineTo(gridCanvas.width, y * PIXEL_SIZE + 0.5);
    gctx.stroke();
  }
}

function renderPreview() {
  const pw = Math.min(96, Math.max(32, CANVAS_W * 2));
  const scale = Math.floor(pw / CANVAS_W);
  const dispW = CANVAS_W * scale;
  const dispH = CANVAS_H * scale;
  previewCanvas.style.width = dispW + "px";
  previewCanvas.style.height = dispH + "px";
  previewCtx.putImageData(compositedData, 0, 0);

  // Draw viewport indicator if canvas is scrollable and zoomed in
  const area = canvasScrollEl();
  if (area && PIXEL_SIZE > 2) {
    const wrapper = document.getElementById("canvas-wrapper");
    const canvasOnScreenW = CANVAS_W * PIXEL_SIZE;
    const canvasOnScreenH = CANVAS_H * PIXEL_SIZE;
    const visibleW = area.clientWidth - 80;
    const visibleH = area.clientHeight - 80;

    // Only draw viewport rect if the canvas is bigger than the viewport
    if (canvasOnScreenW > visibleW || canvasOnScreenH > visibleH) {
      const viewPxW = Math.min(canvasOnScreenW, visibleW);
      const viewPxH = Math.min(canvasOnScreenH, visibleH);
      const scrollX = area.scrollLeft;
      const scrollY = area.scrollTop;

      // Convert to preview canvas coordinates
      const rectX = (scrollX / PIXEL_SIZE) * scale;
      const rectY = (scrollY / PIXEL_SIZE) * scale;
      const rectW = (viewPxW / PIXEL_SIZE) * scale;
      const rectH = (viewPxH / PIXEL_SIZE) * scale;

      previewCtx.strokeStyle = "#e94560";
      previewCtx.lineWidth = 1;
      previewCtx.strokeRect(rectX + 0.5, rectY + 0.5, rectW, rectH);
    }
  }
}

// Click preview to navigate
previewCanvas.addEventListener("mousedown", (e) => {
  const rect = previewCanvas.getBoundingClientRect();
  const scale = rect.width / CANVAS_W;
  const px = (e.clientX - rect.left) / scale;
  const py = (e.clientY - rect.top) / scale;
  // Center the main canvas on this pixel
  const area = canvasScrollEl();
  const targetX = px * PIXEL_SIZE - area.clientWidth / 2 + 40;
  const targetY = py * PIXEL_SIZE - area.clientHeight / 2 + 40;
  area.scrollTo({ left: targetX, top: targetY, behavior: "smooth" });
});

function clearOverlay() {
  overlayCtx.clearRect(0, 0, CANVAS_W, CANVAS_H);
}

function renderOverlayWithShape(x0, y0, x1, y1, tool) {
  clearOverlay();
  const fillShape = document.getElementById("fill-shape").checked;
  const c = S.currentColor;
  overlayCtx.fillStyle = `rgba(${c.r},${c.g},${c.b},0.6)`;
  overlayCtx.strokeStyle = `rgba(${c.r},${c.g},${c.b},0.9)`;

  if (tool === "line") {
    drawLineOnCtx(overlayCtx, x0, y0, x1, y1);
  } else if (tool === "rect") {
    const rx = Math.min(x0, x1);
    const ry = Math.min(y0, y1);
    const rw = Math.abs(x1 - x0);
    const rh = Math.abs(y1 - y0);
    if (fillShape) {
      overlayCtx.fillRect(rx, ry, rw + 1, rh + 1);
    } else {
      overlayCtx.strokeRect(rx + 0.5, ry + 0.5, rw, rh);
    }
  } else if (tool === "ellipse") {
    const cx = (x0 + x1) / 2;
    const cy = (y0 + y1) / 2;
    const rx = Math.abs(x1 - x0) / 2;
    const ry = Math.abs(y1 - y0) / 2;
    overlayCtx.beginPath();
    overlayCtx.ellipse(cx, cy, rx, ry, 0, 0, Math.PI * 2);
    if (fillShape) overlayCtx.fill();
    else overlayCtx.stroke();
  }
}

function drawLineOnCtx(c, x0, y0, x1, y1) {
  const dx = Math.abs(x1 - x0);
  const dy = Math.abs(y1 - y0);
  const sx = x0 < x1 ? 1 : -1;
  const sy = y0 < y1 ? 1 : -1;
  let err = dx - dy;
  let x = x0, y = y0;
  while (true) {
    c.fillRect(x, y, 1, 1);
    if (x === x1 && y === y1) break;
    const e2 = 2 * err;
    if (e2 > -dy) { err -= dy; x += sx; }
    if (e2 < dx) { err += dx; y += sy; }
  }
}

// Bresenham line — no gaps when drawing fast
function drawLine(x0, y0, x1, y1, color) {
  const dx = Math.abs(x1 - x0);
  const dy = Math.abs(y1 - y0);
  const sx = x0 < x1 ? 1 : -1;
  const sy = y0 < y1 ? 1 : -1;
  let err = dx - dy;
  let x = x0, y = y0;
  while (true) {
    setPixel(x, y, color);
    if (x === x1 && y === y1) break;
    const e2 = 2 * err;
    if (e2 > -dy) { err -= dy; x += sx; }
    if (e2 < dx) { err += dx; y += sy; }
  }
}

// Flood fill — scanline
function floodFill(startX, startY, fillColor) {
  // Read directly from the active layer buffer (NOT compositedPixels via
  // getPixel) so that our setPixel writes are immediately visible.  The old
  // code called getPixel which reads the stale composited buffer, causing the
  // same pixel to be pushed onto the stack forever → unbounded OOM.
  const px = activeLayerPixels();
  const idx0 = (startY * CANVAS_W + startX) * 4;
  const tR = px[idx0], tG = px[idx0 + 1], tB = px[idx0 + 2], tA = px[idx0 + 3];
  if (tR === fillColor.r && tG === fillColor.g &&
      tB === fillColor.b && tA === fillColor.a) return;

  const stack = [[startX, startY]];
  const visited = new Uint8ClampedArray(CANVAS_W * CANVAS_H);
  while (stack.length > 0) {
    const [x, y] = stack.pop();
    if (x < 0 || x >= CANVAS_W || y < 0 || y >= CANVAS_H) continue;
    const mi = y * CANVAS_W + x;
    if (visited[mi]) continue;
    const pi = mi * 4;
    if (px[pi] !== tR || px[pi + 1] !== tG || px[pi + 2] !== tB || px[pi + 3] !== tA) continue;
    visited[mi] = 1;
    px[pi] = fillColor.r;
    px[pi + 1] = fillColor.g;
    px[pi + 2] = fillColor.b;
    px[pi + 3] = fillColor.a;
    stack.push([x + 1, y], [x - 1, y], [x, y + 1], [x, y - 1]);
  }
  render();
}

// Draw filled rectangle directly on pixels
function drawRect(x0, y0, x1, y1, color, filled) {
  const rx = Math.min(x0, x1);
  const ry = Math.min(y0, y1);
  const rw = Math.abs(x1 - x0);
  const rh = Math.abs(y1 - y0);
  if (filled) {
    for (let y = ry; y <= ry + rh; y++) {
      for (let x = rx; x <= rx + rw; x++) {
        setPixel(x, y, color);
      }
    }
  } else {
    // Top + bottom
    for (let x = rx; x <= rx + rw; x++) {
      setPixel(x, ry, color);
      setPixel(x, ry + rh, color);
    }
    // Left + right
    for (let y = ry; y <= ry + rh; y++) {
      setPixel(rx, y, color);
      setPixel(rx + rw, y, color);
    }
  }
}

// Draw ellipse outline on pixels (midpoint algorithm)
function drawEllipse(x0, y0, x1, y1, color, filled) {
  const cx = Math.round((x0 + x1) / 2);
  const cy = Math.round((y0 + y1) / 2);
  const rx = Math.max(1, Math.round(Math.abs(x1 - x0) / 2));
  const ry = Math.max(1, Math.round(Math.abs(y1 - y0) / 2));

  if (filled) {
    for (let y = -ry; y <= ry; y++) {
      for (let x = -rx; x <= rx; x++) {
        if ((x * x) / (rx * rx) + (y * y) / (ry * ry) <= 1) {
          setPixel(cx + x, cy + y, color);
        }
      }
    }
  } else {
    // Plot points on ellipse boundary
    for (let angle = 0; angle < 360; angle += 0.5) {
      const rad = angle * Math.PI / 180;
      const px = Math.round(cx + rx * Math.cos(rad));
      const py = Math.round(cy + ry * Math.sin(rad));
      setPixel(px, py, color);
    }
  }
}

// ════════════════════════════════════════════════════════════
// SELECTION TOOLS
// ════════════════════════════════════════════════════════════

function createSelectionMask() {
  return new Uint8ClampedArray(CANVAS_W * CANVAS_H);
}

// Floating selection content (for cut/copy/move)
let floatingPixels = null; // Uint8ClampedArray(W*H*4) or null
let floatingOffset = { x: 0, y: 0 };

function clearSelection() {
  hasSelection = false;
  selectionMask = null;
  floatingPixels = null;
  floatingOffset = { x: 0, y: 0 };
  renderSelectionOverlay();
}

function selectAll() {
  selectionMask = createSelectionMask();
  selectionMask.fill(1);
  hasSelection = true;
  renderSelectionOverlay();
}

/** Invert the current selection (selected↔unselected). */
function invertSelection() {
  if (!selectionMask) {
    // No current selection → invert = select all
    selectAll();
    return;
  }
  for (let i = 0; i < selectionMask.length; i++) {
    selectionMask[i] = selectionMask[i] ? 0 : 1;
  }
  hasSelection = true;
  renderSelectionOverlay();
  log(t('log.selection_inverted'), "info");
}

/** Grow (dilate) selection by `amount` pixels (1-8-4 connectivity). */
function growSelection(amount = 1) {
  if (!selectionMask) {
    log(t('log.no_selection_grow'), "warning");
    return;
  }
  const src = new Uint8ClampedArray(selectionMask);
  const w = CANVAS_W, h = CANVAS_H;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (src[y * w + x]) continue;
      // Check 4-neighbours within `amount` distance
      for (let dy = -amount; dy <= amount; dy++) {
        let hit = false;
        for (let dx = -amount; dx <= amount; dx++) {
          const nx = x + dx, ny = y + dy;
          if (nx < 0 || nx >= w || ny < 0 || ny >= h) continue;
          if (src[ny * w + nx]) { hit = true; break; }
        }
        if (hit) { selectionMask[y * w + x] = 1; break; }
      }
    }
  }
  hasSelection = true;
  renderSelectionOverlay();
  log(t('log.selection_grew', { n: amount }), "info");
}

/** Shrink (erode) selection by `amount` pixels. */
function shrinkSelection(amount = 1) {
  if (!selectionMask) {
    log(t('log.no_selection_shrink'), "warning");
    return;
  }
  const src = new Uint8ClampedArray(selectionMask);
  const w = CANVAS_W, h = CANVAS_H;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (!src[y * w + x]) continue;
      let surrounded = true;
      for (let dy = -amount; dy <= amount && surrounded; dy++) {
        for (let dx = -amount; dx <= amount; dx++) {
          const nx = x + dx, ny = y + dy;
          if (nx < 0 || nx >= w || ny < 0 || ny >= h) { surrounded = false; break; }
          if (!src[ny * w + nx]) { surrounded = false; break; }
        }
      }
      selectionMask[y * w + x] = surrounded ? 1 : 0;
    }
  }
  // If the mask became empty, keep the original (shrink too much is bad UX)
  let count = 0;
  for (let i = 0; i < selectionMask.length; i++) if (selectionMask[i]) count++;
  if (count === 0) {
    selectionMask = src;
    log(t('log.shrink_would_empty'), "warning");
    return;
  }
  hasSelection = true;
  renderSelectionOverlay();
  log(t('log.selection_shrank', { n: amount }), "info");
}

/** Feather selection edges by `amount` pixels (1px Gaussian-like blur). */
function featherSelection(amount = 1) {
  if (!selectionMask) {
    log(t('log.no_selection_feather'), "warning");
    return;
  }
  // 3x3 box blur applied `amount` times
  let src = new Uint8ClampedArray(selectionMask);
  const w = CANVAS_W, h = CANVAS_H;
  for (let pass = 0; pass < amount; pass++) {
    const dst = new Uint8ClampedArray(w * h);
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        let sum = 0, count = 0;
        for (let dy = -1; dy <= 1; dy++) {
          for (let dx = -1; dx <= 1; dx++) {
            const nx = x + dx, ny = y + dy;
            if (nx < 0 || nx >= w || ny < 0 || ny >= h) continue;
            sum += src[ny * w + nx];
            count++;
          }
        }
        dst[y * w + x] = sum > count / 2 ? 1 : 0;
      }
    }
    src = dst;
  }
  selectionMask = src;
  hasSelection = true;
  renderSelectionOverlay();
  log(t('log.selection_feathered', { n: amount }), "info");
}

/** Get pixel index in selection mask */
function selIdx(x, y) {
  if (x < 0 || x >= CANVAS_W || y < 0 || y >= CANVAS_H) return -1;
  return y * CANVAS_W + x;
}

/** Rectangular selection */
function rectSelect(x0, y0, x1, y1) {
  selectionMask = createSelectionMask();
  const xMin = Math.max(0, Math.min(x0, x1));
  const xMax = Math.min(CANVAS_W - 1, Math.max(x0, x1));
  const yMin = Math.max(0, Math.min(y0, y1));
  const yMax = Math.min(CANVAS_H - 1, Math.max(y0, y1));
  const shape = document.getElementById("sel-shape")?.value || "rect";

  if (shape === "ellipse") {
    // Elliptical selection — center + radius from bounding box
    const cx = (xMin + xMax) / 2;
    const cy = (yMin + yMax) / 2;
    const rx = (xMax - xMin) / 2;
    const ry = (yMax - yMin) / 2;
    if (rx === 0 || ry === 0) return;
    const rx2 = rx * rx, ry2 = ry * ry;
    for (let y = yMin; y <= yMax; y++) {
      for (let x = xMin; x <= xMax; x++) {
        const dx = (x + 0.5) - cx;
        const dy = (y + 0.5) - cy;
        if ((dx * dx) / rx2 + (dy * dy) / ry2 <= 1) {
          selectionMask[selIdx(x, y)] = 1;
        }
      }
    }
  } else {
    for (let y = yMin; y <= yMax; y++) {
      for (let x = xMin; x <= xMax; x++) {
        selectionMask[selIdx(x, y)] = 1;
      }
    }
  }
  hasSelection = true;
  renderSelectionOverlay();
}

/** Fixed-size selection centered on (cx, cy). Shape + size from panel. */
function fixedSizeSelect(cx, cy) {
  const w = parseInt(document.getElementById("sel-w")?.value) || 16;
  const h = parseInt(document.getElementById("sel-h")?.value) || 16;
  const shape = document.getElementById("sel-shape")?.value || "rect";
  selectionMask = createSelectionMask();
  const xMin = Math.max(0, Math.floor(cx - w / 2));
  const xMax = Math.min(CANVAS_W - 1, Math.floor(cx + (w - 1) / 2));
  const yMin = Math.max(0, Math.floor(cy - h / 2));
  const yMax = Math.min(CANVAS_H - 1, Math.floor(cy + (h - 1) / 2));

  if (shape === "ellipse") {
    const ccx = (xMin + xMax) / 2;
    const ccy = (yMin + yMax) / 2;
    const rx = (xMax - xMin) / 2;
    const ry = (yMax - yMin) / 2;
    if (rx > 0 && ry > 0) {
      const rx2 = rx * rx, ry2 = ry * ry;
      for (let y = yMin; y <= yMax; y++) {
        for (let x = xMin; x <= xMax; x++) {
          const dx = (x + 0.5) - ccx;
          const dy = (y + 0.5) - ccy;
          if ((dx * dx) / rx2 + (dy * dy) / ry2 <= 1) {
            selectionMask[selIdx(x, y)] = 1;
          }
        }
      }
    }
  } else {
    for (let y = yMin; y <= yMax; y++) {
      for (let x = xMin; x <= xMax; x++) {
        selectionMask[selIdx(x, y)] = 1;
      }
    }
  }
  hasSelection = true;
  renderSelectionOverlay();
}

/** Lasso selection from a list of polygon points */
function lassoSelect(points) {
  if (points.length < 3) return;
  selectionMask = createSelectionMask();
  // Scanline polygon fill
  let yMin = CANVAS_H, yMax = 0;
  for (const p of points) {
    if (p.y < yMin) yMin = p.y;
    if (p.y > yMax) yMax = p.y;
  }
  yMin = Math.max(0, yMin);
  yMax = Math.min(CANVAS_H - 1, yMax);
  for (let y = yMin; y <= yMax; y++) {
    const intersections = [];
    for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
      const yi = points[i].y, yj = points[j].y;
      if ((yi <= y && yj > y) || (yj <= y && yi > y)) {
        const x = points[i].x + (y - yi) / (yj - yi) * (points[j].x - points[i].x);
        intersections.push(x);
      }
    }
    intersections.sort((a, b) => a - b);
    for (let k = 0; k < intersections.length; k += 2) {
      const xStart = Math.max(0, Math.ceil(intersections[k]));
      const xEnd = Math.min(CANVAS_W - 1, Math.floor(intersections[k + 1] || intersections[k]));
      for (let x = xStart; x <= xEnd; x++) {
        selectionMask[selIdx(x, y)] = 1;
      }
    }
  }
  hasSelection = true;
  renderSelectionOverlay();
}

/** Magic wand — flood-fill select all connected pixels similar to target */
function magicWandSelect(startX, startY, tolerance) {
  tolerance = tolerance !== undefined ? tolerance : 20;
  selectionMask = createSelectionMask();
  const px = activeLayerPixels();
  const startIdx = (startY * CANVAS_W + startX) * 4;
  const tr = px[startIdx], tg = px[startIdx + 1], tb = px[startIdx + 2], ta = px[startIdx + 3];
  const visited = new Uint8ClampedArray(CANVAS_W * CANVAS_H);
  const stack = [[startX, startY]];
  while (stack.length > 0) {
    const [x, y] = stack.pop();
    const si = selIdx(x, y);
    if (si < 0 || visited[si]) continue;
    visited[si] = 1;
    const pi = si * 4;
    const dr = px[pi] - tr, dg = px[pi + 1] - tg, db = px[pi + 2] - tb, da = px[pi + 3] - ta;
    const dist = Math.sqrt(dr * dr + dg * dg + db * db + da * da);
    if (dist > tolerance) continue;
    selectionMask[si] = 1;
    stack.push([x + 1, y], [x - 1, y], [x, y + 1], [x, y - 1]);
  }
  hasSelection = true;
  renderSelectionOverlay();
}

/** Render the selection overlay with marching ants */
let marchingAntsOffset = 0;
function renderSelectionOverlay() {
  selectionCtx.clearRect(0, 0, CANVAS_W, CANVAS_H);
  if (!hasSelection || !selectionMask) {
    selectionCanvas.style.display = "none";
    return;
  }
  selectionCanvas.style.display = "block";
  // Draw selection as semi-transparent with dashed border pattern
  // We use an ImageData approach: mark selected pixels
  const imgData = selectionCtx.createImageData(CANVAS_W, CANVAS_H);
  for (let i = 0; i < selectionMask.length; i++) {
    if (selectionMask[i]) {
      // Check if it's a border pixel (any neighbor not selected)
      const x = i % CANVAS_W;
      const y = Math.floor(i / CANVAS_W);
      const left = x > 0 ? selectionMask[i - 1] : 0;
      const right = x < CANVAS_W - 1 ? selectionMask[i + 1] : 0;
      const up = y > 0 ? selectionMask[i - CANVAS_W] : 0;
      const down = y < CANVAS_H - 1 ? selectionMask[i + CANVAS_W] : 0;
      const isBorder = !left || !right || !up || !down;
      const p = i * 4;
      if (isBorder) {
        // Marching ants effect: alternate black/white on border pixels
        const phase = (x + y + marchingAntsOffset) % 8 < 4;
        imgData.data[p] = phase ? 255 : 0;
        imgData.data[p + 1] = phase ? 255 : 0;
        imgData.data[p + 2] = phase ? 255 : 0;
        imgData.data[p + 3] = 255;
      } else {
        imgData.data[p] = 100;
        imgData.data[p + 1] = 150;
        imgData.data[p + 2] = 255;
        imgData.data[p + 3] = 40;
      }
    }
  }
  selectionCtx.putImageData(imgData, 0, 0);
}

// Animate marching ants
setInterval(() => {
  if (hasSelection) {
    marchingAntsOffset = (marchingAntsOffset + 1) % 8;
    renderSelectionOverlay();
  }
}, 150);

// ════════════════════════════════════════════════════════════
// SELECTION OPERATIONS (real pixels)
// ════════════════════════════════════════════════════════════

/** Delete all pixels inside the current selection */
function deleteSelectionContents() {
  if (!hasSelection || !selectionMask) return;
  pushUndo();
  const px = activeLayerPixels();
  for (let i = 0; i < selectionMask.length; i++) {
    if (selectionMask[i]) {
      const p = i * 4;
      px[p] = 0;
      px[p + 1] = 0;
      px[p + 2] = 0;
      px[p + 3] = 0;
    }
  }
  render();
}

/** Capture the selected pixels into a floating buffer */
function copySelection() {
  if (!hasSelection || !selectionMask) return;
  floatingPixels = new Uint8ClampedArray(CANVAS_W * CANVAS_H * 4);
  floatingOffset = { x: 0, y: 0 };
  const px = activeLayerPixels();
  for (let i = 0; i < selectionMask.length; i++) {
    if (selectionMask[i]) {
      const p = i * 4;
      floatingPixels[p] = px[p];
      floatingPixels[p + 1] = px[p + 1];
      floatingPixels[p + 2] = px[p + 2];
      floatingPixels[p + 3] = px[p + 3];
    }
  }
}

/** Capture selected pixels and clear the source */
function cutSelection() {
  copySelection();
  deleteSelectionContents();
}

/** Paste floating pixels into the active layer, offset from original position */
function pasteSelection() {
  if (!floatingPixels) return;
  pushUndo();
  const px = activeLayerPixels();
  // floatingPixels was captured at the time copySelection() ran, using the
  // ORIGINAL mask layout (every pixel that was 1 in the mask at capture time).
  // We paste every non-transparent floating pixel at its original position
  // + floatingOffset, NOT by iterating the (possibly shifted) selectionMask.
  for (let y = 0; y < CANVAS_H; y++) {
    for (let x = 0; x < CANVAS_W; x++) {
      const srcP = (y * CANVAS_W + x) * 4;
      if (floatingPixels[srcP + 3] === 0) continue; // skip transparent
      const tx = x + floatingOffset.x;
      const ty = y + floatingOffset.y;
      if (tx < 0 || tx >= CANVAS_W || ty < 0 || ty >= CANVAS_H) continue;
      const dstP = (ty * CANVAS_W + tx) * 4;
      px[dstP] = floatingPixels[srcP];
      px[dstP + 1] = floatingPixels[srcP + 1];
      px[dstP + 2] = floatingPixels[srcP + 2];
      px[dstP + 3] = floatingPixels[srcP + 3];
    }
  }
  render();
}

/** Shift the selectionMask by (dx, dy). Entries that move off-canvas are dropped. */
function shiftSelectionMask(dx, dy) {
  if (!selectionMask) return;
  const oldMask = selectionMask;
  const newMask = createSelectionMask();
  for (let y = 0; y < CANVAS_H; y++) {
    for (let x = 0; x < CANVAS_W; x++) {
      if (oldMask[y * CANVAS_W + x]) {
        const tx = x + dx;
        const ty = y + dy;
        if (tx >= 0 && tx < CANVAS_W && ty >= 0 && ty < CANVAS_H) {
          newMask[ty * CANVAS_W + tx] = 1;
        }
      }
    }
  }
  selectionMask = newMask;
  renderSelectionOverlay();
}

/** Move the selection content by (dx,dy) pixels */
function moveSelection(dx, dy) {
  if (!hasSelection || !selectionMask) return;
  // First move: capture floating pixels from current layer at current mask pos
  if (!floatingPixels) copySelection();
  // Clear the OLD content (at the current mask position, before shifting)
  deleteSelectionContents();
  // Update the floating offset
  floatingOffset.x += dx;
  floatingOffset.y += dy;
  // Paste the captured pixels at the new offset
  pasteSelection();
  // Shift the mask to follow the content
  shiftSelectionMask(dx, dy);
}

/** Move selection content by an absolute pixel delta via mouse drag.
 *  Called on each mousemove during a right-drag to provide smooth dragging. */
function dragSelection(totalDx, totalDy) {
  if (!hasSelection || !selectionMask) return;
  // Reset to original captured state and apply total delta
  if (!floatingPixels) copySelection();
  // Clear current content (at current mask position)
  deleteSelectionContents();
  floatingOffset.x = totalDx;
  floatingOffset.y = totalDy;
  pasteSelection();
}

/** Check if a pixel is in the current selection (or no selection = everything selectable) */
function isInSelection(x, y) {
  if (!hasSelection || !selectionMask) return true;
  const si = selIdx(x, y);
  if (si < 0) return false;
  return selectionMask[si] === 1;
}

// ════════════════════════════════════════════════════════════
// TRANSFORM (flip, rotate, shift)
// ════════════════════════════════════════════════════════════

function flipHorizontal() {
  pushUndo();
  const px = activeLayerPixels();
  const buf = new Uint8ClampedArray(px);
  for (let y = 0; y < CANVAS_H; y++) {
    for (let x = 0; x < CANVAS_W; x++) {
      const src = (y * CANVAS_W + (CANVAS_W - 1 - x)) * 4;
      const dst = (y * CANVAS_W + x) * 4;
      px[dst] = buf[src];
      px[dst + 1] = buf[src + 1];
      px[dst + 2] = buf[src + 2];
      px[dst + 3] = buf[src + 3];
    }
  }
  render();
  renderLayerList();
}

function flipVertical() {
  pushUndo();
  const px = activeLayerPixels();
  const buf = new Uint8ClampedArray(px);
  for (let y = 0; y < CANVAS_H; y++) {
    const srcY = CANVAS_H - 1 - y;
    for (let x = 0; x < CANVAS_W; x++) {
      const src = (srcY * CANVAS_W + x) * 4;
      const dst = (y * CANVAS_W + x) * 4;
      px[dst] = buf[src];
      px[dst + 1] = buf[src + 1];
      px[dst + 2] = buf[src + 2];
      px[dst + 3] = buf[src + 3];
    }
  }
  render();
  renderLayerList();
}

function rotate90CW() {
  pushUndo();
  const px = activeLayerPixels();
  const buf = new Uint8ClampedArray(px);
  // Rotate: new[x][y] = old[y][maxH-x], but we swap W/H
  // For simplicity, only rotate within current bounds (square required for clean rotation)
  // We swap coordinates: newX = oldY, newY = CANVAS_W - 1 - oldX
  const newW = CANVAS_H;
  const newH = CANVAS_W;
  for (let y = 0; y < newH; y++) {
    for (let x = 0; x < newW; x++) {
      const srcX = CANVAS_W - 1 - y;
      const srcY = x;
      const src = (srcY * CANVAS_W + srcX) * 4;
      const dst = (y * newW + x) * 4;
      if (src >= 0 && src < buf.length) {
        px[dst] = buf[src];
        px[dst + 1] = buf[src + 1];
        px[dst + 2] = buf[src + 2];
        px[dst + 3] = buf[src + 3];
      }
    }
  }
  // If non-square, we need to resize the canvas
  if (CANVAS_W !== CANVAS_H) {
    resizeCanvases(newW, newH);
    // Re-create pixel buffers for all layers in all frames
    for (const frame of project.frames) {
      for (let li = 0; li < frame.layerPixels.length; li++) {
        const oldBuf = frame.layerPixels[li];
        // This shouldn't happen in the simple case — just clear
        if (li !== project.activeLayer) {
          frame.layerPixels[li] = new Uint8ClampedArray(newW * newH * 4);
        }
      }
    }
    CANVAS_W = newW;
    CANVAS_H = newH;
  }
  render();
  renderLayerList();
  renderTimeline();
  updateCanvasInfo();
}

function shiftContent(dx, dy, wrap, allFrames) {
  pushUndo();
  const framesToShift = allFrames ? project.frames : [project.frames[project.activeFrame]];
  for (const frame of framesToShift) {
    const px = frame.layerPixels[project.activeLayer];
    const buf = new Uint8ClampedArray(px);
    for (let y = 0; y < CANVAS_H; y++) {
      for (let x = 0; x < CANVAS_W; x++) {
        let srcX = x - dx;
        let srcY = y - dy;
        if (wrap) {
          srcX = ((srcX % CANVAS_W) + CANVAS_W) % CANVAS_W;
          srcY = ((srcY % CANVAS_H) + CANVAS_H) % CANVAS_H;
        } else {
          if (srcX < 0 || srcX >= CANVAS_W || srcY < 0 || srcY >= CANVAS_H) {
            const di = (y * CANVAS_W + x) * 4;
            px[di] = 0; px[di + 1] = 0; px[di + 2] = 0; px[di + 3] = 0;
            continue;
          }
        }
        const si = (srcY * CANVAS_W + srcX) * 4;
        const di = (y * CANVAS_W + x) * 4;
        px[di] = buf[si];
        px[di + 1] = buf[si + 1];
        px[di + 2] = buf[si + 2];
        px[di + 3] = buf[si + 3];
      }
    }
  }
  render();
  renderLayerList();
}

// ════════════════════════════════════════════════════════════
// SYMMETRY MODE
// ════════════════════════════════════════════════════════════

function toggleSymmetry() {
  symmetryMode = (symmetryMode + 1) % 4;
  const labels = [t('symmetry.off'), t('symmetry.horizontal'), t('symmetry.vertical'), t('symmetry.both')];
  const btn = document.getElementById("btn-symmetry");
  if (btn) {
    btn.classList.toggle("symmetry-active", symmetryMode > 0);
    btn.title = `${t('menu.image.symmetry')}: ${labels[symmetryMode]} (X)`;
  }
  log(t('log.symmetry_mode', { mode: labels[symmetryMode] }));
}

/** Apply symmetry when setting a pixel */
function setPixelWithSymmetry(x, y, color) {
  setPixel(x, y, color);
  if (symmetryMode >= 1) {
    // Horizontal mirror
    setPixel(CANVAS_W - 1 - x, y, color);
  }
  if (symmetryMode >= 2) {
    // Vertical mirror
    setPixel(x, CANVAS_H - 1 - y, color);
  }
  if (symmetryMode >= 3) {
    // Both
    setPixel(CANVAS_W - 1 - x, CANVAS_H - 1 - y, color);
  }
}

/** Apply symmetry when drawing a line */
function drawLineWithSymmetry(x0, y0, x1, y1, color) {
  drawLine(x0, y0, x1, y1, color);
  if (symmetryMode >= 1) drawLine(CANVAS_W - 1 - x0, y0, CANVAS_W - 1 - x1, y1, color);
  if (symmetryMode >= 2) drawLine(x0, CANVAS_H - 1 - y0, x1, CANVAS_H - 1 - y1, color);
  if (symmetryMode >= 3) drawLine(CANVAS_W - 1 - x0, CANVAS_H - 1 - y0, CANVAS_W - 1 - x1, CANVAS_H - 1 - y1, color);
}

// ════════════════════════════════════════════════════════════
// COLOR REPLACE
// ════════════════════════════════════════════════════════════

function doColorReplace(fromColor, toColor, tolerance) {
  pushUndo();
  tolerance = tolerance !== undefined ? tolerance : 10;
  const px = activeLayerPixels();
  for (let p = 0; p < px.length; p += 4) {
    if (px[p + 3] === 0) continue; // skip transparent
    // If within selection, only replace there
    const idx = p / 4;
    const x = idx % CANVAS_W;
    const y = Math.floor(idx / CANVAS_W);
    if (hasSelection && !isInSelection(x, y)) continue;
    const dr = px[p] - fromColor.r;
    const dg = px[p + 1] - fromColor.g;
    const db = px[p + 2] - fromColor.b;
    const dist = Math.sqrt(dr * dr + dg * dg + db * db);
    if (dist <= tolerance) {
      px[p] = toColor.r;
      px[p + 1] = toColor.g;
      px[p + 2] = toColor.b;
      // Keep alpha
    }
  }
  render();
  log(t('log.color_replace'), "success");
}

// ════════════════════════════════════════════════════════════
// OUTLINE EFFECT
// ════════════════════════════════════════════════════════════

function addOutline(outlineColor) {
  pushUndo();
  const px = activeLayerPixels();
  const buf = new Uint8ClampedArray(px);
  for (let y = 0; y < CANVAS_H; y++) {
    for (let x = 0; x < CANVAS_W; x++) {
      const idx = (y * CANVAS_W + x) * 4;
      // If this pixel is transparent, check if any neighbor is opaque
      if (buf[idx + 3] === 0) {
        let hasOpaqueNeighbor = false;
        for (let dy = -1; dy <= 1; dy++) {
          for (let dx = -1; dx <= 1; dx++) {
            if (dx === 0 && dy === 0) continue;
            const nx = x + dx, ny = y + dy;
            if (nx < 0 || nx >= CANVAS_W || ny < 0 || ny >= CANVAS_H) continue;
            const nidx = (ny * CANVAS_W + nx) * 4;
            if (buf[nidx + 3] > 0) { hasOpaqueNeighbor = true; break; }
          }
          if (hasOpaqueNeighbor) break;
        }
        if (hasOpaqueNeighbor) {
          px[idx] = outlineColor.r;
          px[idx + 1] = outlineColor.g;
          px[idx + 2] = outlineColor.b;
          px[idx + 3] = 255;
        }
      }
    }
  }
  render();
  log(t('log.outline_added'), "success");
}

// ════════════════════════════════════════════════════════════
// DITHERING
// ════════════════════════════════════════════════════════════

// 4x4 Bayer matrix for ordered dithering
const BAYER_4X4 = [
  [ 0,  8,  2, 10],
  [12,  4, 14,  6],
  [ 3, 11,  1,  9],
  [15,  7, 13,  5],
];

function applyDithering(method, palette) {
  pushUndo();
  const px = activeLayerPixels();
  // Collect palette colors as RGB
  const colors = palette || getCurrentPaletteColors();
  if (colors.length < 2) {
    log(t('log.dither_need_colors'), "error");
    return;
  }

  if (method === "floyd-steinberg") {
    // Floyd-Steinberg error diffusion
    const buf = new Float32Array(px.length);
    for (let i = 0; i < px.length; i += 4) {
      buf[i] = px[i]; buf[i + 1] = px[i + 1]; buf[i + 2] = px[i + 2]; buf[i + 3] = px[i + 3];
    }
    for (let y = 0; y < CANVAS_H; y++) {
      for (let x = 0; x < CANVAS_W; x++) {
        const idx = (y * CANVAS_W + x) * 4;
        if (buf[idx + 3] === 0) continue;
        const oldR = buf[idx], oldG = buf[idx + 1], oldB = buf[idx + 2];
        const newColor = findNearestColor(oldR, oldG, oldB, colors);
        buf[idx] = newColor.r; buf[idx + 1] = newColor.g; buf[idx + 2] = newColor.b;
        const errR = oldR - newColor.r, errG = oldG - newColor.g, errB = oldB - newColor.b;
        // Distribute error to neighbors
        const distribute = (dx, dy, factor) => {
          const nx = x + dx, ny = y + dy;
          if (nx < 0 || nx >= CANVAS_W || ny < 0 || ny >= CANVAS_H) return;
          const ni = (ny * CANVAS_W + nx) * 4;
          if (buf[ni + 3] === 0) return;
          buf[ni] += errR * factor; buf[ni + 1] += errG * factor; buf[ni + 2] += errB * factor;
        };
        distribute(1, 0, 7 / 16); distribute(-1, 1, 3 / 16);
        distribute(0, 1, 5 / 16); distribute(1, 1, 1 / 16);
      }
    }
    for (let i = 0; i < px.length; i++) px[i] = Math.max
  } else {
    // Bayer ordered dithering
    for (let y = 0; y < CANVAS_H; y++) {
      for (let x = 0; x < CANVAS_W; x++) {
        const idx = (y * CANVAS_W + x) * 4;
        if (px[idx + 3] === 0) continue;
        const threshold = (BAYER_4X4[y % 4][x % 4] / 16 - 0.5) * 48;
        const r = Math.max(0, Math.min(255, px[idx] + threshold));
        const g = Math.max(0, Math.min(255, px[idx + 1] + threshold));
        const b = Math.max(0, Math.min(255, px[idx + 2] + threshold));
        const c = findNearestColor(r, g, b, colors);
        px[idx] = c.r; px[idx + 1] = c.g; px[idx + 2] = c.b;
      }
    }
  }
  render();
  log(t('log.dither_applied', { method, colors: colors.length }), "success");
}

function findNearestColor(r, g, b, colors) {
  let best = colors[0], bestDist = Infinity;
  for (const c of colors) {
    const dr = c.r - r, dg = c.g - g, db = c.b - b;
    const d = dr * dr + dg * dg + db * db;
    if (d < bestDist) { bestDist = d; best = c; }
  }
  return best;
}

function getCurrentPaletteColors() {
  const swatches = document.querySelectorAll("#color-grid .color-swatch");
  const colors = [];
  swatches.forEach(sw => {
    const hex = sw.dataset.color || sw.style.background;
    if (hex) colors.push(hexToRgb(hex));
  });
  if (colors.length === 0) {
    // Default to a simple grayscale palette
    colors.push({ r: 0, g: 0, b: 0, a: 255 }, { r: 255, g: 255, b: 255, a: 255 });
  }
  return colors;
}

// ── Palette save/load/quantize ──────────────────────────────

function savePalette() {
  const swatches = document.querySelectorAll("#color-grid .color-swatch");
  const hexes = [];
  swatches.forEach(sw => {
    if (sw.dataset.color) hexes.push(sw.dataset.color);
  });
  if (hexes.length === 0) { log(t('log.no_palette_save'), "error"); return; }

  // Build GIMP palette format (.gpl)
  let gpl = "GIMP Palette\n#\n";
  for (const hex of hexes) {
    const c = hexToRgb(hex);
    gpl += `${String(c.r).padStart(3)} ${String(c.g).padStart(3)} ${String(c.b).padStart(3)}\t${hex}\n`;
  }

  const blob = new Blob([gpl], { type: "text/plain" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.download = `pixeliate_palette_${Date.now()}.gpl`;
  link.href = url;
  link.click();
  URL.revokeObjectURL(url);
  log(t('log.palette_saved', { count: hexes.length }), "success");
}

function loadPalette() {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = ".gpl,.pal,.hex,.txt";
  input.addEventListener("change", (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (ev) => {
      const text = ev.target.result;
      const hexes = [];
      // Try GIMP palette format: "R G B\tname"
      const lines = text.split("\n");
      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed || trimmed.startsWith("#") || trimmed.startsWith("GIMP")) continue;
        const parts = trimmed.split(/\s+/);
        const r = parseInt(parts[0]), g = parseInt(parts[1]), b = parseInt(parts[2]);
        if (!isNaN(r) && !isNaN(g) && !isNaN(b)) {
          hexes.push("#" + [r, g, b].map(v => v.toString(16).padStart(2, "0")).join(""));
        }
      }
      // Also try plain hex format
      if (hexes.length === 0) {
        for (const line of lines) {
          const m = line.trim().match(/^#?[0-9a-fA-F]{6}$/);
          if (m) hexes.push(m[0].startsWith("#") ? m[0] : "#" + m[0]);
        }
      }
      if (hexes.length > 0) {
        setPaletteColors(hexes);
        log(t('log.palette_loaded', { file: file.name, count: hexes.length }), "success");
      } else {
        log(t('log.palette_parse_failed'), "error");
      }
    };
    reader.readAsText(file);
  });
  input.click();
}

function setPaletteColors(hexes) {
  const grid = document.getElementById("color-grid");
  if (!grid) return;
  grid.innerHTML = "";
  hexes.forEach(hex => {
    const sw = document.createElement("div");
    sw.className = "color-swatch";
    sw.style.background = hex;
    sw.dataset.color = hex;
    sw.title = hex;
    sw.addEventListener("click", () => {
      const c = hexToRgb(hex);
      setColorFromRgb(c.r, c.g, c.b);
    });
    grid.appendChild(sw);
  });
}

// Quantize active layer to current palette
function quantizeToPalette() {
  pushUndo();
  const px = activeLayerPixels();
  const colors = getCurrentPaletteColors();
  for (let p = 0; p < px.length; p += 4) {
    if (px[p + 3] === 0) continue;
    const c = findNearestColor(px[p], px[p + 1], px[p + 2], colors);
    px[p] = c.r; px[p + 1] = c.g; px[p + 2] = c.b;
  }
  render();
  log(t('log.quantized', { count: colors.length }), "success");
}

// ════════════════════════════════════════════════════════════
// GIF EXPORT (uses gif.js library loaded inline)
// ════════════════════════════════════════════════════════════

async function exportGIF() {
  if (project.frames.length < 1) {
    log(t('log.no_frames_export'), "error");
    return;
  }
  log(t('log.exporting_gif', { count: project.frames.length }));

  try {
    // Dynamically import gif.js from CDN
    const scriptUrl = "https://cdn.jsdelivr.net/npm/gif.js@0.2.0/dist/gif.js";
    // Check if already loaded
    if (typeof GIF === "undefined") {
      await new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = scriptUrl;
        script.onload = resolve;
        script.onerror = () => reject(new Error("Failed to load gif.js"));
        document.head.appendChild(script);
      });
    }

    const gif = new GIF({
      workers: 2,
      quality: 1,
      workerScript: "https://cdn.jsdelivr.net/npm/gif.js@0.2.0/dist/gif.worker.js",
      transparent: 0x00000000,
    });

    // Render each frame to a temp canvas
    for (let i = 0; i < project.frames.length; i++) {
      const tc = document.createElement("canvas");
      tc.width = CANVAS_W;
      tc.height = CANVAS_H;
      const tctx = tc.getContext("2d");
      tctx.imageSmoothingEnabled = false;
      // Composite this frame
      const buf = new Uint8ClampedArray(CANVAS_W * CANVAS_H * 4);
      compositeFrameInto(buf, i);
      const imgData = new ImageData(new Uint8ClampedArray(buf), CANVAS_W, CANVAS_H);
      tctx.putImageData(imgData, 0, 0);
      // Calculate frame delay
      const frame = project.frames[i];
      const fps = activeTagIdx >= 0 ? project.tags[activeTagIdx].fps : project.fps;
      const delay = (frame && frame.duration && frame.duration > 0)
        ? frame.duration
        : 1000 / fps;
      gif.addFrame(tc, { delay: delay, dispose: 2 });
    }

    gif.on("progress", (p) => {
      log(t('log.gif_encoding', { pct: Math.round(p * 100) }));
    });

    gif.on("finished", async (blob) => {
      const ts = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
      const saved = await saveBlobWithDialog(
        blob,
        `pixeliate_${CANVAS_W}x${CANVAS_H}_${project.frames.length}f_${ts}.gif`,
        [{ description: "Animated GIF", accept: {"image/gif": [".gif"]}}]
      );
      if (saved) log('✅ ' + t('log.gif_exported', { w: CANVAS_W, h: CANVAS_H, count: project.frames.length }), "success");
    });

    gif.render();
  } catch (err) {
    log(t('log.gif_error', { error: err }), "error");
    console.error(err);
  }
}

// ── Mouse handling ──────────────────────────────────────────

// State for right-drag selection move
let isMovingSelection = false;
let moveStartX = 0;
let moveStartY = 0;
let moveOriginOffset = { x: 0, y: 0 };

function getPixelCoords(e) {
  const rect = canvas.getBoundingClientRect();
  const x = Math.floor((e.clientX - rect.left) / PIXEL_SIZE);
  const y = Math.floor((e.clientY - rect.top) / PIXEL_SIZE);
  return { x, y };
}

canvas.addEventListener("mousedown", (e) => {
  // Right-click (button 2) on a selection tool: start dragging the selection
  if (e.button === 2 && hasSelection && selectionMask &&
      (currentTool === "rect-select" || currentTool === "lasso" || currentTool === "magic-wand")) {
    e.preventDefault();
    isMovingSelection = true;
    const { x, y } = getPixelCoords(e);
    moveStartX = x;
    moveStartY = y;
    // Capture floating pixels once, remember the offset at drag start
    if (!floatingPixels) copySelection();
    moveOriginOffset = { ...floatingOffset };
    return;
  }

  // Left-click only for normal drawing
  if (e.button !== 0) return;

  isDrawing = true;
  const { x, y } = getPixelCoords(e);
  lastX = x;
  lastY = y;

  if (currentTool === "pencil") {
    pushUndo();
    setPixelWithSymmetry(x, y, S.currentColor);
    render();
  } else if (currentTool === "eraser") {
    pushUndo();
    setPixelWithSymmetry(x, y, { r: 0, g: 0, b: 0, a: 0 });
    render();
  } else if (currentTool === "fill") {
    pushUndo();
    floodFill(x, y, S.currentColor);
  } else if (currentTool === "eyedropper") {
    const c = getPixel(x, y);
    if (c.a > 0) {
      setColorFromRgb(c.r, c.g, c.b);
      addRecentColor(rgbToHex(c.r, c.g, c.b));
    }
  } else if (currentTool === "inpaint") {
    setMaskPixel(x, y);
    render();
  } else if (currentTool === "line" || currentTool === "rect" || currentTool === "ellipse") {
    pushUndo();
    shapeStartX = x;
    shapeStartY = y;
    shapeSnapshot = snapshotPixels();
  } else if (currentTool === "rect-select") {
    const mode = document.getElementById("sel-mode")?.value || "drag";
    if (mode === "fixed") {
      // Single-click creates a fixed-size selection centered on the click
      clearOverlay();
      fixedSizeSelect(x, y);
      const w = parseInt(document.getElementById("sel-w")?.value) || 16;
      const h = parseInt(document.getElementById("sel-h")?.value) || 16;
      const shape = document.getElementById("sel-shape")?.value || "rect";
      log(t('log.selection_created', { shape, w, h, x, y }), "info");
      return;
    }
    selStartX = x;
    selStartY = y;
  } else if (currentTool === "lasso") {
    lassoPoints = [{ x, y }];
  } else if (currentTool === "magic-wand") {
    magicWandSelect(x, y, 25);
  }
  updateStatus(x, y);
});

canvas.addEventListener("mousemove", (e) => {
  const { x, y } = getPixelCoords(e);
  updateStatus(x, y);

  // Right-drag: move selection content smoothly
  if (isMovingSelection) {
    const dx = x - moveStartX;
    const dy = y - moveStartY;
    dragSelection(moveOriginOffset.x + dx, moveOriginOffset.y + dy);
    return;
  }

  if (!isDrawing) return;

  if (currentTool === "pencil") {
    drawLineWithSymmetry(lastX, lastY, x, y, S.currentColor);
    render();
    lastX = x;
    lastY = y;
  } else if (currentTool === "eraser") {
    drawLineWithSymmetry(lastX, lastY, x, y, { r: 0, g: 0, b: 0, a: 0 });
    render();
    lastX = x;
    lastY = y;
  } else if (currentTool === "inpaint") {
    drawMaskLine(lastX, lastY, x, y);
    render();
    lastX = x;
    lastY = y;
  } else if (currentTool === "line" || currentTool === "rect" || currentTool === "ellipse") {
    // Restore snapshot and show preview overlay
    activeLayerPixels().set(shapeSnapshot);
    render();
    renderOverlayWithShape(shapeStartX, shapeStartY, x, y, currentTool);
  } else if (currentTool === "rect-select") {
    // Show selection preview on overlay
    clearOverlay();
    const rx = Math.min(selStartX, x);
    const ry = Math.min(selStartY, y);
    const rw = Math.abs(x - selStartX);
    const rh = Math.abs(y - selStartY);
    const shape = document.getElementById("sel-shape")?.value || "rect";
    overlayCtx.strokeStyle = "rgba(255,255,255,0.9)";
    overlayCtx.lineWidth = 1;
    overlayCtx.setLineDash([2, 2]);
    if (shape === "ellipse" && rw > 0 && rh > 0) {
      overlayCtx.beginPath();
      overlayCtx.ellipse(rx + rw / 2 + 0.5, ry + rh / 2 + 0.5, rw / 2, rh / 2, 0, 0, Math.PI * 2);
      overlayCtx.stroke();
    } else {
      overlayCtx.strokeRect(rx + 0.5, ry + 0.5, rw, rh);
    }
    overlayCtx.setLineDash([]);
  } else if (currentTool === "lasso") {
    lassoPoints.push({ x, y });
    clearOverlay();
    overlayCtx.strokeStyle = "rgba(255,255,255,0.9)";
    overlayCtx.lineWidth = 1;
    overlayCtx.setLineDash([2, 2]);
    overlayCtx.beginPath();
    overlayCtx.moveTo(lassoPoints[0].x + 0.5, lassoPoints[0].y + 0.5);
    for (const p of lassoPoints) overlayCtx.lineTo(p.x + 0.5, p.y + 0.5);
    overlayCtx.stroke();
    overlayCtx.setLineDash([]);
  }
});

canvas.addEventListener("mouseup", (e) => {
  // Finalize right-drag selection move
  if (isMovingSelection) {
    isMovingSelection = false;
    // The mask needs to shift by the total delta applied during this drag
    // floatingOffset is now the absolute offset from original capture,
    // moveOriginOffset was the offset at the start of this drag.
    const maskDx = floatingOffset.x - moveOriginOffset.x;
    const maskDy = floatingOffset.y - moveOriginOffset.y;
    shiftSelectionMask(maskDx, maskDy);
    return;
  }

  if (isDrawing && (currentTool === "line" || currentTool === "rect" || currentTool === "ellipse")) {
    const { x, y } = getPixelCoords(e);
    clearOverlay();
    // Commit shape to pixels
    const fillShape = document.getElementById("fill-shape").checked;
    if (currentTool === "line") {
      drawLineWithSymmetry(shapeStartX, shapeStartY, x, y, S.currentColor);
    } else if (currentTool === "rect") {
      drawRect(shapeStartX, shapeStartY, x, y, S.currentColor, fillShape);
    } else if (currentTool === "ellipse") {
      drawEllipse(shapeStartX, shapeStartY, x, y, S.currentColor, fillShape);
    }
    render();
    addRecentColor(rgbToHex(S.currentColor.r, S.currentColor.g, S.currentColor.b));
  } else if (isDrawing && currentTool === "rect-select") {
    const { x, y } = getPixelCoords(e);
    clearOverlay();
    rectSelect(selStartX, selStartY, x, y);
  } else if (isDrawing && currentTool === "lasso") {
    clearOverlay();
    if (lassoPoints.length >= 3) lassoSelect(lassoPoints);
    lassoPoints = [];
  }
  isDrawing = false;
  lastX = -1;
  lastY = -1;
});

canvas.addEventListener("mouseleave", () => {
  isDrawing = false;
});

// Suppress context menu on canvas so right-click can be used for selection move
canvas.addEventListener("contextmenu", (e) => {
  e.preventDefault();
});

// ── Zoom (scroll wheel + buttons) ───────────────────────────

canvas.addEventListener("wheel", (e) => {
  e.preventDefault();
  if (e.deltaY < 0) {
    setZoom(PIXEL_SIZE + 1);
  } else {
    setZoom(PIXEL_SIZE - 1);
  }
}, { passive: false });

document.getElementById("btn-zoom-in").addEventListener("click", () => setZoom(PIXEL_SIZE + 1));
document.getElementById("btn-zoom-out").addEventListener("click", () => setZoom(PIXEL_SIZE - 1));
document.getElementById("btn-zoom-fit").addEventListener("click", zoomFit);

// ── Pan (middle-mouse drag) ─────────────────────────────────

let isPanning = false;
let panStartX = 0;
let panStartY = 0;
let panScrollX = 0;
let panScrollY = 0;

document.getElementById("canvas-area").addEventListener("mousedown", (e) => {
  if (e.button === 1 || (e.button === 0 && e.altKey)) {
    e.preventDefault();
    isPanning = true;
    const area = canvasScrollEl();
    panStartX = e.clientX;
    panStartY = e.clientY;
    panScrollX = area.scrollLeft;
    panScrollY = area.scrollTop;
  }
});

document.getElementById("canvas-area").addEventListener("mousemove", (e) => {
  if (isPanning) {
    const area = canvasScrollEl();
    area.scrollLeft = panScrollX - (e.clientX - panStartX);
    area.scrollTop = panScrollY - (e.clientY - panStartY);
  }
});

document.addEventListener("mouseup", () => { isPanning = false; });

// ── Tool buttons ────────────────────────────────────────────

// The tool name shown in the status bar — translated, so it is refreshed
// whenever the language changes.
function updateToolStatus() {
  const el = document.getElementById("status-tool");
  if (el) el.textContent = t('statusbar.tool', { tool: t('tool.' + currentTool) });
}

const tools = ["pencil", "eraser", "fill", "eyedropper", "line", "rect", "ellipse", "inpaint", "rect-select", "lasso", "magic-wand"];
tools.forEach((tool) => {
  const btn = document.getElementById(`btn-${tool}`);
  if (!btn) return;
  btn.addEventListener("click", () => {
    document.querySelectorAll(".dock-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    currentTool = tool;
    updateToolStatus();
    clearOverlay();
    // Clear selection when switching to a non-selection tool
    if (!["rect-select", "lasso", "magic-wand"].includes(tool)) {
      clearSelection();
    }
    // Inpaint button is always visible — works with both painted masks and selections
    const inpaintGoBtn = document.getElementById("btn-inpaint-go");
    inpaintGoBtn.style.display = "inline-block";
    if (tool === "inpaint") {
      log(t('log.tool_inpaint'), "info");
    }
    if (tool === "magic-wand") {
      log(t('log.tool_magic_wand'));
    } else if (tool === "rect-select") {
      log(t('log.tool_rect_select'));
    } else if (tool === "lasso") {
      log(t('log.tool_lasso'));
    }
  });
});

// ── Undo/Redo buttons ───────────────────────────────────────

document.getElementById("btn-undo").addEventListener("click", undo);
document.getElementById("btn-redo").addEventListener("click", redo);

// ── Clear button (now in dock overflow menu) ─────────────────
function dockClearCanvas() {
  clearCanvas();
  log(t('log.canvas_cleared'));
}

// ── Grid toggle ─────────────────────────────────────────────

document.getElementById("btn-grid").addEventListener("click", () => {
  showGrid = !showGrid;
  document.getElementById("btn-grid").classList.toggle("active", showGrid);
  render();
});

// ── Tile preview toggle ─────────────────────────────────

document.getElementById("btn-tile-preview").addEventListener("click", () => {
  showTilePreview = !showTilePreview;
  document.getElementById("btn-tile-preview").classList.toggle("active", showTilePreview);
  const tc = document.getElementById("tile-preview-canvas");
  if (tc) tc.style.display = showTilePreview ? "block" : "none";
  render();
});

// ── Transform buttons (now in dock overflow menu) ───────────
function dockFlipH() { flipHorizontal(); }
function dockFlipV() { flipVertical(); }
function dockRotate() { rotate90CW(); }
function dockShift() {
  document.getElementById("shift-dx").value = 0;
  document.getElementById("shift-dy").value = 0;
  document.getElementById("shift-dialog-overlay").style.display = "flex";
}
function dockColorReplace() {
  const fromHex = prompt(t('prompt.color_from'), "#000000");
  if (!fromHex) return;
  const toHex = prompt(t('prompt.color_to'), rgbToHex(S.currentColor.r, S.currentColor.g, S.currentColor.b));
  if (!toHex) return;
  const tolStr = prompt(t('prompt.tolerance'), "10");
  doColorReplace(hexToRgb(fromHex), hexToRgb(toHex), parseInt(tolStr) || 10);
}
function dockOutline() {
  const hex = prompt(t('prompt.outline_color'), "#000000");
  if (hex) addOutline(hexToRgb(hex));
}
function dockDither() {
  const method = prompt(t('prompt.dither_method'), "bayer");
  if (method) applyDithering(method.toLowerCase().trim(), null);
}
document.getElementById("btn-shift-cancel").addEventListener("click", () => {
  document.getElementById("shift-dialog-overlay").style.display = "none";
});
document.getElementById("btn-shift-go").addEventListener("click", () => {
  const dx = parseInt(document.getElementById("shift-dx").value) || 0;
  const dy = parseInt(document.getElementById("shift-dy").value) || 0;
  const wrap = document.getElementById("shift-wrap").checked;
  const allFrames = document.getElementById("shift-all-frames").checked;
  shiftContent(dx, dy, wrap, allFrames);
  document.getElementById("shift-dialog-overlay").style.display = "none";
  log(t('log.shifted', { dx, dy }) + (wrap ? t('log.shifted_wrap') : '') + (allFrames ? t('log.shifted_all_frames') : ''));
});

// ── Symmetry toggle (now in dock overflow menu) ──────────────
function dockSymmetry() { toggleSymmetry(); }

// ── GIF export (kept — button still exists outside dock) ────
document.getElementById("btn-export-gif").addEventListener("click", exportGIF);

// ── Palette save/load/quantize ──────────────────────────────
document.getElementById("btn-palette-save").addEventListener("click", savePalette);
document.getElementById("btn-palette-load").addEventListener("click", loadPalette);
document.getElementById("btn-palette-quantize").addEventListener("click", quantizeToPalette);

// ── Drag & drop file open ───────────────────────────────────

document.addEventListener("dragover", (e) => {
  e.preventDefault();
  e.stopPropagation();
});

document.addEventListener("drop", (e) => {
  e.preventDefault();
  e.stopPropagation();
  const files = e.dataTransfer?.files;
  if (!files || files.length === 0) return;
  const file = files[0];
  const ext = file.name.split(".").pop().toLowerCase();
  if (ext === "pixial" || ext === "json") {
    // Load project file
    const reader = new FileReader();
    reader.onload = (ev) => {
      try {
        deserializeProject(ev.target.result);
        log(t('log.drag_project_loaded', { file: file.name }), "success");
      } catch (err) {
        log(t('log.drag_load_failed', { error: err }), "error");
      }
    };
    reader.readAsText(file);
  } else if (["png", "jpg", "jpeg", "gif", "bmp", "webp"].includes(ext)) {
    // Import image
    const reader = new FileReader();
    reader.onload = (ev) => {
      const img = new Image();
      img.onload = () => {
        // Scale to fit canvas
        const tmpCanvas = document.createElement("canvas");
        tmpCanvas.width = CANVAS_W;
        tmpCanvas.height = CANVAS_H;
        const tctx = tmpCanvas.getContext("2d");
        tctx.imageSmoothingEnabled = false;
        tctx.drawImage(img, 0, 0, CANVAS_W, CANVAS_H);
        const data = tctx.getImageData(0, 0, CANVAS_W, CANVAS_H);
        pushUndo();
        const px = activeLayerPixels();
        for (let i = 0; i < px.length; i++) px[i] = data.data[i];
        render();
        renderLayerList();
        log(t('log.drag_image_imported', { file: file.name }), "success");
      };
      img.src = ev.target.result;
    };
    reader.readAsDataURL(file);
  }
});

// ── Auto-save / crash recovery ──────────────────────────────

const AUTOSAVE_KEY = "pixeliate_autosave";
const AUTOSAVE_INTERVAL = 30000; // 30 seconds
let autosaveTimer = null;

function autoSave() {
  try {
    const data = serializeProject();
    localStorage.setItem(AUTOSAVE_KEY, JSON.stringify({
      timestamp: Date.now(),
      data: data,
    }));
  } catch (e) {
    // localStorage might be full — silently skip
    console.warn("Autosave failed:", e);
  }
}

function startAutoSave() {
  if (autosaveTimer) clearInterval(autosaveTimer);
  autosaveTimer = setInterval(autoSave, AUTOSAVE_INTERVAL);
}

function checkCrashRecovery() {
  try {
    const saved = localStorage.getItem(AUTOSAVE_KEY);
    if (!saved) return;
    const parsed = JSON.parse(saved);
    const age = Date.now() - parsed.timestamp;
    // Only offer recovery if the autosave is less than 1 hour old
    if (age > 3600000) {
      localStorage.removeItem(AUTOSAVE_KEY);
      return;
    }
    // Ask user if they want to recover.
    // NOTE: use a non-blocking custom dialog — confirm() is modal and
    // freezes the whole app (including the command bus) until answered,
    // which breaks automation and makes the app appear hung.
    const ageSec = Math.round(age / 1000);
    const ageMin = Math.round(ageSec / 60);
    const timeStr = ageMin > 0 ? t("time.min_ago", { n: ageMin }) : t("time.sec_ago", { n: ageSec });
    showRecoveryBanner(parsed, timeStr);
  } catch (e) {
    console.warn("Crash recovery check failed:", e);
  }
}

// ── Canvas Resize dialog ────────────────────────────────────

document.getElementById("btn-resize").addEventListener("click", () => {
  document.getElementById("resize-w").value = CANVAS_W;
  document.getElementById("resize-h").value = CANVAS_H;
  document.getElementById("resize-dialog").style.display = "flex";
});

document.getElementById("resize-cancel").addEventListener("click", () => {
  document.getElementById("resize-dialog").style.display = "none";
});

document.getElementById("resize-apply").addEventListener("click", () => {
  const w = parseInt(document.getElementById("resize-w").value) || 64;
  const h = parseInt(document.getElementById("resize-h").value) || 64;
  resizeCanvas(Math.max(1, Math.min(256, w)), Math.max(1, Math.min(256, h)));
  document.getElementById("resize-dialog").style.display = "none";
});

document.querySelectorAll(".preset-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    document.getElementById("resize-w").value = btn.dataset.w;
    document.getElementById("resize-h").value = btn.dataset.h;
  });
});

// ── PNG Export ─────────────────────────────────────────────

// ── Export / Save with native file dialogs ─────────────────

/**
 * Save a Blob to disk using the native file save dialog (showSaveFilePicker).
 * Falls back to a regular download if the API is not available.
 *
 * @param {Blob} blob - The file data
 * @param {string} suggestedName - Default filename
 * @param {Array<{description, accept}>} types - File type filters
 *                   e.g. [{description: "PNG Image", accept: {"image/png": [".png"]}}]
 * @returns {Promise<boolean>} true if saved successfully
 */
async function saveBlobWithDialog(blob, suggestedName, types = null) {
  // Try the native File System Access API (works in Tauri WebView2 + Chrome/Edge)
  if (window.showSaveFilePicker) {
    try {
      const handle = await window.showSaveFilePicker({
        suggestedName,
        types: types || [{ description: "All Files", accept: {"*/*": [""]}}],
      });
      const writable = await handle.createWritable();
      await writable.write(blob);
      await writable.close();
      return true;
    } catch (err) {
      // User cancelled (AbortError) — don't fall back, just return false
      if (err.name === 'AbortError') return false;
      console.warn("showSaveFilePicker failed, falling back to download:", err);
    }
  }
  // Fallback: regular browser download
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.download = suggestedName;
  link.href = url;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return true;
}

/**
 * Convert a canvas to a Blob.
 */
function canvasToBlob(canvas, type = "image/png", quality = 0.95) {
  return new Promise((resolve) => {
    canvas.toBlob(resolve, type, quality);
  });
}

// ── PNG Export (with scale + format options) ───────────────

async function exportPNG() {
  // Build the export at the selected scale
  const scale = parseInt(document.getElementById("export-scale-select")?.value) || 1;
  const fmt = document.getElementById("export-format-select")?.value || "png";

  // Create temp canvas at native resolution
  const tmp = document.createElement("canvas");
  tmp.width = CANVAS_W;
  tmp.height = CANVAS_H;
  const tmpCtx = tmp.getContext("2d");
  tmpCtx.putImageData(compositedData, 0, 0);

  // Scale up if needed
  let finalC = tmp;
  if (scale > 1) {
    finalC = document.createElement("canvas");
    finalC.width = CANVAS_W * scale;
    finalC.height = CANVAS_H * scale;
    const fctx = finalC.getContext("2d");
    fctx.imageSmoothingEnabled = false;
    fctx.drawImage(tmp, 0, 0, finalC.width, finalC.height);
  }

  const ts = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);

  if (fmt === "bmp") {
    // BMP export
    const blob = await canvasToBlob(finalC, "image/bmp");
    const saved = await saveBlobWithDialog(
      blob,
      `pixeliate_${CANVAS_W}x${CANVAS_H}_${ts}.bmp`,
      [{ description: "Bitmap Image", accept: {"image/bmp": [".bmp"]}}]
    );
    if (saved) log('✅ ' + t('log.exported_bmp', { w: CANVAS_W * scale, h: CANVAS_H * scale }), "success");
  } else if (fmt === "jpg") {
    const blob = await canvasToBlob(finalC, "image/jpeg", 0.95);
    const saved = await saveBlobWithDialog(
      blob,
      `pixeliate_${CANVAS_W}x${CANVAS_H}_${ts}.jpg`,
      [{ description: "JPEG Image", accept: {"image/jpeg": [".jpg", ".jpeg"]}}]
    );
    if (saved) log('✅ ' + t('log.exported_jpeg', { w: CANVAS_W * scale, h: CANVAS_H * scale }), "success");
  } else {
    // PNG (default)
    const blob = await canvasToBlob(finalC, "image/png");
    const saved = await saveBlobWithDialog(
      blob,
      `pixeliate_${CANVAS_W}x${CANVAS_H}_${ts}.png`,
      [{ description: "PNG Image", accept: {"image/png": [".png"]}}]
    );
    if (saved) log('✅ ' + t('log.exported_png', { w: CANVAS_W * scale, h: CANVAS_H * scale }), "success");
  }
}
document.getElementById("btn-export").addEventListener("click", exportPNG);

// ── PNG Import ─────────────────────────────────────────────

document.getElementById("btn-import").addEventListener("click", () => {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = "image/png,image/jpeg,image/gif,image/bmp";
  input.addEventListener("change", (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (ev) => {
      const img = new Image();
      img.onload = () => {
        // Resize canvas to image dimensions (capped at 256)
        const w = Math.min(256, img.width);
        const h = Math.min(256, img.height);
        if (img.width > 256 || img.height > 256) {
          log(t('log.image_size', { w: img.width, h: img.height, w2: w, h2: h }), "warning");
        }
        resizeCanvas(w, h);
        // Draw image to temp canvas, then write to active layer
        const tmp = document.createElement("canvas");
        tmp.width = w;
        tmp.height = h;
        const tmpCtx = tmp.getContext("2d");
        tmpCtx.imageSmoothingEnabled = false;
        tmpCtx.drawImage(img, 0, 0, w, h);
        const imported = tmpCtx.getImageData(0, 0, w, h);
        pushUndo();
        activeLayerPixels().set(imported.data);
        render();
        renderLayerList();
        log(t('log.image_imported', { file: file.name, w, h }), "success");
      };
      img.src = ev.target.result;
    };
    reader.readAsDataURL(file);
  });
  input.click();
});

// ── Status bar ─────────────────────────────────────────────

function updateStatus(x, y) {
  document.getElementById("status-pos").textContent = `X: ${x}, Y: ${y}`;
}

// ── AI log ─────────────────────────────────────────────────

// In-memory log buffer for the frontend
const _frontendLog = [];

function log(msg, type = "") {
  const time = new Date().toLocaleTimeString();
  const line = `[${time}] ${msg}`;
  _frontendLog.push(line);
  if (_frontendLog.length > 500) _frontendLog.shift();
  // Only log errors to console (avoid console.log spam during generation)
  if (type === "error") console.error(line);

  const logEl = document.getElementById("ai-log");
 if (!logEl) return;
  const entry = document.createElement("p");
  entry.className = `log-entry ${type}`;
  entry.style.whiteSpace = "pre-wrap";
  entry.textContent = line;
  logEl.appendChild(entry);
  // Cap log size — remove oldest entries beyond 100 to keep DOM small
  while (logEl.children.length > 100) {
    logEl.removeChild(logEl.firstChild);
  }
  logEl.scrollTop = logEl.scrollHeight;
}

/// Get the full frontend log as text (for debugging / error reports)
function getFrontendLog() {
  return _frontendLog.join("\n");
}

// ── Sidecar stderr bridge ──────────────────────────────────
// Rust emits "sidecar_stderr" events from a background thread that
// continuously drains the Python sidecar's stderr pipe. Without this,
// the pipe buffer fills (~64KB) and Python deadlocks during generation.
//
// IMPORTANT: We do NOT log every stderr line — tqdm progress bars produce
// dozens of lines per second, and creating a DOM element for each would
// freeze the UI. Instead we:
//   1. Filter out tqdm progress bars (they're redundant with our progress bar)
//   2. Batch non-spam lines and flush every 500ms
//   3. Use a single text node instead of per-line DOM elements

let _stderrBuffer = [];
let _stderrFlushTimer = null;

function _flushStderrBuffer() {
  if (_stderrBuffer.length === 0) return;
  const lines = _stderrBuffer.splice(0);
  // Combine ALL batched lines into a single text block with ONE DOM element.
  // This prevents dozens of reflows during generation.
  const text = lines.map(l => `⚙ ${l.text}`).join("\n");
  // Determine type: if any line is an error, mark the whole batch as error
  const hasError = lines.some(l => l.type === "error");
  log(text, hasError ? "error" : "");
}

async function setupStderrListener() {
  try {
    const { listen } = await import("@tauri-apps/api/event");
    await listen("sidecar_stderr", (event) => {
      const raw = String(event.payload || "").trim();
      if (!raw) return;

      // Rust now sends multi-line payloads (rate-limited every 300ms).
      // Split into individual lines for filtering, then batch them.
      const allLines = raw.split("\n");
      for (const line of allLines) {
        const text = line.trim();
        if (!text) continue;

        // Filter out tqdm progress bars — they look like:
        //   "20%|##        |  1/10 [00:04<00:36, 4.92s/it]"
        if (/^\d+%\|/.test(text)) continue;
        // Also filter diffusers progress bars that use carriage returns
        if (/\r.*\|.*\d+\/\d+.*\[/.test(text)) continue;
        // Filter other noisy lines
        if (text.startsWith("Loading pipeline components")) continue;
        if (text.includes("iternorm")) continue;

        // Classify stderr lines for readability
        let type = "";
        if (/error|exception|traceback|failed/i.test(text)) type = "error";

        // Batch into buffer, flush every 500ms to avoid flooding the DOM
        _stderrBuffer.push({ text, type });
      }
      if (_stderrBuffer.length > 0 && !_stderrFlushTimer) {
        _stderrFlushTimer = setTimeout(() => {
          _stderrFlushTimer = null;
          _flushStderrBuffer();
        }, 500);
      }
    });
  } catch (e) {
    console.log("Stderr listener not available:", e);
  }
}

// ── Copy log to clipboard ──────────────────────────────────
async function copyLogToClipboard() {
  const logEl = document.getElementById("ai-log");
  if (!logEl) return;
  const text = logEl.innerText || logEl.textContent || "";
  try {
    await navigator.clipboard.writeText(text);
    log(t('log.log_copied'), "success");
  } catch (e) {
    // Fallback: select the text for manual copy
    const range = document.createRange();
    range.selectNodeContents(logEl);
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
    log(t('log.log_selected'), "success");
  }
}

function setAiStatus(state, text) {
  const dot = document.querySelector(".status-dot");
  const label = document.querySelector(".status-text");
  dot.className = `status-dot ${state}`;
  label.textContent = text;
}

// ── Progress bar ───────────────────────────────────────────

function showProgress() {
  document.getElementById("progress-container").style.display = "flex";
  updateProgress(0, 0);
}

function hideProgress() {
  setTimeout(() => {
    document.getElementById("progress-container").style.display = "none";
  }, 1000);
}

function updateProgress(step, total) {
  const pct = total > 0 ? Math.round((step / total) * 100) : 0;
  document.getElementById("progress-fill").style.width = pct + "%";
  document.getElementById("progress-label").textContent = t('status.progress', { step, total, pct });
  // Also update the status text with step info
  setAiStatus("working", t('status.step', { step, total, pct }));
}

// ── GPU info display ───────────────────────────────────────

function displayGpuInfo(gpuInfo) {
  const el = document.getElementById("gpu-info");
  if (!gpuInfo) {
    el.style.display = "none";
    el.innerHTML = "";
    return;
  }
  el.style.display = "block";
  const isCuda = gpuInfo.device === "cuda";
  const deviceClass = isCuda ? "" : "cpu";
  el.innerHTML = `
    <div class="gpu-row">
      <span class="gpu-label">Device:</span>
      <span class="gpu-value ${deviceClass}">${gpuInfo.device.toUpperCase()}</span>
    </div>
    <div class="gpu-row">
      <span class="gpu-label">GPU:</span>
      <span class="gpu-value ${deviceClass}">${gpuInfo.name || "CPU"}</span>
    </div>
    ${gpuInfo.vram_gb ? `
    <div class="gpu-row">
      <span class="gpu-label">VRAM:</span>
      <span class="gpu-value">${gpuInfo.vram_gb} GB</span>
    </div>` : ""}
    ${gpuInfo.cuda_version ? `
    <div class="gpu-row">
      <span class="gpu-label">CUDA:</span>
      <span class="gpu-value">${gpuInfo.cuda_version}</span>
    </div>` : ""}
  `;
}

// ── Listen for progress events from Rust ───────────────────

// Throttle progress UI updates — update immediately on first event of
// each batch, then queue the latest value. Always flushes after 100ms
// even if no new event arrives, so we don't miss the final step.
let _lastProgressUpdate = 0;
let _pendingProgress = null;

// Module-scope indeterminate progress animation. Started by
// `startIndeterminateProgress()`, stopped by `stopIndeterminateProgress()`.
let _indeterminateTimer = null;
let _indeterminateFrame = 0;

function startIndeterminateProgress() {
  stopIndeterminateProgress();
  _indeterminateFrame = 0;
  _indeterminateTimer = setInterval(() => {
    updateProgress(_indeterminateFrame % 100, 100);
    _indeterminateFrame = (_indeterminateFrame + 2) % 100;
  }, 50);
}

function stopIndeterminateProgress() {
  if (_indeterminateTimer) {
    clearInterval(_indeterminateTimer);
    _indeterminateTimer = null;
  }
}

function _applyProgress(step, total) {
  updateProgress(step, total);
  _pendingProgress = null;
  _lastProgressUpdate = Date.now();
}

async function setupProgressListener() {
  const { listen } = await import("@tauri-apps/api/event");
  await listen("generate_progress", (event) => {
    const { step, total } = event.payload;
    // Result already landed — drop stale progress events entirely
    if (_activeGenId === null) return;
    // Stop the indeterminate animation the moment we get real progress
    stopIndeterminateProgress();
    const now = Date.now();
    _pendingProgress = { step, total };
    if (now - _lastProgressUpdate >= 100) {
      _applyProgress(step, total);
    } else if (!_progressThrottleTimer) {
      // Schedule a flush so we always show the latest value
      _progressThrottleTimer = setTimeout(() => {
        _progressThrottleTimer = null;
        if (_pendingProgress) {
          _applyProgress(_pendingProgress.step, _pendingProgress.total);
        }
      }, 100);
    }
  });
}

let _progressThrottleTimer = null;

// ── AI Generate (Tauri IPC → Python sidecar) ────────────────

let modelLoaded = false;
let availableLoras = [];
let _activeLoadId = null;
let _pendingLoadTimeout = null;
let _animSourceLayerName = null; // provenance: which layer the last animation was seeded from

async function ensureModelLoaded() {
  if (modelLoaded) return true;
  const { invoke } = await import("@tauri-apps/api/core");
  const { listen } = await import("@tauri-apps/api/event");
  log(t('log.loading_model'));
  setAiStatus("working", "Loading model...");
  showProgress();
  startIndeterminateProgress();

  const modelSelect = document.getElementById("model-select");
  const selectedModel = modelSelect?.value || null;
  const requestId = await invoke("load_model", { modelPath: selectedModel });
  _activeLoadId = requestId;
  log(t('log.model_load_request', { id: requestId }), "info");

  // Wait for the async result via a one-shot event listener
  const result = await new Promise((resolve) => {
    const targetId = _activeLoadId;
    listen("load_model_result", (event) => {
      const p = event.payload || {};
      if (p.request_id !== targetId) return;
      resolve(p);
    }).then((unlisten) => {
      // Set a timeout: if result doesn't arrive in 5min, resolve with error
      const timeout = setTimeout(() => {
        unlisten();
        resolve({ ok: false, error: "Timeout (5min)" });
      }, 300_000);
      // Track the timeout so the handler can clear it
      _pendingLoadTimeout = timeout;
    });
  });
  if (_pendingLoadTimeout) {
    clearTimeout(_pendingLoadTimeout);
    _pendingLoadTimeout = null;
  }
  _activeLoadId = null;

  stopIndeterminateProgress();

  if (result.ok && result.result?.status === "ok") {
    modelLoaded = true;
    log(t('log.model_loaded', { device: result.result.device }), "success");
    setAiStatus("idle", "Model ready");
    try {
      const loraResult = await invoke("native_list_loras");
      if (loraResult.status === "ok" && loraResult.loras) {
        availableLoras = loraResult.loras.map(l => typeof l === "string" ? l : l.name);
        log(t('log.loras_available', { count: availableLoras.length }), "success");
        updateLoraList();
      }
    } catch (e) {
      log(t('log.lora_list_error', { error: e }), "error");
    }
    await populateModelSelector();
    hideProgress();
    return true;
  } else {
    log(t('log.model_load_failed', { error: result.error || result.result?.message || 'unknown' }), "error");
    setAiStatus("error", t('status.model_error'));
    hideProgress();
    return false;
  }
}

async function populateModelSelector() {
  const select = document.getElementById("model-select");
  if (!select) return;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const result = await invoke("native_list_models");
    if (result.status === "ok" && result.models) {
      const currentVal = select.value;
      select.innerHTML = "";
      result.models.forEach((model) => {
        const opt = document.createElement("option");
        opt.value = model.path;
        const meta = model.metadata;
        if (meta && meta.name) {
          opt.textContent = `${model.name} — ${meta.base_model || meta.source || ""}`;
        } else {
          opt.textContent = `${model.name} (${model.size_mb?.toFixed(0) || "?"} MB)`;
        }
        select.appendChild(opt);
      });
      if (currentVal) select.value = currentVal;
    }
  } catch (e) {
    console.error("Model selector populate failed:", e);
  }
}

function updateLoraDropdown() {
  updateLoraList();
}

function updateLoraList() {
  const listEls = [
    document.getElementById("lora-list"),
    document.getElementById("char-lora-list"),
    document.getElementById("scene-lora-list"),
  ].filter(Boolean);
  if (listEls.length === 0) return;
  if (availableLoras.length === 0) {
    listEls.forEach(el => el.innerHTML = `<p class="lora-empty">${t('ai.loras_empty')}</p>`);
    return;
  }
  listEls.forEach(el => el.innerHTML = "");
  availableLoras.forEach((loraName) => {
    listEls.forEach(listEl => {
      const item = document.createElement("div");
      item.className = "lora-item";
      item.innerHTML = `
        <div class="lora-item-header">
          <input type="checkbox" class="lora-item-check" data-lora="${loraName}" />
          <span class="lora-item-name">${loraName}</span>
        </div>
        <div class="lora-item-strength">
          <input type="range" min="0" max="1.5" step="0.05" value="0.8"
                 class="lora-strength-slider" data-lora="${loraName}" />
          <span class="lora-item-strength-val">0.80</span>
        </div>
      `;
      const checkbox = item.querySelector(".lora-item-check");
      checkbox.addEventListener("change", (e) => {
        if (e.target.checked) item.classList.add("active");
        else item.classList.remove("active");
      });
      const slider = item.querySelector(".lora-strength-slider");
      const valDisplay = item.querySelector(".lora-item-strength-val");
      slider.addEventListener("input", (e) => {
        valDisplay.textContent = parseFloat(e.target.value).toFixed(2);
      });
      listEl.appendChild(item);
    });
  });
}

function getSelectedLoras() {
  const checkboxes = document.querySelectorAll(".lora-item-check:checked");
  const loras = [];
  checkboxes.forEach((cb) => {
    const name = cb.dataset.lora;
    const slider = document.querySelector(`.lora-strength-slider[data-lora="${name}"]`);
    const strength = slider ? parseFloat(slider.value) : 0.8;
    loras.push({ name, strength });
  });
  return loras;
}

// Track the current generation request_id so we know which result to handle
let _activeGenId = null;
// Batch generation state
let _batchRemaining = 0;
let _batchParams = null;

// ════════════════════════════════════════════════════════════
// PROMPT TEMPLATES
// ════════════════════════════════════════════════════════════

const PROMPT_TEMPLATES = {
  character: {
    knight:   "knight with sword and shield, fire emblem style, full body",
    wizard:   "wizard with staff and robe, fantasy RPG, full body",
    archer:   "archer with bow and quiver, fantasy RPG, full body",
    warrior:  "barbarian warrior with axe, muscular, full body",
    rogue:    "rogue assassin with daggers, hooded, full body",
    mage:     "mage with crystal staff, arcane robes, full body",
    ranger:   "ranger with leather armor and bow, forest, full body",
    paladin:  "paladin with holy hammer and shield, glowing, full body",
    necromancer: "necromancer with skull staff, dark robes, full body",
  },
  scene: {
    portrait:  "character portrait, close-up face, detailed",
    landscape: "fantasy landscape, mountains and river, sunset",
    dungeon:   "dark dungeon interior, torches, stone walls",
    forest:    "enchanted forest, glowing mushrooms, ancient trees",
    town:      "medieval town, cobblestone streets, thatched roofs",
    item:      "treasure chest, RPG item icon, detailed",
    icon:      "magical emblem, glowing rune, detailed",
  },
  inpaint: {
    recolor:    "golden armor, shiny plate armor",
    add_detail:  "intricate details, ornate decorations, fine patterns",
    add_item:    "holding a glowing sword, weapon in hand",
    fix_face:    "detailed face, expressive eyes, clean pixel art face",
    change_bg:   "forest background, trees and foliage",
  },
  tile: {
    grass:  "grass terrain tile, top-down view",
    water:  "water tile, ocean surface",
    stone:  "stone floor tile, dungeon",
    sand:   "sand desert tile",
    lava:   "lava tile, glowing magma",
    forest: "forest floor tile, leaves and dirt",
    snow:   "snow tile, frozen ground",
    brick:  "brick wall tile, medieval",
    wood:   "wood plank tile, floorboard",
  },
};

function getActiveTool() {
  const active = document.querySelector('.ai-subtab.active');
  return active ? active.dataset.aisubtab : 'character';
}

// Helper: switch AI subtab programmatically (moved here for early availability)
function switchAISubtab(target) {
  document.querySelectorAll('.ai-subtab').forEach(t => {
    t.classList.toggle('active', t.dataset.aisubtab === target);
  });
  document.querySelectorAll('.ai-subpanel').forEach(p => p.style.display = 'none');
  const panel = document.getElementById('aisub-' + target);
  if (panel) panel.style.display = 'flex';
}

function fillTemplate(tool, templateKey) {
  const templates = PROMPT_TEMPLATES[tool];
  if (!templates || !(templateKey in templates)) return;

  const promptId = tool === 'character' ? 'char-prompt-input'
                 : tool === 'scene'     ? 'scene-prompt-input'
                 : tool === 'inpaint'   ? 'inpaint-prompt-input'
                 : tool === 'tile'      ? 'tile-prompt-input'
                 : null;
  if (!promptId) return;

  const el = document.getElementById(promptId);
  if (el && templateKey !== 'custom') {
    el.value = templates[templateKey];
  }
}

// Wire template dropdowns
['char', 'scene', 'inpaint', 'tile'].forEach(prefix => {
  const tool = prefix === 'char' ? 'character' : prefix;
  const sel = document.getElementById(`${prefix}-template-select`);
  if (sel) {
    sel.addEventListener('change', () => fillTemplate(tool, sel.value));
  }
});

// ════════════════════════════════════════════════════════════
// QUALITY PRESETS (match sidecar.py)
// ════════════════════════════════════════════════════════════

const QUALITY_PRESETS = {
  fast: { steps: 8, guidance: 6.0, colors: 16 },
  balanced: { steps: 30, guidance: 7.5, colors: 16 },
  high: { steps: 50, guidance: 9.0, colors: 32 },
  ultra: { steps: 80, guidance: 9.0, colors: 64 },
};

function updateAdvancedInputs(tool, quality) {
  const preset = QUALITY_PRESETS[quality] || QUALITY_PRESETS.balanced;
  const stepsId = tool === 'character' ? 'char-steps-input'
                : tool === 'scene'     ? 'scene-steps-input'
                : tool === 'tile'      ? 'tile-steps-input'
                : null;
  const guidanceId = tool === 'character' ? 'char-guidance-input'
                    : tool === 'scene'     ? 'scene-guidance-input'
                    : tool === 'tile'      ? 'tile-guidance-input'
                    : null;
  const colorsId = tool === 'character' ? 'char-colors-input'
                : tool === 'scene'     ? 'scene-colors-input'
                : tool === 'tile'      ? 'tile-colors-input'
                : null;

  if (stepsId) {
    const el = document.getElementById(stepsId);
    if (el) el.value = preset.steps;
  }
  if (guidanceId) {
    const el = document.getElementById(guidanceId);
    if (el) el.value = preset.guidance;
  }
  if (colorsId) {
    const el = document.getElementById(colorsId);
    if (el) el.value = preset.colors;
  }
}

function getAdvancedInputs(tool) {
  const stepsId = tool === 'character' ? 'char-steps-input'
                : tool === 'scene'     ? 'scene-steps-input'
                : tool === 'tile'      ? 'tile-steps-input'
                : null;
  const guidanceId = tool === 'character' ? 'char-guidance-input'
                    : tool === 'scene'     ? 'scene-guidance-input'
                    : tool === 'tile'      ? 'tile-guidance-input'
                    : null;
  const colorsId = tool === 'character' ? 'char-colors-input'
                : tool === 'scene'     ? 'scene-colors-input'
                : tool === 'tile'      ? 'tile-colors-input'
                : null;

  const stepsEl = stepsId ? document.getElementById(stepsId) : null;
  const guidanceEl = guidanceId ? document.getElementById(guidanceId) : null;
  const colorsEl = colorsId ? document.getElementById(colorsId) : null;

  return {
    steps: stepsEl ? parseInt(stepsEl.value) : 30,
    guidance: guidanceEl ? parseFloat(guidanceEl.value) : 7.5,
    colors: colorsEl ? parseInt(colorsEl.value) : 16,
  };
}

// Wire quality selects to update advanced inputs
['char', 'scene', 'tile'].forEach(prefix => {
  const tool = prefix === 'char' ? 'character' : prefix;
  const qualitySel = document.getElementById(`${prefix}-quality-select`);
  if (qualitySel) {
    qualitySel.addEventListener('change', () => updateAdvancedInputs(tool, qualitySel.value));
  }
});

// Initialize advanced inputs from quality presets
['char', 'scene', 'tile'].forEach(prefix => {
  const tool = prefix === 'char' ? 'character' : prefix;
  const qualitySel = document.getElementById(`${prefix}-quality-select`);
  if (qualitySel) {
    updateAdvancedInputs(tool, qualitySel.value);
  }
});

// ════════════════════════════════════════════════════════════
// CUSTOM TEMPLATE SAVE/LOAD (localStorage persistence)
// ════════════════════════════════════════════════════════════

const CUSTOM_TEMPLATES_KEY = 'pixeliate_custom_templates';

function loadCustomTemplates() {
  try {
    const raw = localStorage.getItem(CUSTOM_TEMPLATES_KEY);
    return raw ? JSON.parse(raw) : { character: {}, scene: {}, inpaint: {}, tile: {} };
  } catch {
    return { character: {}, scene: {}, inpaint: {}, tile: {} };
  }
}

function saveCustomTemplates(templates) {
  try {
    localStorage.setItem(CUSTOM_TEMPLATES_KEY, JSON.stringify(templates));
  } catch (e) {
    console.error('Failed to save templates:', e);
  }
}

function refreshTemplateDropdowns() {
  const customs = loadCustomTemplates();
  ['char', 'scene', 'inpaint', 'tile'].forEach(prefix => {
    const tool = prefix === 'char' ? 'character' : prefix;
    const sel = document.getElementById(`${prefix}-template-select`);
    if (!sel) return;

    // Remove existing custom entries (everything after the separator)
    const separatorIdx = Array.from(sel.options).findIndex(o => o.value === '__custom_sep__');
    if (separatorIdx >= 0) {
      while (sel.options.length > separatorIdx) sel.remove(separatorIdx);
    }

    // Add custom templates
    const customForTool = customs[tool] || {};
    const keys = Object.keys(customForTool);
    if (keys.length > 0) {
      const sep = document.createElement('option');
      sep.value = '__custom_sep__';
      sep.textContent = t('ai.template.separator');
      sep.disabled = true;
      sel.appendChild(sep);
      keys.forEach(key => {
        const opt = document.createElement('option');
        opt.value = `custom_${key}`;
        opt.textContent = `★ ${key}`;
        sel.appendChild(opt);
      });
    }

    // Add "Save current as template" option
    const saveOpt = document.createElement('option');
    saveOpt.value = '__save_template__';
    saveOpt.textContent = '💾 ' + t('ai.template.save_current');
    sel.appendChild(saveOpt);
  });
}

function handleTemplateSelectChange(tool, selectEl) {
  const value = selectEl.value;

  if (value === '__save_template__') {
    // Save current prompt as custom template
    const promptId = tool === 'character' ? 'char-prompt-input'
                   : tool === 'scene'     ? 'scene-prompt-input'
                   : tool === 'inpaint'   ? 'inpaint-prompt-input'
                   : 'tile-prompt-input';
    const promptEl = document.getElementById(promptId);
    const currentPrompt = promptEl?.value || '';
    if (!currentPrompt.trim()) {
      log(t('log.template_empty'), 'error');
      selectEl.value = 'custom';
      return;
    }
    const name = prompt(t('prompt.template_name'));
    if (!name) { selectEl.value = 'custom'; return; }
    const customs = loadCustomTemplates();
    if (!customs[tool]) customs[tool] = {};
    customs[tool][name] = currentPrompt;
    saveCustomTemplates(customs);
    log(t('log.template_saved', { name, tool }), 'success');
    refreshTemplateDropdowns();
    selectEl.value = `custom_${name}`;
    return;
  }

  if (value.startsWith('custom_')) {
    const templateName = value.substring(7);
    const customs = loadCustomTemplates();
    const promptText = customs[tool]?.[templateName];
    if (promptText) {
      const promptId = tool === 'character' ? 'char-prompt-input'
                     : tool === 'scene'     ? 'scene-prompt-input'
                     : tool === 'inpaint'   ? 'inpaint-prompt-input'
                     : 'tile-prompt-input';
      const el = document.getElementById(promptId);
      if (el) el.value = promptText;
      log(t('log.template_loaded', { name: templateName }), 'info');
    }
    return;
  }

  // Built-in template
  fillTemplate(tool, value);
}

// Override the basic template wiring with the enhanced version
['char', 'scene', 'inpaint', 'tile'].forEach(prefix => {
  const tool = prefix === 'char' ? 'character' : prefix;
  const sel = document.getElementById(`${prefix}-template-select`);
  if (sel) {
    // Remove old listener by cloning
    const newSel = sel.cloneNode(true);
    sel.parentNode.replaceChild(newSel, sel);
    newSel.addEventListener('change', () => handleTemplateSelectChange(tool, newSel));
  }
});

// Populate custom templates on load
refreshTemplateDropdowns();

// ════════════════════════════════════════════════════════════
// GENERATE — dispatches to the correct tool action
// ════════════════════════════════════════════════════════════

async function generateArt() {
  // ── Concurrency guard ──
  if (_isGenerating) {
    log(t('log.already_generating'), "error");
    return;
  }
  _isGenerating = true;

  const tool = getActiveTool();
  // Find the correct Generate button for the active tab
  const btnId = tool === 'character' ? 'btn-generate-character'
              : tool === 'scene'     ? 'btn-generate-scene'
              : tool === 'tile'      ? 'btn-generate-tile'
              : 'btn-generate'; // legacy fallback
  const btn = document.getElementById(btnId) || document.getElementById('btn-generate');
  if (btn) btn.disabled = true;
  // Also disable animation button during regular generation
  const animBtn = document.getElementById("btn-generate-anim");
  if (animBtn) animBtn.disabled = true;

  try {
    const ready = await ensureModelLoaded();
    if (!ready) {
      if (btn) btn.disabled = false;
      _isGenerating = false;
      if (animBtn) animBtn.disabled = false;
      return;
    }

    if (tool === 'character') {
      await generateCharacter();
    } else if (tool === 'scene') {
      await generateScene();
    } else if (tool === 'tile') {
      await generateTile();
    } else {
      // Fallback to old generate
      await generateLegacy();
    }
    // Button is re-enabled by the generate_result event listener when done
  } catch (err) {
    log(t('log.generate_error', { error: err }), "error");
    console.error(err);
    setAiStatus("error", t('status.error'));
    hideProgress();
    if (btn) btn.disabled = false;
  } finally {
    _isGenerating = false;
  }
}

async function generateCharacter() {
  const prompt = document.getElementById("char-prompt-input")?.value || "knight";
  const quality = document.getElementById("char-quality-select")?.value || "balanced";
  const seedVal = document.getElementById("char-seed-input")?.value;
  const seed = seedVal ? parseInt(seedVal) : -1;
  const batch = parseInt(document.getElementById("char-batch-input")?.value) || 1;
  const negativePrompt = document.getElementById("char-negative-input")?.value || null;
  let selectedLoras = getSelectedLoras();

  // Get advanced inputs (user can override quality preset)
  const advanced = getAdvancedInputs('character');

  setAiStatus("working", batch > 1 ? `Generating 1/${batch}...` : "Generating character...");
  showProgress();
  startIndeterminateProgress();
  log(t('log.character_generated', { prompt, w: CANVAS_W, h: CANVAS_H, quality, seed: seed === -1 ? t('log.seed_random') : seed }));

  const { invoke } = await import("@tauri-apps/api/core");
  const requestId = await invoke("generate_pixel_art", {
    prompt, width: CANVAS_W, height: CANVAS_H,
    seed, quality, negativePrompt,
    loras: selectedLoras.length > 0 ? selectedLoras : null,
    action: "generate_sprite",   // V8 pipeline: SD512 -> BiRefNet -> mode-downscale
    batch: 1, // JS handles batch iteration — sidecar always generates 1
    // Advanced settings override quality preset
    steps: advanced.steps,
    guidance: advanced.guidance,
    colors: advanced.colors,
  });
  _activeGenId = requestId;
  _batchRemaining = batch;
  _batchParams = { prompt, seed, selectedLoras, action: "generate_sprite" };
}

async function generateScene() {
  const prompt = document.getElementById("scene-prompt-input")?.value || "fantasy landscape";
  const quality = document.getElementById("scene-quality-select")?.value || "balanced";
  const seedVal = document.getElementById("scene-seed-input")?.value;
  const seed = seedVal ? parseInt(seedVal) : -1;
  const size = parseInt(document.getElementById("scene-size-select")?.value) || 128;
  const sceneType = document.getElementById("scene-type-select")?.value || "scene";
  const negativePrompt = document.getElementById("scene-negative-input")?.value || null;
  let selectedLoras = getSelectedLoras();

  // Get advanced inputs
  const advanced = getAdvancedInputs('scene');

  setAiStatus("working", "Generating scene...");
  showProgress();
  startIndeterminateProgress();
  log(t('log.scene_generated', { prompt, w: size, h: size, quality, type: sceneType }));

  const { invoke } = await import("@tauri-apps/api/core");
  const requestId = await invoke("generate_pixel_art", {
    prompt, width: size, height: size,
    seed, quality, negativePrompt,
    loras: selectedLoras.length > 0 ? selectedLoras : null,
    action: "generate_scene",
    sceneType,
    // Advanced settings
    steps: advanced.steps,
    guidance: advanced.guidance,
    colors: advanced.colors,
  });
  _activeGenId = requestId;
  _batchRemaining = 1;
  _batchParams = { prompt, seed, selectedLoras };
}

async function generateTile() {
  const prompt = document.getElementById("tile-prompt-input")?.value || "grass terrain tile";
  const quality = document.getElementById("tile-quality-select")?.value || "balanced";
  const seedVal = document.getElementById("tile-seed-input")?.value;
  const seed = seedVal ? parseInt(seedVal) : -1;
  const tileSize = parseInt(document.getElementById("tile-size-select")?.value) || 16;
  const negativePrompt = document.getElementById("tile-negative-input")?.value || null;
  let selectedLoras = getSelectedLoras();

  // Get advanced inputs
  const advanced = getAdvancedInputs('tile');

  setAiStatus("working", "Generating tile...");
  showProgress();
  startIndeterminateProgress();
  log(t('log.tile_generated', { prompt, w: tileSize, h: tileSize, quality }));

  const { invoke } = await import("@tauri-apps/api/core");
  const requestId = await invoke("generate_pixel_art", {
    prompt, width: tileSize, height: tileSize,
    seed, quality, negativePrompt,
    loras: selectedLoras.length > 0 ? selectedLoras : null,
    action: "generate_tile",
    // Advanced settings
    steps: advanced.steps,
    guidance: advanced.guidance,
    colors: advanced.colors,
  });
  _activeGenId = requestId;
  _batchRemaining = 1;
  _batchParams = { prompt, seed, selectedLoras };
}

async function generateLegacy() {
  const prompt = document.getElementById("prompt-input")?.value || "pixel art knight character";
  const quality = document.getElementById("quality-select")?.value || "balanced";
  const seedVal = document.getElementById("seed-input")?.value;
  const seed = seedVal ? parseInt(seedVal) : -1;
  const tile = document.getElementById("tile-checkbox")?.checked || false;
  const negativePrompt = document.getElementById("negative-prompt-input")?.value || null;
  let selectedLoras = getSelectedLoras();
  const batchCount = Math.max(1, Math.min(8, parseInt(document.getElementById("batch-input")?.value) || 1));

  _batchParams = { prompt, seed, tile, negativePrompt, selectedLoras, steps: 30, guidance: 7.5, colors: 16 };
  _batchRemaining = batchCount;

  setAiStatus("working", batchCount > 1 ? `Generating 1/${batchCount}...` : "Generating...");
  showProgress();
  startIndeterminateProgress();
  log(t('log.generating', { prompt, w: CANVAS_W, h: CANVAS_H, quality }));

  const { invoke } = await import("@tauri-apps/api/core");
  const requestId = await invoke("generate_pixel_art", {
    prompt, width: CANVAS_W, height: CANVAS_H,
    seed, quality, negativePrompt,
    loras: selectedLoras.length > 0 ? selectedLoras : null,
    tile,
  });
  _activeGenId = requestId;
}

/// Listen for the async result of a generation request.
/// Triggered by Rust emitting `generate_result` event.
async function setupGenerateResultListener() {
  const { listen } = await import("@tauri-apps/api/event");
  await listen("generate_result", (event) => {
    const payload = event.payload || {};
    const requestId = payload.request_id;
    // Only handle the most recent request
    if (requestId !== _activeGenId) {
      console.log(t('log.stale_result'), requestId);
      return;
    }
    _activeGenId = null;

    // A result invalidates any queued/running progress UI updates.
    // Without this, a throttled progress flush can overwrite "Done".
    stopIndeterminateProgress();
    if (_progressThrottleTimer) { clearTimeout(_progressThrottleTimer); _progressThrottleTimer = null; }
    _pendingProgress = null;

    // btn-generate is the hidden legacy button — may be absent. Null-guard
    // every use; real per-tab buttons are re-enabled at the end.
    const btn = document.getElementById("btn-generate");
    const result = payload.result;
    const error = payload.error;

    if (error || !payload.ok) {
      log(t('log.ai_error', { error: error || 'unknown' }), "error");
      setAiStatus("error", t('status.error'));
      hideProgress();
      if (btn) btn.disabled = false;
      setTimeout(() => setAiStatus("idle", modelLoaded ? t('status.model_ready') : t('status.idle')), 3000);
      return;
    }

    log(t('log.ai_response', { status: result.status, pixels: result.pixels?.length || 0, expected: CANVAS_W * CANVAS_H * 4 }));

    if (result.status === "ok") {
      const genTime = result.gen_time ? `${result.gen_time}s` : "?";
      const genRes = result.gen_resolution || "512x512";
      const qUsed = result.quality || "balanced";
      const stepsUsed = result.steps_used || "?";
      const colorsUsed = result.colors_used || "?";
      log(t('log.done_in', { time: genTime, seed: result.seed, quality: qUsed, steps: stepsUsed, colors: colorsUsed }), "success");
      setAiStatus("done", t('status.done'));

      if (result.pixels) {
        const resultW = result.width || CANVAS_W;
        const resultH = result.height || CANVAS_H;
        const expectedLen = resultW * resultH * 4;
        if (result.pixels.length === expectedLen) {
          // Create a new layer for the AI output — never overwrite the artist's work
          aiGenCounter++;
          addLayer(`AI Gen ${aiGenCounter}`);
          // If the result size differs from canvas, resize the canvas
          if (resultW !== CANVAS_W || resultH !== CANVAS_H) {
            log(t('log.resizing_canvas', { w: CANVAS_W, h: CANVAS_H, w2: resultW, h2: resultH }), "info");
            resizeCanvas(resultW, resultH);
          }
          const px = activeLayerPixels();
          for (let i = 0; i < px.length; i++) {
            px[i] = result.pixels[i];
          }
          render();
          renderLayerList();
          renderTimeline();
          log(t('log.ai_new_layer', { name: `AI Gen ${aiGenCounter}` }), "success");
        } else {
          log(t('log.pixel_mismatch', { got: result.pixels?.length, expected: expectedLen }), "error");
        }
      } else {
        log(t('log.no_pixels'), "error");
      }
    } else {
      log(t('log.ai_error', { error: result.message }), "error");
      if (result.traceback) {
        log(t('log.traceback', { trace: result.traceback.substring(0, 500) }), "error");
        console.error(result.traceback);
      }
      setAiStatus("error", "Error");
    }

    // Check if there are more batch iterations remaining
    _batchRemaining--;
    if (_batchRemaining > 0 && _batchParams && result.status === "ok") {
      // Fire next batch iteration
      const p = _batchParams;
      const batchTotal = _batchRemaining + 1;
      const batchDone = batchTotal - _batchRemaining;
      setAiStatus("working", `Generating ${batchDone}/${batchTotal}...`);
      log(t('log.batch_progress', { done: batchDone, total: batchTotal }));
      (async () => {
        try {
          const { invoke } = await import("@tauri-apps/api/core");
          // Character batch: use generate_character action
          if (p.action === "generate_character") {
            const batchQuality = document.getElementById("char-quality-select")?.value || "balanced";
            const requestId = await invoke("generate_pixel_art", {
              prompt: p.prompt,
              width: CANVAS_W,
              height: CANVAS_H,
              seed: p.seed,
              quality: batchQuality,
              negativePrompt: null,
              loras: p.selectedLoras.length > 0 ? p.selectedLoras : null,
              action: "generate_character",
              batch: 1,
            });
            _activeGenId = requestId;
          } else {
            // Legacy batch
            const batchQuality = document.getElementById("quality-select")?.value || "balanced";
            const requestId = await invoke("generate_pixel_art", {
              prompt: p.prompt,
              width: CANVAS_W,
              height: CANVAS_H,
              steps: p.steps,
              guidance: p.guidance,
              seed: p.seed,
              lora: null,
              loraStrength: 0.8,
              colors: p.colors,
              negativePrompt: p.negativePrompt,
              loras: p.selectedLoras.length > 0 ? p.selectedLoras : null,
              tile: p.tile,
              quality: batchQuality,
            });
            _activeGenId = requestId;
          }
        } catch (err) {
          log(t('log.batch_error', { error: err }), "error");
          setAiStatus("error", "Error");
          hideProgress();
          if (btn) btn.disabled = false;
          _batchRemaining = 0;
          setTimeout(() => setAiStatus("idle", modelLoaded ? "Model ready" : "Idle"), 3000);
        }
      })();
      return; // Don't re-enable button yet
    }

    hideProgress();
    if (btn) btn.disabled = false;
    _isGenerating = false;
    // Also re-enable all per-tab Generate buttons and the animation button
    for (const id of ['btn-generate-character', 'btn-generate-scene',
                      'btn-generate-tile', 'btn-generate', 'btn-generate-anim']) {
      const el = document.getElementById(id);
      if (el) el.disabled = false;
    }
    disableRefineButton();
    _batchRemaining = 0;
    // Restore guidance if LCM test hook changed it
    if (window.__AI__?._savedGuidance !== undefined) {
      const guidanceEl = document.getElementById("guidance-input");
      if (guidanceEl) guidanceEl.value = window.__AI__._savedGuidance;
      delete window.__AI__._savedGuidance;
    }
    setTimeout(() => setAiStatus("idle", modelLoaded ? "Model ready" : "Idle"), 3000);
  });
}

// Wire per-tab Generate buttons → generateArt
document.getElementById("btn-generate-character")?.addEventListener("click", () => {
  // Ensure we're on the character subtab
  switchAISubtab('character');
  generateArt();
});
document.getElementById("btn-generate-scene")?.addEventListener("click", () => {
  switchAISubtab('scene');
  generateArt();
});
document.getElementById("btn-generate-tile")?.addEventListener("click", () => {
  switchAISubtab('tile');
  generateArt();
});
// Legacy fallback (hidden element)
const _legacyGenBtn = document.getElementById("btn-generate");
if (_legacyGenBtn) _legacyGenBtn.addEventListener("click", generateArt);

// ── Animation Generation ───────────────────────────────────

// Lock to prevent concurrent animation/generation requests.
// Clicking the button while busy is ignored rather than queuing,
// because the sidecar is single-threaded and can't handle parallel
// requests anyway.
let _isGenerating = false;

async function generateAnimation() {
  // ── Concurrency guard ──
  if (_isGenerating) {
    log(t('log.already_generating'), "error");
    return;
  }
  _isGenerating = true;

  const btn = document.getElementById("btn-generate-anim");
  if (btn) btn.disabled = true;
  // Also disable the main Generate button during animation
  const genBtn = document.getElementById("btn-generate");
  if (genBtn) genBtn.disabled = true;

  // Track listener cleanup
  let unlistenProgress = null;
  let unlistenResult = null;

  try {
    const ready = await ensureModelLoaded();
    if (!ready) return;

    const animType = document.getElementById("char-anim-type")?.value || "walk";
    // Read from animation subtab inputs (fall back to character inputs for compat)
    const prompt = document.getElementById("anim-prompt-input")?.value
                || document.getElementById("char-prompt-input")?.value
                || "knight";
    const quality = document.getElementById("anim-quality-select")?.value
                 || document.getElementById("char-quality-select")?.value
                 || "fast";
    const seedVal = document.getElementById("anim-seed-input")?.value
                 || document.getElementById("char-seed-input")?.value;
    const seed = seedVal ? parseInt(seedVal) : 42;
    let selectedLoras = getSelectedLoras();

    // Get current canvas composite (all visible layers)
    const composited = compositedPixels || activeLayerPixels();
    const imagePixels = Array.from(composited);

    setAiStatus("working", t('anim.status.generating', { type: animType }));
    showProgress();
    startIndeterminateProgress();
    log(t('log.animation_started', { type: animType, w: CANVAS_W, h: CANVAS_H, quality }));

    // Record which layer the animation is seeded from (provenance chip + frame names)
    _animSourceLayerName = project.layers[project.activeLayer]?.name || "canvas";
    const sourceChip = document.getElementById('anim-source-chip');
    if (sourceChip) {
      sourceChip.textContent = t('anim.source_chip', { layer: _animSourceLayerName });
      sourceChip.style.display = 'inline-flex';
    }

    const { invoke } = await import("@tauri-apps/api/core");
    const { listen } = await import("@tauri-apps/api/event");

    const requestId = await invoke("generate_animation", {
      prompt,
      imagePixels,
      width: CANVAS_W,
      height: CANVAS_H,
      animType,
      seed,
      quality,
      loras: selectedLoras.length > 0 ? selectedLoras : null,
      negativePrompt: null,
    });

    // Listen for progress — ALWAYS stop indeterminate animation on first event
    unlistenProgress = await listen("animation_progress", (event) => {
      const { frame, total_frames, step, total } = event.payload;
      // Stop the indeterminate animation the moment we get ANY progress event
      stopIndeterminateProgress();
      // step/total may be 0 on the first callback; only update if valid
      if (step != null && total != null && total > 0) {
        updateProgress(step, total);
      }
      if (frame != null && total_frames != null && total_frames > 0) {
        const stepStr = (step != null && total != null && total > 0) ? t('anim.status.step', { step, total }) : "";
        setAiStatus("working", t('anim.status.frame', { frame, total: total_frames, step: stepStr }));
      }
    });

    log(t('log.animation_request', { id: requestId }), "info");

    // Wait for result with proper cleanup
    const result = await new Promise((resolve) => {
      let resolved = false;
      listen("animation_result", (event) => {
        const payload = event.payload || {};
        if (payload.request_id !== requestId) return;
        if (resolved) return;
        resolved = true;
        if (unlistenResult) unlistenResult();
        if (payload.error || !payload.ok) {
          resolve({ status: "error", message: payload.error || "unknown" });
          return;
        }
        resolve(payload.result || {});
      }).then((un) => { unlistenResult = un; });
      // Timeout safety
      setTimeout(() => {
        if (!resolved) { resolved = true; resolve({ status: "error", message: "Timeout (5min)" }); }
      }, 300_000);
    });

    if (result.status === "ok" && result.frames) {
      const frameCount = result.frames.length;
      const totalTime = result.total_gen_time || "?";
      const method = result.method || "per-frame";
      log(t('log.animation_done', { count: frameCount, type: result.anim_type, time: totalTime, method }), "success");
      setAiStatus("done", "Done");
      stopIndeterminateProgress();
      updateProgress(1, 1); // Show 100%

      // ── Insert animation frames cleanly ──
      // Each frame gets its own animation-frame + dedicated layer.
      // We create N new frames, each with exactly one new layer holding
      // only that frame's AI-generated pixels. Previous layers in those
      // frames are cleared to transparent so nothing bleeds through.
      const expectedLen = CANVAS_W * CANVAS_H * 4;

      for (let i = 0; i < frameCount; i++) {
        const frameData = result.frames[i];
        if (!frameData.pixels) continue;
        if (frameData.pixels.length !== expectedLen) {
          log(t('log.frame_mismatch', { n: i + 1, got: frameData.pixels.length, expected: expectedLen }), "error");
          continue;
        }

        // Create a new animation frame (duplicates current frame state)
        addFrame();

        // Clear ALL existing layers in this new frame to transparent
        const newFrame = project.frames[project.activeFrame];
        for (let li = 0; li < newFrame.layerPixels.length; li++) {
          newFrame.layerPixels[li].fill(0);
        }

        // Add a dedicated layer for this animation frame
        aiGenCounter++;
        // Provenance: name the ROOT source (strip any "<anim> F<n> · from " prefix
        // chain so re-animating doesn't compound: "slash F1 · from AI Gen 1",
        // never "walk F1 · from walk F9 · from AI Gen 1")
        const rootSource = (_animSourceLayerName || "canvas").replace(/^\S+ F\d+ · from /, '');
        addLayer(`${result.anim_type} F${i+1} · from ${rootSource}`);

        // Write the AI pixels into the new layer
        const px = activeLayerPixels();
        for (let j = 0; j < px.length; j++) {
          px[j] = frameData.pixels[j];
        }
      }

      render();
      renderLayerList();
      renderTimeline();
      log(t('log.animation_frames_added', { count: frameCount }), "success");
      if (undoStack.length === 0) {
        log(t('log.undo_note'), "info");
      }

      // ── SHOW the result: switch to Layers tab (authorship visible)
      // and auto-play the walk for ~2 loops. The user asked for motion;
      // the app must demonstrate it, not just append thumbnails.
      try {
        const layersTab = document.querySelector('.panel-tab[data-tab="layers"]');
        if (layersTab && !layersTab.classList.contains('active')) layersTab.click();
      } catch (_) {}
      try {
        if (typeof togglePlay === 'function' && !isPlaying) togglePlay();
        const loops2 = Math.max(1600, (frameCount * 2 * 1000) / (project.fps || 8));
        setTimeout(() => { try { if (isPlaying && typeof togglePlay === 'function') togglePlay(); } catch (_) {} }, loops2);
      } catch (_) {}

      // ── QA badges: show the pipeline's quality gates ──
      const qaEl = document.getElementById("anim-qa-badges");
      if (qaEl && result.qa) {
        const q = result.qa;
        const badge = (label, val, pass) =>
          `<span class="qa-badge ${pass ? 'pass' : 'fail'}">${label}: ${val}</span>`;
        qaEl.innerHTML =
          badge("loop", q.loop, q.loop === "PASS") +
          badge("rhythm", q.pendulum, q.pendulum === "W-T-W-T") +
          badge("size", q.pixels, true) +
          badge("colors", q.colors, true);
        qaEl.style.display = "flex";
        log(t('log.qa', { loop: q.loop, rhythm: q.pendulum, pixels: q.pixels, colors: q.colors }), "success");
      }
      // ── Exit ramp: hand the result to the user's engine ──
      const nextEl = document.getElementById("anim-next-steps");
      if (nextEl) nextEl.style.display = "block";
    } else {
      log(t('log.animation_error', { error: result.message }), "error");
      setAiStatus("error", "Error");
    }
  } catch (err) {
    log(t('log.animation_error', { error: err }), "error");
    console.error(err);
    setAiStatus("error", "Error");
  } finally {
    stopIndeterminateProgress();
    hideProgress();
    _isGenerating = false;
    // Re-enable all Generate buttons + Inpaint button
    for (const id of ['btn-generate-character', 'btn-generate-scene',
                      'btn-generate-tile', 'btn-generate', 'btn-generate-anim',
                      'btn-inpaint-go']) {
      const el = document.getElementById(id);
      if (el) el.disabled = false;
    }
    disableRefineButton();
    // Cleanup listeners
    if (unlistenProgress) { try { unlistenProgress(); } catch(_) {} }
    if (unlistenResult) { try { unlistenResult(); } catch(_) {} }
    setTimeout(() => setAiStatus("idle", modelLoaded ? "Model ready" : "Idle"), 3000);
  }
}

document.getElementById("btn-generate-anim")?.addEventListener("click", generateAnimation);

// ── Exit ramp: wire export shortcuts to existing dialogs ──
document.getElementById("btn-anim-export-sheet")?.addEventListener("click", () => {
  document.getElementById("btn-export-sheet")?.click();
});
document.getElementById("btn-anim-export-gif")?.addEventListener("click", () => {
  document.getElementById("btn-export-gif")?.click();
});

// ── Canvas composite helper (used by Refine + Animation) ──

/**
 * Composite a specific animation frame (all visible layers) into a flat
 * RGBA array. Returns a Uint8ClampedArray of length W*H*4, or null if
 * the frame index is invalid.
 */
function compositeFrameAt(frameIdx) {
  if (frameIdx < 0 || frameIdx >= project.frames.length) return null;
  const frame = project.frames[frameIdx];
  const layerCount = project.layers.length;
  const buf = new Uint8ClampedArray(CANVAS_W * CANVAS_H * 4);

  for (let li = layerCount - 1; li >= 0; li--) {
    const layer = project.layers[li];
    if (!layer.visible) continue;
    const layerPx = frame.layerPixels[li];
    const opacity = layer.opacity;
    for (let p = 0; p < buf.length; p += 4) {
      const srcA = (layerPx[p + 3] / 255) * opacity;
      if (srcA === 0) continue;
      const inv = 1 - srcA;
      buf[p]     = layerPx[p]     * srcA + buf[p]     * inv;
      buf[p + 1] = layerPx[p + 1] * srcA + buf[p + 1] * inv;
      buf[p + 2] = layerPx[p + 2] * srcA + buf[p + 2] * inv;
      buf[p + 3] = Math.max(buf[p + 3], layerPx[p + 3] * opacity);
    }
  }
  return buf;
}

// ── "Refine my drawing" — coming soon ───────────────────────
// The backend command does not exist yet, so the button must never look
// clickable. Any code that re-enables the AI buttons has to put it back
// in this state.
const REFINE_COMING_SOON = () => t('ai.coming_soon');

function disableRefineButton() {
  const el = document.getElementById("btn-refine-drawing");
  if (!el) return;
  el.disabled = true;
  el.title = REFINE_COMING_SOON();
  el.setAttribute("aria-disabled", "true");
}

/**
 * Janette flow: Refine my drawing.
 *
 * NOT IMPLEMENTED — there is no `refine_drawing` Rust command, so calling
 * it only produced "Command refine_drawing not found". The button stays
 * disabled (tooltip: "Bientot disponible / Coming soon") and this handler
 * explains the situation instead of throwing.
 */
async function refineDrawing() {
  log(t('log.refine_unavailable', { status: REFINE_COMING_SOON() }), "info");
  setAiStatus("idle", modelLoaded ? t('status.model_ready') : t('status.idle'));
}

disableRefineButton();

document.getElementById("btn-refine-drawing")?.addEventListener("click", refineDrawing);

// ── Marco: copy frozen recipe JSON ─────────────────────────
document.getElementById("btn-copy-recipe")?.addEventListener("click", async () => {
  const recipe = {
    recipe: "walk-cycle-v1",
    engine: "comfy-local",
    model: "Krea-2-Turbo-Q3_K_M.gguf",
    lora: { name: "krea2_charactersheet_full_v1.safetensors", scale: 0.8 },
    sampler: { name: "euler", scheduler: "simple", steps: 10, cfg: 1 },
    size: { width: 1024, height: 832 },
    seed: 2024,
    postprocess: ["cut8", "qa-gate:leg-spread", "curate:W-T-W-T", "quantize:64px/16c", "loop-gate"],
  };
  try {
    await navigator.clipboard.writeText(JSON.stringify(recipe, null, 2));
    log(t('log.recipe_copied'), "success");
  } catch (e) {
    console.log(JSON.stringify(recipe, null, 2));
    log(t('log.clipboard_blocked'), "info");
  }
});

// ── Inpaint ────────────────────────────────────────────────

async function doInpaint() {
  // If no painted mask but a selection exists, convert selection → mask
  if (!hasMask() && hasSelection && selectionMask) {
    log(t('log.no_mask'), "info");
    for (let i = 0; i < selectionMask.length; i++) {
      if (selectionMask[i]) {
        const idx = i * 4;
        maskPixels[idx] = 255;
        maskPixels[idx + 1] = 0;
        maskPixels[idx + 2] = 0;
        maskPixels[idx + 3] = 255;
      }
    }
    render();
  }
  if (!hasMask()) {
    log('⚠️ ' + t('log.no_area_selected'), "error");
    return;
  }
  const btn = document.getElementById("btn-inpaint-go");
  btn.disabled = true;
  // Prefer the inpaint-specific prompt, fall back to the main one
  const prompt = document.getElementById("inpaint-prompt-input")?.value
              || document.getElementById("prompt-input")?.value
              || "pixel art";
  // Use the inpaint-specific steps if present, else fall back to main
  const steps = parseInt(document.getElementById("inpaint-steps-input")?.value)
             || parseInt(document.getElementById("steps-input")?.value)
             || 20;
  const guidance = parseFloat(document.getElementById("guidance-input")?.value) || 7.5;
  const seedVal = document.getElementById("seed-input")?.value;
  const seed = seedVal ? parseInt(seedVal) : -1;
  const colors = parseInt(document.getElementById("colors-input")?.value) || 16;
  const negativePrompt = document.getElementById("negative-prompt-input")?.value || null;
  const strength = parseFloat(document.getElementById("inpaint-strength")?.value) || 0.75;
  const selectedLoras = getSelectedLoras();

  try {
    const ready = await ensureModelLoaded();
    if (!ready) return;
    setAiStatus("working", "Inpainting...");
    showProgress();
    log(t('log.inpainting', { prompt, w: CANVAS_W, h: CANVAS_H, steps }));
    const imagePixels = Array.from(compositedPixels);
    const maskPixelsFlat = Array.from(maskPixels);
    const { invoke } = await import("@tauri-apps/api/core");
    const { listen } = await import("@tauri-apps/api/event");
    const unlistenProgress = await listen("inpaint_progress", (event) => {
      const { step, total } = event.payload;
      updateProgress(step, total);
    });

    // Fire the async inpaint request — returns immediately with request_id.
    // The actual result comes via the inpaint_result event.
    const requestId = await invoke("inpaint", {
      prompt: prompt,
      imagePixels: imagePixels,
      maskPixels: maskPixelsFlat,
      width: CANVAS_W,
      height: CANVAS_H,
      steps: steps,
      guidance: guidance,
      seed: seed,
      lora: null,
      loraStrength: 0.8,
      colors: colors,
      negativePrompt: negativePrompt,
      loras: selectedLoras.length > 0 ? selectedLoras : null,
      strength: strength,
      action: "inpaint_masked",
    });
    log(t('log.inpaint_request', { id: requestId }), "info");

    // Wait for the result event
    const result = await new Promise((resolve) => {
      listen("inpaint_result", (event) => {
        const payload = event.payload || {};
        if (payload.request_id !== requestId) return; // stale
        unlistenProgress();
        if (payload.error || !payload.ok) {
          resolve({ status: "error", message: payload.error || "unknown" });
          return;
        }
        resolve(payload.result || {});
      }).then((unlisten) => {
        // Safety timeout — 5 min
        setTimeout(() => { unlisten(); resolve({ status: "error", message: "Timeout" }); }, 300_000);
      });
    });

    if (result.status === "ok") {
      const genTime = result.gen_time ? `${result.gen_time}s` : "?";
      // The sidecar uses StableDiffusionPipeline (not InpaintPipeline),
      // so it falls back to img2img which regenerates the WHOLE image.
      // We must composite: only the masked region takes the new pixels.
      const expectedLen = CANVAS_W * CANVAS_H * 4;
      if (!result.pixels || result.pixels.length !== expectedLen) {
        log(t('log.pixel_mismatch', { got: result.pixels?.length, expected: expectedLen }), "error");
        setAiStatus("error", "Error");
        return;
      }
      const resultArr = new Uint8ClampedArray(result.pixels);
      let maskedCount = 0;
      const apply = new Uint8Array(CANVAS_W * CANVAS_H);
      for (let i = 0; i < CANVAS_W * CANVAS_H; i++) {
        const mi = i * 4;
        if (maskPixels[mi + 3] > 128 &&
            (maskPixels[mi] > 128 || maskPixels[mi + 1] > 128 || maskPixels[mi + 2] > 128)) {
          apply[i] = 1;
          maskedCount++;
        }
      }
      if (maskedCount === 0) {
        log(t('log.mask_empty'), "error");
        setAiStatus("error", "Error");
        return;
      }
      log(t('log.inpaint_done', { time: genTime, seed: result.seed, count: maskedCount }), "success");
      setAiStatus("done", "Done");
      pushUndo();
      const px = activeLayerPixels();
      for (let i = 0; i < CANVAS_W * CANVAS_H; i++) {
        if (!apply[i]) continue;
        const di = i * 4;
        px[di]     = resultArr[di];
        px[di + 1] = resultArr[di + 1];
        px[di + 2] = resultArr[di + 2];
        px[di + 3] = resultArr[di + 3];
      }
      clearMask();
      render();
      log(t('log.layer_updated'), "success");
    } else {
      log(t('log.inpaint_error', { error: result.message }), "error");
      setAiStatus("error", "Error");
    }
  } catch (err) {
    log(t('log.inpaint_error', { error: err }), "error");
    setAiStatus("error", "Error");
    console.error(err);
  } finally {
    hideProgress();
    btn.disabled = false;
    setTimeout(() => setAiStatus("idle", modelLoaded ? "Model ready" : "Idle"), 3000);
  }
}

// ── Retouche (ComfyUI, archetype « retouch » : docs/pixeliate-workflow-standard.md) ──────
// The three AI tools of the editor (inpaint, enlarge, remove background) run as ComfyUI workflows, as jobs of
// the queue (Pixeliate.retouch, creer-ui.js). The result comes back as a picture and lands in a NEW layer:
// no pixel of an existing layer is overwritten, and one undo step puts the project back as it was.
// The torch sidecar handlers above (doInpaint, doUpscale, doRemoveBackground) are no longer bound to a button.

const RETOUCH_LABEL = {
  inpaint: () => t('proto.retouch.inpaint'),
  upscale: () => t('proto.retouch.upscale'),
  remove_background: () => t('proto.retouch.remove_bg'),
};

function retouchLayerName(tool) {
  return t('proto.retouch.layer', { tool: RETOUCH_LABEL[tool]() });
}

/** A canvas-sized RGBA buffer as a base64 PNG. */
function canvasPngB64(pixels, w, h) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  c.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(pixels), w, h), 0, 0);
  return c.toDataURL("image/png").split(",")[1];
}

/** The active frame, composited (what the user sees), as a base64 PNG. */
function retouchPictureB64() {
  const buf = new Uint8ClampedArray(CANVAS_W * CANVAS_H * 4);
  compositeFrameInto(buf, project.activeFrame);
  return canvasPngB64(buf, CANVAS_W, CANVAS_H);
}

/** One pixel of the painted mask: the test the inpaint has always used. */
function maskIsPainted(i) {
  const mi = i * 4;
  return maskPixels[mi + 3] > 128 && (maskPixels[mi] > 128 || maskPixels[mi + 1] > 128 || maskPixels[mi + 2] > 128);
}

/** The painted mask as a base64 PNG: white = the area to change, black = keep. */
function retouchMaskB64() {
  const buf = new Uint8ClampedArray(CANVAS_W * CANVAS_H * 4);
  for (let i = 0; i < CANVAS_W * CANVAS_H; i++) {
    const v = maskIsPainted(i) ? 255 : 0;
    buf[i * 4] = v;
    buf[i * 4 + 1] = v;
    buf[i * 4 + 2] = v;
    buf[i * 4 + 3] = 255;
  }
  return canvasPngB64(buf, CANVAS_W, CANVAS_H);
}

/** A base64 PNG as { w, h, data } (RGBA, one byte per channel). */
function decodePngPixels(b64) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const c = document.createElement("canvas");
      c.width = img.naturalWidth;
      c.height = img.naturalHeight;
      const g = c.getContext("2d");
      g.drawImage(img, 0, 0);
      resolve({ w: c.width, h: c.height, data: g.getImageData(0, 0, c.width, c.height).data });
    };
    img.onerror = () => reject(new Error("PNG illisible"));
    img.src = "data:image/png;base64," + b64;
  });
}

/**
 * The result as a NEW layer on the active frame. opts.onlyMask: only the painted pixels are taken (the rest of
 * the picture is not changed). opts.resize: the canvas takes the result's size first (an enlargement).
 * One undo step (pushed first) removes the layer again and gives the canvas back its size.
 */
function addRetouchLayer(name, px, opts = {}) {
  const { w, h, data } = px;
  const painted = opts.onlyMask ? Array.from({ length: w * h }, (_, i) => maskIsPainted(i)) : null;
  pushFullUndo();
  if (opts.resize && (w !== CANVAS_W || h !== CANVAS_H)) resizeCanvasData(w, h);
  addLayer(name);
  const dst = project.frames[project.activeFrame].layerPixels[project.activeLayer];
  for (let i = 0; i < w * h; i++) {
    if (painted && !painted[i]) continue;
    const di = i * 4;
    dst[di] = data[di];
    dst[di + 1] = data[di + 1];
    dst[di + 2] = data[di + 2];
    dst[di + 3] = data[di + 3];
  }
  if (opts.onlyMask) clearMask();
  render();
  renderLayerList();
  renderTimeline();
  updateStatusBar();
}

function retouchFailed(err) {
  if (err && err.cancelled) {
    setAiStatus("idle", "Idle");
    return;
  }
  const msg = (err && err.message) || String(err);
  log(t('proto.retouch.failed', { error: msg }), "error");
  setAiStatus("error", "Error");
}

async function doRetouchInpaint() {
  // A selection is the mask when no area was painted (as before)
  if (!hasMask() && hasSelection && selectionMask) {
    for (let i = 0; i < selectionMask.length; i++) {
      if (selectionMask[i]) {
        const idx = i * 4;
        maskPixels[idx] = 255;
        maskPixels[idx + 1] = 0;
        maskPixels[idx + 2] = 0;
        maskPixels[idx + 3] = 255;
      }
    }
    render();
  }
  if (!hasMask()) {
    log('⚠️ ' + t('log.no_area_selected'), "error");
    return;
  }
  const btn = document.getElementById("btn-inpaint-go");
  btn.disabled = true;
  try {
    setAiStatus("working", "Inpainting...");
    const prompt = document.getElementById("inpaint-prompt-input")?.value
                || document.getElementById("prompt-input")?.value || "";
    const res = await Pixeliate.retouch("inpaint", {
      png_b64: retouchPictureB64(),
      mask_b64: retouchMaskB64(),
      prompt,
    });
    const px = await decodePngPixels(res.png_b64);
    addRetouchLayer(retouchLayerName("inpaint"), px, { onlyMask: true });
    log(t('proto.retouch.done', { name: retouchLayerName("inpaint") }), "success");
    setAiStatus("done", "Done");
  } catch (err) {
    retouchFailed(err);
  } finally {
    btn.disabled = false;
    setTimeout(() => setAiStatus("idle", "Idle"), 3000);
  }
}

async function doRetouchUpscale() {
  const btn = document.getElementById("btn-upscale");
  btn.disabled = true;
  const factor = parseInt(document.getElementById("upscale-scale-select")?.value) || 2;
  try {
    setAiStatus("working", "Upscaling...");
    const res = await Pixeliate.retouch("upscale", { png_b64: retouchPictureB64(), params: { factor } });
    const px = await decodePngPixels(res.png_b64);
    addRetouchLayer(retouchLayerName("upscale"), px, { resize: true });
    log(t('proto.retouch.done', { name: retouchLayerName("upscale") }), "success");
    setAiStatus("done", `Done (${px.w}×${px.h})`);
  } catch (err) {
    retouchFailed(err);
  } finally {
    btn.disabled = false;
    setTimeout(() => setAiStatus("idle", "Idle"), 3000);
  }
}

async function doRetouchRemoveBackground() {
  const btn = document.getElementById("btn-remove-bg");
  btn.disabled = true;
  const bgHex = document.getElementById("bg-color-input")?.value;
  const useBgColor = document.getElementById("bg-color-input")?.dataset?.useColor === "true";
  try {
    setAiStatus("working", "Removing background...");
    const res = await Pixeliate.retouch("remove_background", { png_b64: retouchPictureB64() });
    const px = await decodePngPixels(res.png_b64);
    if (useBgColor) {
      // « fill with the colour »: the transparent pixels take the chosen colour (the layer is opaque then)
      const [r, g, b] = hexToRgbArray(bgHex);
      for (let i = 0; i < px.w * px.h; i++) {
        if (px.data[i * 4 + 3] < 128) {
          px.data[i * 4] = r;
          px.data[i * 4 + 1] = g;
          px.data[i * 4 + 2] = b;
          px.data[i * 4 + 3] = 255;
        }
      }
    }
    addRetouchLayer(retouchLayerName("remove_background"), px, {});
    log(t('proto.retouch.done', { name: retouchLayerName("remove_background") }), "success");
    setAiStatus("done", "Done");
  } catch (err) {
    retouchFailed(err);
  } finally {
    btn.disabled = false;
    setTimeout(() => setAiStatus("idle", "Idle"), 3000);
  }
}

document.getElementById("btn-inpaint-go").addEventListener("click", doRetouchInpaint);

// ── AI Tools: Background Removal & Upscale ──────────────────

function hexToRgbArray(hex) {
  const m = hex.replace("#", "").match(/.{2}/g);
  return m ? [parseInt(m[0], 16), parseInt(m[1], 16), parseInt(m[2], 16)] : [0, 255, 0];
}

/**
 * Get pixel data for the selected AI scope.
 * Returns { pixels: Uint8ClampedArray, width, height, frameIndices: [..] }
 */
function getScopePixels() {
  const scope = document.getElementById("ai-scope-select")?.value || "active";
  const buf = new Uint8ClampedArray(CANVAS_W * CANVAS_H * 4);
  let frameIndices = [];
  if (scope === "all-frames") {
    frameIndices = project.frames.map((_, i) => i);
  } else {
    frameIndices = [project.activeFrame];
  }
  // For "active" and "all-layers", use composited frame
  // For "all-frames", use active layer per frame
  const result = [];
  for (const fi of frameIndices) {
    const b = new Uint8ClampedArray(CANVAS_W * CANVAS_H * 4);
    if (scope === "all-frames") {
      // active layer only
      const lp = project.frames[fi].layerPixels[project.activeLayer];
      for (let i = 0; i < b.length; i++) b[i] = lp[i];
    } else {
      compositeFrameInto(b, fi);
    }
    result.push(b);
  }
  return { frames: result, frameIndices, width: CANVAS_W, height: CANVAS_H, scope };
}

async function doRemoveBackground() {
  const btn = document.getElementById("btn-remove-bg");
  btn.disabled = true;
  const bgHex = document.getElementById("bg-color-input")?.value;
  const useBgColor = document.getElementById("bg-color-input")?.dataset?.useColor;
  const bgColor = useBgColor === "true" ? hexToRgbArray(bgHex) : null;

  try {
    const ready = await ensureModelLoaded();
    if (!ready) return;
    setAiStatus("working", "Removing background...");
    const { frames, frameIndices, width, height, scope } = getScopePixels();
    log(t('log.removing_bg', { scope, count: frameIndices.length })
      + (bgColor ? ', ' + t('log.bg_fill_color', { color: bgHex }) : ', ' + t('log.bg_transparent')));

    const { invoke } = await import("@tauri-apps/api/core");
    let okCount = 0;
    for (let i = 0; i < frames.length; i++) {
      const result = await invoke("remove_background", {
        imagePixels: Array.from(frames[i]),
        width: width,
        height: height,
        bgColor: bgColor,
      });
      if (result.status === "ok") {
        okCount++;
        // Write result to the active layer of the corresponding frame
        const fi = frameIndices[i];
        const lp = project.frames[fi].layerPixels[project.activeLayer];
        for (let j = 0; j < lp.length; j++) lp[j] = result.pixels[j];
        log(t('log.bg_frame_result', { n: fi + 1, message: result.message }), "success");
      } else {
        log(t('log.bg_frame_error', { n: frameIndices[i] + 1, message: result.message }), "error");
        break;
      }
    }
    setAiStatus(okCount > 0 ? "done" : "error", okCount > 0 ? `Done (${okCount} frame${okCount > 1 ? "s" : ""})` : "Error");
    render();
    renderLayerList();
    renderTimeline();
  } catch (err) {
    log(t('log.bg_error', { error: err }), "error");
    setAiStatus("error", "Error");
    console.error(err);
  } finally {
    btn.disabled = false;
    setTimeout(() => setAiStatus("idle", modelLoaded ? "Model ready" : "Idle"), 3000);
  }
}

async function doUpscale() {
  const btn = document.getElementById("btn-upscale");
  btn.disabled = true;
  const scale = parseInt(document.getElementById("upscale-scale-select")?.value) || 2;
  const aiRefine = document.getElementById("upscale-ai-refine")?.checked || false;
  const prompt = document.getElementById("prompt-input")?.value || "detailed pixel art sprite";

  try {
    const ready = await ensureModelLoaded();
    if (!ready) return;
    setAiStatus("working", "Upscaling...");
    const { frames, frameIndices, width, height, scope } = getScopePixels();
    log(t('log.upscaling', { w: width, h: height, w2: width * scale, h2: height * scale, scope, count: frameIndices.length, mode: aiRefine ? t('log.mode_ai_refine') : t('log.mode_nearest') }));

    const { invoke } = await import("@tauri-apps/api/core");
    // Upscale operates on the active frame composite
    const result = await invoke("upscale", {
      imagePixels: Array.from(frames[0]),
      width: width,
      height: height,
      scale: scale,
      method: aiRefine ? "ai" : "nearest",
      aiRefine: aiRefine,
      prompt: prompt,
      steps: parseInt(document.getElementById("steps-input")?.value) || 20,
      guidance: parseFloat(document.getElementById("guidance-input")?.value) || 7.5,
      colors: parseInt(document.getElementById("colors-input")?.value) || 16,
    });

    if (result.status === "ok") {
      log(t('log.upscaled', { message: result.message }), "success");
      // Resize the canvas and create a new layer for the upscaled result
      const newW = result.width;
      const newH = result.height;
      // Resize canvas (this preserves existing layers by scaling them)
      resizeCanvas(newW, newH);
      // Create new layer with upscaled content
      aiGenCounter++;
      addLayer(`Upscaled ${aiGenCounter}`);
      const px = activeLayerPixels();
      for (let j = 0; j < px.length && j < result.pixels.length; j++) {
        px[j] = result.pixels[j];
      }
      setAiStatus("done", `Done (${newW}×${newH})`);
      render();
      renderLayerList();
      renderTimeline();
    } else {
      log(t('log.upscale_error', { error: result.message }), "error");
      setAiStatus("error", "Error");
    }
  } catch (err) {
    log(t('log.upscale_error', { error: err }), "error");
    setAiStatus("error", "Error");
    console.error(err);
  } finally {
    btn.disabled = false;
    setTimeout(() => setAiStatus("idle", modelLoaded ? "Model ready" : "Idle"), 3000);
  }
}

document.getElementById("btn-remove-bg").addEventListener("click", () => {
  // If user wants transparent BG (default), set bgColor to null
  document.getElementById("bg-color-input").dataset.useColor = "false";
  doRetouchRemoveBackground();
});

// Shift+click on remove-bg uses the selected BG color instead
document.getElementById("btn-remove-bg").addEventListener("contextmenu", (e) => {
  e.preventDefault();
  document.getElementById("bg-color-input").dataset.useColor = "true";
  doRetouchRemoveBackground();
});

// Set BG Color: remove background and fill with the selected color
document.getElementById("btn-set-bg-color").addEventListener("click", () => {
  document.getElementById("bg-color-input").dataset.useColor = "true";
  doRetouchRemoveBackground();
});

// Inpaint strength slider: update display value
document.getElementById("inpaint-strength").addEventListener("input", (e) => {
  document.getElementById("inpaint-strength-val").textContent = parseFloat(e.target.value).toFixed(2);
});

document.getElementById("btn-upscale").addEventListener("click", doRetouchUpscale);

// ── Keyboard shortcuts ─────────────────────────────────────

document.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA" || e.target.tagName === "SELECT") return;

  // ? = show shortcuts
  if (e.key === "?" && !e.ctrlKey && !e.metaKey) { e.preventDefault(); showShortcuts(); return; }
  // Ctrl+N = new project
  if ((e.ctrlKey || e.metaKey) && e.key === "n") { e.preventDefault(); if (confirm(t('confirm.new_project'))) { CANVAS_W = 64; CANVAS_H = 64; initProject(64, 64); render(); renderLayerList(); renderTimeline(); zoomFit(); } return; }

  // Ctrl+Z = undo, Ctrl+Y / Ctrl+Shift+Z = redo
  if (e.ctrlKey || e.metaKey) {
    if (e.key === "z" && !e.shiftKey) { e.preventDefault(); undo(); return; }
    if (e.key === "y" || (e.key === "z" && e.shiftKey)) { e.preventDefault(); redo(); return; }
    if (e.key === "e") { e.preventDefault(); document.getElementById("btn-export").click(); return; }
    if (e.key === "o" && !e.shiftKey) { e.preventDefault(); document.getElementById("btn-import").click(); return; }
    if (e.key === "o" && e.shiftKey) { e.preventDefault(); document.getElementById("btn-open-project").click(); return; }
    if (e.key === "s") { e.preventDefault(); document.getElementById("btn-save-project").click(); return; }
  }

  // Frame navigation: ArrowLeft/ArrowRight or comma/period (only when no selection)
  if (!hasSelection) {
    if (e.key === "ArrowLeft" || e.key === ",") { selectFrame(project.activeFrame - 1); return; }
    if (e.key === "ArrowRight" || e.key === ".") { selectFrame(project.activeFrame + 1); return; }
  }

  // Layer navigation: [ and ]
  if (e.key === "[") { project.activeLayer = Math.max(0, project.activeLayer - 1); renderLayerList(); updateStatusBar(); return; }
  if (e.key === "]") { project.activeLayer = Math.min(project.layers.length - 1, project.activeLayer + 1); renderLayerList(); updateStatusBar(); return; }

  // Play/pause: Space
  if (e.key === " ") { e.preventDefault(); togglePlay(); return; }

  // Grid: #
  if (e.key === "#") { document.getElementById("btn-grid").click(); return; }
  // Symmetry: X
  if (e.key === "x" || e.key === "X") { if (!e.ctrlKey && !e.metaKey) { toggleSymmetry(); return; } }
  // Select All: Ctrl+A
  if ((e.ctrlKey || e.metaKey) && e.key === "a") { e.preventDefault(); selectAll(); return; }
  // Deselect: Ctrl+D or Escape
  if ((e.ctrlKey || e.metaKey) && e.key === "d") { e.preventDefault(); clearSelection(); return; }
  if (e.key === "Escape") { e.preventDefault(); clearSelection(); clearOverlay(); return; }

  // Selection operations on real pixels
  if (hasSelection) {
    if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); deleteSelectionContents(); return; }
    if ((e.ctrlKey || e.metaKey) && e.key === "x") { e.preventDefault(); cutSelection(); return; }
    if ((e.ctrlKey || e.metaKey) && e.key === "c") { e.preventDefault(); copySelection(); return; }
    if ((e.ctrlKey || e.metaKey) && e.key === "v") { e.preventDefault(); pasteSelection(); return; }
    if (e.key === "ArrowUp") { e.preventDefault(); moveSelection(0, -1); return; }
    if (e.key === "ArrowDown") { e.preventDefault(); moveSelection(0, 1); return; }
    if (e.key === "ArrowLeft") { e.preventDefault(); moveSelection(-1, 0); return; }
    if (e.key === "ArrowRight") { e.preventDefault(); moveSelection(1, 0); return; }
  }

  const map = { b: "pencil", e: "eraser", g: "fill", i: "eyedropper", m: "inpaint", l: "line", r: "rect", o: "ellipse", n: "resize", s: "rect-select", j: "lasso", w: "magic-wand" };
  const tool = map[e.key.toLowerCase()];
  if (tool) {
    const btn = document.getElementById(`btn-${tool}`);
    if (btn) btn.click();
  }
});

// ════════════════════════════════════════════════════════════
// LANGUAGE CHANGE
// ════════════════════════════════════════════════════════════

// The static markup is translated by applyI18n(); everything the JS builds
// has to be rebuilt when the language changes.
document.addEventListener("langchange", () => {
  applyIcons();
  updateLoraList();
  renderLayerList();
  renderTimeline();
  updateStatusBar();
  updateToolStatus();
  updateCanvasInfo();
  fillCreatureSpeciesOptions();
  fillCreatureElementOptions();
  updateCreatureSpeciesStatus();
  updateCreatureValidateState();
  setCreatureStatus(t('status.idle'), "idle");
  const dialog = document.getElementById("shortcuts-overlay");
  if (dialog && dialog.style.display !== "none") showShortcuts();
});

// ── Init ───────────────────────────────────────────────────

initI18n();
applyIcons();
updateToolStatus();
initProject(CANVAS_W, CANVAS_H);
exposeTestHooks();
buildPalette();
setupColorPickerListeners();
updateColorFromHsv();
applyZoom();
zoomFit();          // start with the whole canvas visible, not cut off
render();
// Keep the canvas fitted while the window or the panels change — until the
// user zooms by hand. The observer watches the frame, not the scroller, so
// the scrollbar it may create cannot feed back into the zoom.
if (typeof ResizeObserver !== "undefined") {
  const _frameEl = document.getElementById("canvas-area");
  if (_frameEl) {
    new ResizeObserver(() => { if (_zoomAuto) zoomFit(); }).observe(_frameEl);
  }
}
renderLayerList();
renderTimeline();
updateUndoRedoButtons();
updateStatusBar();
setupProgressListener();
setupGenerateResultListener();
applyLegacyTools();
setupWizardListeners();
setupModelManagerListeners();
setupLayerPanelListeners();
setupTimelineListeners();
setupExportListeners();
// Populate model selector at startup so user sees available models
populateModelSelector();
log(t('log.ready_log'));

// ── Load LoRAs on startup so they show immediately in the AI panel ──
(async () => {
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const result = await invoke("native_list_loras");
    if (result.status === "ok" && result.loras) {
      availableLoras = result.loras.map(l => typeof l === "string" ? l : l.name);
      updateLoraList();
      log(t('log.loras_found', { count: availableLoras.length }));
    }
  } catch (e) {
    console.log("Initial LoRA load skipped:", e);
  }
})();

// ── Populate model selector at startup ──
(async () => {
  try {
    await populateModelSelector();
  } catch (e) {
    console.log("Initial model populate skipped:", e);
  }
})();

function showRecoveryBanner(parsed, timeStr) {
  // Non-blocking crash-recovery banner (replaces modal confirm()).
  const banner = document.createElement("div");
  banner.id = "recovery-banner";
  banner.style.cssText = [
    "position:fixed", "top:0", "left:50%", "transform:translateX(-50%)",
    "z-index:99999", "background:#2b2b3d", "color:#fff",
    "padding:10px 16px", "border-radius:0 0 8px 8px",
    "box-shadow:0 2px 12px rgba(0,0,0,.5)", "display:flex",
    "gap:12px", "align-items:center", "font-size:13px",
  ].join(";");
  const label = document.createElement("span");
  label.textContent = t('log.recovered', { time: timeStr }) + '.';
  const restore = document.createElement("button");
  restore.textContent = t('dialog.recovery.restore');
  restore.style.cssText = "cursor:pointer;padding:4px 12px;border:none;border-radius:4px;background:#4a90d9;color:#fff";
  restore.onclick = () => {
    deserializeProject(parsed.data);
    log(t('log.recovered', { time: timeStr }), "success");
    banner.remove();
  };
  const discard = document.createElement("button");
  discard.textContent = t('dialog.recovery.discard');
  discard.style.cssText = "cursor:pointer;padding:4px 12px;border:none;border-radius:4px;background:#666;color:#fff";
  discard.onclick = () => {
    localStorage.removeItem(AUTOSAVE_KEY);
    banner.remove();
  };
  banner.append(label, restore, discard);
  document.body.appendChild(banner);
  // Auto-discard after 2 minutes to avoid stuck state in automation
  setTimeout(() => banner.remove(), 120000);
}

// ════════════════════════════════════════════════════════════
// CREATURE TAB — pipeline jobs + sprite-sequence import
//
// Jobs never run inside the sidecar: the frontend asks Rust to
// spawn one Python process per job (invoke("pipeline_start")) and
// listens to the "pipeline_event" stream, filtered by job_id.
//
//   frontend ──invoke("pipeline_start", {job, params})──▶ Rust
//       ◀──listen("pipeline_event")── progress / log / result
// ════════════════════════════════════════════════════════════

const CREATURE_DIRECTIONS = ["S", "SE", "E", "NE", "N", "NW", "W", "SW"];
const CREATURE_KINDS = ["monstre", "personnage", "objet"];
const CREATURE_ELEMENTS = ["feu", "eclair", "eau", "glace", "plante", "roche", "air", "lumiere", "tenebres", "acide"];
const CREATURE_SPRITE_FPS = 10;
const DIRECTION_COLORS = {
  S: "#f38ba8", SE: "#fab387", E: "#f9e2af", NE: "#a6e3a1",
  N: "#89b4fa", NW: "#cba6f7", W: "#f5c2e7", SW: "#94e2d5",
};

// Catalogue snapshot (species id → [class, status, base]).
// Source: experiments/pixel_readability/charpipe/interpreter/catalogue.json
// The interpreter job stays authoritative; this copy only fills the dropdown.
const CREATURE_CATALOGUE = {
  "humain": ["biped", "archetype", "human"],
  "gobelin": ["biped", "archetype", "goblin"],
  "ogre": ["biped", "archetype", "ogre"],
  "singe": ["biped", "archetype", "monkey"],
  "pingouin": ["biped", "archetype", "penguin"],
  "kobold": ["biped", "archetype", "kobold"],
  "golem": ["biped", "approche", "ogre"],
  "squelette": ["biped", "approche", "human"],
  "orc": ["biped", "alias", "ogre"],
  "yeti": ["biped", "approche", "ogre"],
  "minotaure": ["biped", "approche", "ogre"],
  "poussin": ["biped", "approche", "penguin"],
  "mandragore": ["biped", "approche", "goblin"],
  "fee": ["biped", "approche", "human"],
  "arbre vivant": ["biped", "a_creer", ""],
  "rat": ["quadruped", "archetype", "rat"],
  "chat": ["quadruped", "archetype", "cat"],
  "chien": ["quadruped", "archetype", "dog"],
  "loup": ["quadruped", "archetype", "wolf"],
  "renard": ["quadruped", "archetype", "fox"],
  "ours": ["quadruped", "archetype", "bear"],
  "cerf": ["quadruped", "archetype", "deer"],
  "cheval": ["quadruped", "archetype", "horse"],
  "cochon": ["quadruped", "archetype", "pig"],
  "lezard": ["quadruped", "archetype", "lizard"],
  "crocodile": ["quadruped", "archetype", "crocodile"],
  "tortue": ["quadruped", "archetype", "turtle"],
  "dragon": ["quadruped", "archetype", "dragon"],
  "elephant": ["quadruped", "archetype", "elephant"],
  "licorne": ["quadruped", "archetype", "unicorn"],
  "tigre": ["quadruped", "alias", "cat"],
  "herisson": ["quadruped", "approche", "rat"],
  "ecureuil": ["quadruped", "approche", "fox"],
  "mouton": ["quadruped", "approche", "pig"],
  "vache": ["quadruped", "approche", "pig"],
  "chevre": ["quadruped", "approche", "deer"],
  "furet": ["quadruped", "approche", "rat"],
  "taupe": ["quadruped", "approche", "rat"],
  "hippopotame": ["quadruped", "approche", "pig"],
  "griffon": ["quadruped", "approche", "dragon"],
  "scarabee": ["quadruped", "approche", "turtle"],
  "araignee": ["quadruped", "a_creer", ""],
  "scorpion": ["quadruped", "a_creer", ""],
  "crabe": ["quadruped", "a_creer", ""],
  "dauphin": ["swimmer", "archetype", "dolphin"],
  "requin": ["swimmer", "archetype", "shark"],
  "poisson": ["swimmer", "archetype", "fish"],
  "baleine": ["swimmer", "archetype", "whale"],
  "tortue de mer": ["swimmer", "archetype", "seaturtle"],
  "raie": ["swimmer", "approche", "fish"],
  "hippocampe": ["swimmer", "approche", "fish"],
  "phoque": ["swimmer", "approche", "dolphin"],
  "pieuvre": ["swimmer", "a_creer", ""],
  "oiseau": ["flyer", "archetype", "bird"],
  "chouette": ["flyer", "archetype", "owl"],
  "aigle": ["flyer", "archetype", "eagle"],
  "chauve-souris": ["flyer", "archetype", "bat"],
  "abeille": ["flyer", "archetype", "bee"],
  "papillon": ["flyer", "approche", "bee"],
  "libellule": ["flyer", "approche", "bee"],
  "phenix": ["flyer", "approche", "eagle"],
  "grenouille": ["hopper", "archetype", "frog"],
  "lapin": ["hopper", "archetype", "rabbit"],
  "kangourou": ["hopper", "archetype", "kangaroo"],
  "sauterelle": ["hopper", "approche", "frog"],
  "serpent": ["serpent", "archetype", "snake"],
  "cobra": ["serpent", "archetype", "cobra"],
  "ver": ["serpent", "archetype", "worm"],
  "chenille": ["serpent", "archetype", "caterpillar_base"],
  "dragon serpent": ["serpent", "approche", "snake"],
  "escargot": ["serpent", "a_creer", ""],
  "slime": ["blob", "archetype", "slime"],
  "fantome": ["blob", "archetype", "ghost"],
  "champignon": ["blob", "archetype", "mushroom"],
  "feu follet": ["blob", "approche", "ghost"],
  "nuage": ["blob", "approche", "blob_base"],
  "rocher vivant": ["blob", "approche", "blob_base"],
  "oeil volant": ["blob", "approche", "ghost"],
  "meduse": ["blob", "a_creer", ""],
  "plante carnivore": ["blob", "a_creer", ""],
};

// ── Pipeline event hub ──────────────────────────────────────
const _pipelineJobs = new Map();   // job_id → { job, jobId, resolve, reject, done }
const _pipelineOrphans = [];       // events received before the job_id was known
let _pipelineListener = null;

function _pipelineJobIdOf(payload) {
  return String((payload && (payload.job_id ?? payload.jobId)) || "");
}

async function ensurePipelineListener() {
  if (_pipelineListener) return _pipelineListener;
  _pipelineListener = (async () => {
    const { listen } = await import("@tauri-apps/api/event");
    await listen("pipeline_event", (event) => {
      const payload = (event && event.payload) || {};
      const entry = _pipelineJobs.get(_pipelineJobIdOf(payload));
      if (!entry) { _pipelineOrphans.push(payload); return; }
      _dispatchPipelineEvent(entry, payload);
    });
  })();
  return _pipelineListener;
}

function _dispatchPipelineEvent(entry, payload) {
  const type = payload.type;
  if (type === "progress") { entry.onProgress?.(payload); return; }
  if (type === "log") { entry.onLog?.(payload); return; }
  if (type === "partial") { entry.onPartial?.(payload); return; }
  if (type === "ask") { entry.onAsk?.(payload); return; }
  if (type === "ask_timeout") { entry.onAskTimeout?.(payload); return; }
  if (type !== "result") return;
  entry.done = true;
  // Rust may send the job fields at the top level or nested under "result"
  const nested = (payload.result && typeof payload.result === "object") ? payload.result : null;
  const data = nested ? { ...payload, ...nested } : payload;
  const status = data.status;
  if (status === "ok") {
    entry.resolve(data);
  } else if (status === "cancelled") {
    const err = new Error("Job annulé");
    err.cancelled = true;
    entry.reject(err);
  } else {
    const err = new Error(data.message || `Échec du job « ${entry.job} »`);
    err.payload = data;
    entry.reject(err);
  }
}

/**
 * Start a pipeline job and wait for its result.
 * @returns {{jobId: string, promise: Promise<object>}}
 */
async function runPipelineJob(job, params, handlers = {}) {
  await ensurePipelineListener();
  const { invoke } = await import("@tauri-apps/api/core");
  let res;
  try {
    res = await invoke("pipeline_start", { job, params: params || {} });
  } catch (err) {
    throw new Error(`Job « ${job} » indisponible : ${err}`);
  }
  const jobId = (typeof res === "string") ? res
               : (res && typeof res === "object" ? String(res.job_id ?? res.jobId ?? res.id ?? "") : "");
  if (!jobId) throw new Error(`Job « ${job} » : identifiant de job manquant`);

  const entry = {
    job,
    jobId,
    onProgress: handlers.onProgress,
    onLog: handlers.onLog,
    onPartial: handlers.onPartial,
    onAsk: handlers.onAsk,
    onAskTimeout: handlers.onAskTimeout,
    done: false,
  };
  const promise = new Promise((resolve, reject) => { entry.resolve = resolve; entry.reject = reject; });
  entry.promise = promise;
  _pipelineJobs.set(jobId, entry);

  // Replay the events that landed before the job id was known.
  for (let i = _pipelineOrphans.length - 1; i >= 0; i--) {
    const p = _pipelineOrphans[i];
    if (_pipelineJobIdOf(p) === jobId) {
      _pipelineOrphans.splice(i, 1);
      _dispatchPipelineEvent(entry, p);
    }
  }
  return { jobId, promise };
}

async function cancelPipelineJob(jobId) {
  if (!jobId) return;
  const { invoke } = await import("@tauri-apps/api/core");
  try {
    await invoke("pipeline_cancel", { job_id: jobId, jobId });
  } catch (err) {
    log(t('log.job_cancel_error', { error: err }), "error");
  }
}

async function pipelineStatus() {
  const { invoke } = await import("@tauri-apps/api/core");
  let jobs = [];
  try {
    const res = await invoke("pipeline_list");
    jobs = Array.isArray(res) ? res : (res?.jobs || res?.running || []);
  } catch (err) {
    jobs = [];
  }
  return {
    status: "ok",
    jobs,
    local: Array.from(_pipelineJobs.values()).map(e => ({ job_id: e.jobId, job: e.job, done: e.done })),
  };
}

// ── Toasts ──────────────────────────────────────────────────
function showToast(message, kind = "info") {
  let host = document.getElementById("toast-host");
  if (!host) {
    host = document.createElement("div");
    host.id = "toast-host";
    document.body.appendChild(host);
  }
  const el = document.createElement("div");
  el.className = `toast toast-${kind}`;
  el.textContent = message;
  host.appendChild(el);
  setTimeout(() => {
    el.classList.add("toast-out");
    setTimeout(() => el.remove(), 320);
  }, 3400);
  return el;
}

// ── PNG decoding (base64 → RGBA) ───────────────────────────
async function decodePngBase64(b64) {
  if (typeof b64 !== "string" || b64.length === 0) throw new Error("Image PNG vide");
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const blob = new Blob([bytes], { type: "image/png" });

  if (typeof createImageBitmap === "function" && typeof OffscreenCanvas === "function") {
    const bmp = await createImageBitmap(blob);
    const w = bmp.width, h = bmp.height;
    const off = new OffscreenCanvas(w, h);
    const octx = off.getContext("2d");
    octx.drawImage(bmp, 0, 0);
    const data = octx.getImageData(0, 0, w, h).data;
    if (bmp.close) bmp.close();
    return { width: w, height: h, data };
  }
  // Fallback: Image + a detached canvas
  const url = URL.createObjectURL(blob);
  const img = new Image();
  await new Promise((resolve, reject) => {
    img.onload = resolve;
    img.onerror = () => reject(new Error("Image PNG illisible"));
    img.src = url;
  });
  const c = document.createElement("canvas");
  c.width = img.naturalWidth || img.width;
  c.height = img.naturalHeight || img.height;
  const cx = c.getContext("2d");
  cx.drawImage(img, 0, 0);
  const data = cx.getImageData(0, 0, c.width, c.height).data;
  URL.revokeObjectURL(url);
  return { width: c.width, height: c.height, data };
}

// Nearest-neighbour copy of a decoded image into a W×H×4 buffer
function copyPixelsInto(dst, img) {
  const sw = img.width, sh = img.height;
  const dw = CANVAS_W, dh = CANVAS_H;
  if (!sw || !sh) return;
  for (let y = 0; y < dh; y++) {
    const sy = Math.min(sh - 1, Math.floor((y * sh) / dh));
    for (let x = 0; x < dw; x++) {
      const sx = Math.min(sw - 1, Math.floor((x * sw) / dw));
      const si = (sy * sw + sx) * 4;
      const di = (y * dw + x) * 4;
      dst[di] = img.data[si];
      dst[di + 1] = img.data[si + 1];
      dst[di + 2] = img.data[si + 2];
      dst[di + 3] = img.data[si + 3];
    }
  }
}

// A brand-new empty document (1 blank frame, no tag) — importing into it
// replaces the placeholder frame instead of appending 128 empty ones.
function isProjectPristine() {
  if (project.tags.length > 0) return false;
  if (project.frames.length !== 1) return false;
  const buf = project.frames[0]?.layerPixels?.[0];
  if (!buf) return true;
  for (let i = 3; i < buf.length; i += 4) if (buf[i] !== 0) return false;
  return true;
}

/**
 * Import a sprite sequence into the editor.
 *
 *  - ONE shared layer ("Sprites <clip>") holds every frame — never one layer
 *    per frame (128 layers would make the layer panel unusable).
 *  - 16 frames per direction, one tag per direction named "<clip> <V>", 10 fps.
 *  - The canvas is resized to the sequence size (128 px for our pipelines).
 *  - The undo history is cleared (the editor's undo is scoped to one layer of
 *    one frame, so a document-wide import cannot be undone pixel by pixel).
 *
 * @param {{width:number, height:number, directions:Array, clipName:string}} seq
 */
async function importSpriteSequence({ width, height, directions, clipName } = {}) {
  const clip = (clipName || "sprites").trim() || "sprites";
  if (!Array.isArray(directions) || directions.length === 0) {
    throw new Error("Séquence vide : aucune direction à importer");
  }
  const targetW = Math.max(1, Math.min(256, Math.round(Number(width) || 128)));
  const targetH = Math.max(1, Math.min(256, Math.round(Number(height) || 128)));

  // 1 — collect the frames per direction, in the canonical order
  const byDir = new Map();
  for (const d of directions) {
    if (!d || !Array.isArray(d.frames) || d.frames.length === 0) continue;
    const key = String(d.dir || d.direction || "").toUpperCase();
    if (!byDir.has(key)) byDir.set(key, d.frames);
  }
  if (byDir.size === 0) throw new Error("Séquence vide : aucune frame exploitable");
  const dirOrder = CREATURE_DIRECTIONS.filter(v => byDir.has(v));
  for (const key of byDir.keys()) if (!dirOrder.includes(key)) dirOrder.push(key);

  const counts = new Map();
  const pending = [];
  for (const dir of dirOrder) {
    const frames = byDir.get(dir);
    counts.set(dir, frames.length);
    frames.forEach((b64, i) => pending.push({ dir, index: i, b64 }));
  }

  // 2 — decode every frame (base64 PNG → RGBA)
  const decoded = await Promise.all(pending.map(async (item) => {
    const img = await decodePngBase64(item.b64);
    return { ...item, img };
  }));

  // 3 — canvas
  const pristine = isProjectPristine();
  if (CANVAS_W !== targetW || CANVAS_H !== targetH) resizeCanvas(targetW, targetH);

  // 4 — the shared layer
  const layerName = `Sprites ${clip}`;
  let layerIdx = project.layers.findIndex(l => l.name === layerName);
  if (layerIdx < 0) {
    addLayer(layerName);
    layerIdx = project.layers.length - 1;
  }

  // 5 — build the frames (one buffer per layer, the sprite layer carries the pixels)
  const newFrames = decoded.map(item => {
    const layerPixels = project.layers.map(() => createTransparentBuffer(CANVAS_W, CANVAS_H));
    copyPixelsInto(layerPixels[layerIdx], item.img);
    return { layerPixels, duration: Math.round(1000 / CREATURE_SPRITE_FPS) };
  });

  // 6 — splice them in (a previous import of the same clip is replaced in place)
  const clipTags = project.tags.filter(t => t.name.startsWith(`${clip} `));
  let startIdx;
  if (clipTags.length) {
    startIdx = Math.min(...clipTags.map(t => t.start));
    const endIdx = Math.max(...clipTags.map(t => t.end));
    const replaced = project.frames.splice(startIdx, endIdx - startIdx + 1);
    replaced.forEach((frame, i) => {
      if (!newFrames[i]) return;
      frame.layerPixels.forEach((buf, li) => {
        if (li !== layerIdx) newFrames[i].layerPixels[li].set(buf);
      });
    });
    project.frames.splice(startIdx, 0, ...newFrames);
    project.tags = project.tags.filter(t => !clipTags.includes(t));
  } else if (pristine) {
    startIdx = 0;
    project.frames = newFrames;
  } else {
    startIdx = project.frames.length;
    project.frames.push(...newFrames);
  }

  // 7 — one tag per direction
  let cursor = startIdx;
  const tags = [];
  for (const dir of dirOrder) {
    const count = counts.get(dir);
    const tag = {
      name: `${clip} ${dir}`,
      color: DIRECTION_COLORS[dir] || "#89b4fa",
      start: cursor,
      end: cursor + count - 1,
      fps: CREATURE_SPRITE_FPS,
    };
    project.tags.push(tag);
    tags.push(tag);
    cursor += count;
  }

  // 8 — finalise
  project.activeLayer = layerIdx;
  project.activeFrame = startIdx;
  undoStack = [];
  redoStack = [];
  updateUndoRedoButtons();
  render();
  renderLayerList();
  renderTimeline();
  updateStatusBar();
  zoomFit();          // show the whole imported sprite, not a corner of it
  showToast(t('toast.import_clip', { clip, frames: newFrames.length, dirs: dirOrder.length }), "success");
  log(t('log.sequence_imported', { clip, count: newFrames.length, tags: dirOrder.length, layer: layerName }), "success");

  return {
    status: "ok",
    clip,
    layer: layerName,
    frames: newFrames.length,
    tags: tags.map(t => t.name),
    width: CANVAS_W,
    height: CANVAS_H,
  };
}

// ── Creature tab: DOM + flow ───────────────────────────────
function creatureDom() {
  return {
    request: document.getElementById("creature-request-input"),
    interpret: document.getElementById("btn-creature-interpret"),
    kind: document.getElementById("creature-kind-select"),
    species: document.getElementById("creature-species-select"),
    speciesStatus: document.getElementById("creature-species-status"),
    element: document.getElementById("creature-element-select"),
    guideBox: document.getElementById("creature-guide-box"),
    guideImg: document.getElementById("creature-guide-img"),
    guideStatus: document.getElementById("creature-guide-status"),
    validate: document.getElementById("btn-creature-validate"),
    validateEstimate: document.getElementById("creature-validate-estimate"),
    validateReason: document.getElementById("creature-validate-reason"),
    progressBox: document.getElementById("creature-progress-box"),
    progressFill: document.getElementById("creature-progress-fill"),
    progressStage: document.getElementById("creature-progress-stage"),
    cancel: document.getElementById("btn-creature-cancel"),
    importBtn: document.getElementById("btn-creature-import"),
  };
}

let _creatureRunnable = null;      // runnable chain of the current guide ("blob" | null)
let _creatureRunningJob = null;    // job_id of the running blob job

// Only the blob family has a generation chain today: say it instead of
// leaving a greyed-out button with no explanation.
const CREATURE_NO_CHAIN_REASON = () => t('creature.no_chain');

function updateCreatureValidateState() {
  const d = creatureDom();
  const runnable = _creatureRunnable === "blob";
  if (d.validate) {
    d.validate.disabled = !runnable;
    d.validate.title = runnable
      ? t('creature.validate_title')
      : CREATURE_NO_CHAIN_REASON();
  }
  if (d.validateReason) {
    d.validateReason.textContent = CREATURE_NO_CHAIN_REASON();
    d.validateReason.style.display = runnable ? "none" : "block";
  }
  if (d.validateEstimate) {
    d.validateEstimate.style.display = "block";
  }
}

function fillCreatureSpeciesOptions(extra = []) {
  const sel = creatureDom().species;
  if (!sel) return;
  const ids = new Set(Object.keys(CREATURE_CATALOGUE));
  for (const e of extra) if (e) ids.add(String(e));
  const current = sel.value;
  sel.innerHTML = "";
  for (const id of ids) {
    const opt = document.createElement("option");
    opt.value = id;
    const meta = CREATURE_CATALOGUE[id];
    opt.textContent = meta ? `${id} (${t('creature.class.' + meta[0])})` : id;
    sel.appendChild(opt);
  }
  if (ids.has(current)) sel.value = current;
}

function fillCreatureElementOptions() {
  const sel = creatureDom().element;
  if (!sel) return;
  sel.innerHTML = "";
  for (const el of CREATURE_ELEMENTS) {
    const opt = document.createElement("option");
    opt.value = el;
    opt.textContent = t('creature.element.' + el) || el;
    sel.appendChild(opt);
  }
  const none = document.createElement("option");
  none.value = "none";
  none.textContent = t('creature.element.none');
  sel.appendChild(none);
}

function setCreatureStatus(text, state = "idle") {
  const dot = document.querySelector(".status-dot");
  const label = document.querySelector(".status-text");
  if (dot) dot.className = `status-dot ${state}`;
  if (label) label.textContent = text;
}

function setCreatureProgress(pct, stageText) {
  const d = creatureDom();
  const p = Math.max(0, Math.min(100, Number(pct) || 0));
  if (d.progressFill) d.progressFill.style.width = p + "%";
  if (d.progressStage) d.progressStage.textContent = stageText || "";
}

function creatureProgressText(payload) {
  const stage = payload.stage ? String(payload.stage) : "";
  const msg = payload.message ? String(payload.message) : "";
  const pct = (payload.pct !== undefined && payload.pct !== null) ? ` — ${Math.round(payload.pct)} %` : "";
  return [stage, msg].filter(Boolean).join(" · ") + pct;
}

function updateCreatureSpeciesStatus(info = null) {
  const d = creatureDom();
  if (!d.speciesStatus) return;
  const id = d.species?.value || "";
  const meta = info || CREATURE_CATALOGUE[id];
  const cls = meta?.class || meta?.[0] || "";
  const status = meta?.status || meta?.[1] || "absent";
  const base = meta?.base !== undefined ? meta.base : (meta?.[2] || "");
  let text;
  switch (status) {
    case "archetype": text = t('creature.status.archetype', { base: base || id }); break;
    case "alias": text = t('creature.status.alias', { base }); break;
    case "approche": text = base ? t('creature.status.approach', { base }) : t('creature.status.approach_generic'); break;
    case "a_creer": text = t('creature.status.to_create'); break;
    default: text = t('creature.status.absent')
  }
  d.speciesStatus.textContent = t('creature.species_status', {
    id: id || "—",
    class: cls ? t('creature.class.' + cls) : "?",
    status: text,
  });
}

function applyCreatureInterpret(res) {
  const d = creatureDom();
  const kind = String(res.kind || "monstre");
  if (d.kind) {
    if (!Array.from(d.kind.options).some(o => o.value === kind)) {
      const opt = document.createElement("option");
      opt.value = kind; opt.textContent = kind;
      d.kind.appendChild(opt);
    }
    d.kind.value = kind;
  }
  const species = String(res.species || "absent");
  fillCreatureSpeciesOptions([species]);
  if (d.species) d.species.value = species;
  const element = String(res.element || "none");
  if (d.element) {
    if (!Array.from(d.element.options).some(o => o.value === element)) {
      const opt = document.createElement("option");
      opt.value = element; opt.textContent = t('creature.element.' + element) || element;
      d.element.appendChild(opt);
    }
    d.element.value = element;
  }
  updateCreatureSpeciesStatus(res.species_info || null);
}

function applyCreatureGuide(res) {
  const d = creatureDom();
  _creatureRunnable = res.runnable_chain || null;
  if (res.guide_png_b64) {
    if (d.guideImg) d.guideImg.src = `data:image/png;base64,${res.guide_png_b64}`;
    if (d.guideBox) d.guideBox.style.display = "block";
  } else {
    if (d.guideImg) d.guideImg.removeAttribute("src");
    if (d.guideBox) d.guideBox.style.display = "none";
  }
  if (d.guideStatus) {
    d.guideStatus.textContent = res.status_text
      || (res.body ? t('creature.status.guide_body', { body: res.body }) : t('creature.status.guide_no_body'));
  }
  updateCreatureValidateState();
}

async function creatureInterpretJob(text, engine) {
  const params = { text: text || "" };
  if (engine) params.engine = engine;
  const { promise } = await runPipelineJob("interpret", params);
  return promise;
}

async function creatureGuideJob(species) {
  const { promise } = await runPipelineJob("guide", { species: species || "" });
  return promise;
}

async function creatureImportFromPath(path, clipName) {
  const clip = (clipName || "sprites").trim() || "sprites";
  const { promise } = await runPipelineJob("load_sprites", {
    path, clip_name: clip, clip,
  });
  const res = await promise;
  return importSpriteSequence({
    width: res.width,
    height: res.height,
    directions: res.directions,
    clipName: clip,
  });
}

async function importCreatureClips(clips) {
  const out = [];
  for (const clip of clips || []) {
    const name = clip.clip || clip.name || "sprites";
    out.push(await creatureImportFromPath(clip.path, name));
  }
  return out;
}

async function refreshCreatureGuide() {
  const d = creatureDom();
  const species = d.species?.value || "";
  if (!species || species === "absent") {
    _creatureRunnable = null;
    if (d.guideBox) d.guideBox.style.display = "none";
    updateCreatureValidateState();
    return null;
  }
  try {
    const res = await creatureGuideJob(species);
    applyCreatureGuide(res);
    return res;
  } catch (err) {
    _creatureRunnable = null;
    if (d.guideBox) d.guideBox.style.display = "none";
    updateCreatureValidateState();
    if (d.guideStatus) d.guideStatus.textContent = t('creature.status.guide_unavailable', { error: err.message });
    log(t('log.guide_unavailable', { species, error: err.message }), "error");
    return null;
  }
}

async function creatureInterpretFlow(engine) {
  const d = creatureDom();
  const text = (d.request?.value || "").trim();
  if (!text) {
    showToast(t('toast.creature_empty'), "warn");
    return null;
  }
  if (d.interpret) d.interpret.disabled = true;
  setCreatureStatus(t('creature.status.interpreting'), "working");
  try {
    const res = await creatureInterpretJob(text, engine);
    applyCreatureInterpret(res);
    setCreatureStatus(t('creature.status.interpreted', { kind: res.kind, species: res.species, element: res.element }), "done");
    await refreshCreatureGuide();
    return res;
  } catch (err) {
    setCreatureStatus(t('creature.status.interpret_failed', { error: err.message }), "error");
    showToast(t('toast.creature_failed', { error: err.message }), "error");
    log(t('log.interpret_error', { error: err.message }), "error");
    return null;
  } finally {
    if (d.interpret) d.interpret.disabled = false;
  }
}

async function creatureRunFlow() {
  const d = creatureDom();
  if (_creatureRunnable !== "blob") {
    showToast(t('toast.creature_no_chain'), "warn");
    return null;
  }
  const element = d.element?.value || "none";
  const description = (d.request?.value || "").trim();
  if (d.validate) d.validate.disabled = true;
  if (d.progressBox) d.progressBox.style.display = "block";
  setCreatureProgress(0, t('creature.status.starting'));
  setCreatureStatus(t('creature.status.generating'), "working");
  try {
    const { jobId, promise } = await runPipelineJob("blob_monster", { element, description }, {
      onProgress: (payload) => setCreatureProgress(payload.pct, creatureProgressText(payload)),
      onLog: (payload) => log(`[${element}] ${payload.message || ""}`),
    });
    _creatureRunningJob = jobId;
    const res = await promise;
    _creatureRunningJob = null;
    setCreatureProgress(100, t('creature.status.chain_done'));
    const imports = await importCreatureClips(res.clips || []);
    const total = imports.reduce((n, i) => n + i.frames, 0);
    setCreatureStatus(t('creature.status.frames_imported', { count: total }), "done");
    showToast(t('toast.creature_chain_done', { count: total }), "success");
    return { ...res, imports };
  } catch (err) {
    _creatureRunningJob = null;
    if (err.cancelled) {
      setCreatureProgress(0, t('creature.status.cancelled'));
      setCreatureStatus(t('creature.status.cancelled'), "idle");
      showToast(t('toast.creature_cancelled'), "warn");
    } else {
      setCreatureProgress(0, t('creature.status.failed', { error: err.message }));
      setCreatureStatus(t('creature.status.failed', { error: err.message }), "error");
      showToast(t('toast.creature_failed', { error: err.message }), "error");
      log(t('log.blob_chain_error', { error: err.message }), "error");
    }
    return null;
  } finally {
    if (d.progressBox) setTimeout(() => { if (d.progressBox) d.progressBox.style.display = "none"; }, 1500);
    updateCreatureValidateState();
  }
}

// ── Import-sequence dialog ─────────────────────────────────
let _importOutputs = [];

function fillImportOutputs(outputs) {
  _importOutputs = outputs || [];
  const sel = document.getElementById("import-seq-output");
  if (!sel) return;
  sel.innerHTML = "";
  const none = document.createElement("option");
  none.value = "";
  none.textContent = t('dialog.import.none');
  sel.appendChild(none);
  _importOutputs.forEach((o, i) => {
    const opt = document.createElement("option");
    opt.value = String(i);
    opt.textContent = o.name || o.path || `sortie ${i + 1}`;
    sel.appendChild(opt);
  });
  // Preselect the first available output instead of leaving the list on
  // "— aucune —" while four outputs exist.
  if (_importOutputs.length) sel.value = "0";
  fillImportClips(_importOutputs[0] || null);
  // ...and fill its folder, or "Importer" stays greyed until the user re-picks the same output.
  const pathEl = document.getElementById("import-seq-path");
  if (pathEl && _importOutputs[0]?.path) pathEl.value = _importOutputs[0].path;
  updateImportLoadButton();
}

// "Importer" only works with a folder: keep it greyed out until there is one.
function updateImportLoadButton() {
  const btn = document.getElementById("import-seq-load");
  const pathEl = document.getElementById("import-seq-path");
  if (btn) btn.disabled = !((pathEl?.value || "").trim());
}

function fillImportClips(output) {
  const sel = document.getElementById("import-seq-clip");
  if (!sel) return;
  sel.innerHTML = "";
  const auto = document.createElement("option");
  auto.value = "";
  auto.textContent = t('dialog.import.auto');
  sel.appendChild(auto);
  for (const c of (output?.clips || [])) {
    const opt = document.createElement("option");
    opt.value = c.clip || c.name || "";
    const frames = c.frames ? ` (${c.frames} f.)` : "";
    opt.textContent = `${c.clip || c.name}${frames}`;
    sel.appendChild(opt);
  }
}

// Each clip carries its own sprites folder — use it when the user picks one.
function applyImportClipPath() {
  const out = _importOutputs[Number(document.getElementById("import-seq-output")?.value)];
  const clipName = document.getElementById("import-seq-clip")?.value || "";
  const clip = (out?.clips || []).find(c => (c.clip || c.name) === clipName);
  const pathEl = document.getElementById("import-seq-path");
  if (pathEl && clip?.path) pathEl.value = clip.path;
}

async function openImportSequenceDialog() {
  const dlg = document.getElementById("import-seq-dialog");
  if (!dlg) return;
  const status = document.getElementById("import-seq-status");
  const pathEl = document.getElementById("import-seq-path");
  dlg.style.display = "flex";
  fillImportOutputs([]);
  if (pathEl) pathEl.value = "";
  updateImportLoadButton();
  if (status) status.textContent = t('dialog.import.loading');
  try {
    const { promise } = await runPipelineJob("list_outputs", {});
    const res = await promise;
    const outputs = res.outputs || [];
    fillImportOutputs(outputs);
    if (status) {
      status.textContent = outputs.length
        ? t('dialog.import.outputs_count', { count: outputs.length })
        : t('dialog.import.no_output');
    }
  } catch (err) {
    if (status) status.textContent = t('dialog.import.outputs_unavailable', { error: err.message });
  }
}

function setupImportSequenceDialog() {
  const dlg = document.getElementById("import-seq-dialog");
  if (!dlg) return;
  document.getElementById("import-seq-cancel")?.addEventListener("click", () => {
    dlg.style.display = "none";
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && dlg.style.display !== "none") dlg.style.display = "none";
  });
  document.getElementById("import-seq-output")?.addEventListener("change", (e) => {
    const out = _importOutputs[Number(e.target.value)];
    const pathEl = document.getElementById("import-seq-path");
    if (pathEl && out) pathEl.value = out.path || "";
    fillImportClips(out);
    applyImportClipPath();
    updateImportLoadButton();
  });
  document.getElementById("import-seq-clip")?.addEventListener("change", () => {
    applyImportClipPath();
    updateImportLoadButton();
  });
  document.getElementById("import-seq-path")?.addEventListener("input", () => {
    updateImportLoadButton();
  });
  document.getElementById("import-seq-load")?.addEventListener("click", async () => {
    const btn = document.getElementById("import-seq-load");
    const pathEl = document.getElementById("import-seq-path");
    const clipEl = document.getElementById("import-seq-clip");
    const status = document.getElementById("import-seq-status");
    const path = (pathEl?.value || "").trim();
    if (!path) {
      if (status) status.textContent = t('dialog.import.need_path');
      return;
    }
    if (btn) btn.disabled = true;
    if (status) status.textContent = t('dialog.import.loading_frames');
    try {
      const res = await creatureImportFromPath(path, clipEl?.value || "sprites");
      if (status) status.textContent = t('dialog.import.done', { frames: res.frames, tags: res.tags.length });
      showToast(t('toast.import_done', { count: res.frames }), "success");
      setTimeout(() => { dlg.style.display = "none"; }, 900);
    } catch (err) {
      if (status) status.textContent = t('dialog.import.failed', { error: err.message });
      showToast(t('toast.import_failed', { error: err.message }), "error");
    } finally {
      if (btn) btn.disabled = false;
    }
  });
}

function setupCreatureListeners() {
  const d = creatureDom();
  if (!d.request) return;
  fillCreatureSpeciesOptions();
  fillCreatureElementOptions();
  updateCreatureSpeciesStatus();
  updateCreatureValidateState();

  d.interpret?.addEventListener("click", () => { creatureInterpretFlow(); });
  d.species?.addEventListener("change", () => {
    updateCreatureSpeciesStatus();
    refreshCreatureGuide();
  });
  d.validate?.addEventListener("click", () => { creatureRunFlow(); });
  d.cancel?.addEventListener("click", async () => {
    if (!_creatureRunningJob) {
      showToast(t('toast.no_generation'), "warn");
      return;
    }
    setCreatureStatus(t('creature.status.cancelling'), "working");
    await cancelPipelineJob(_creatureRunningJob);
  });
  d.importBtn?.addEventListener("click", () => { openImportSequenceDialog(); });
}

// ── Auto-save & crash recovery ──────────────────────────────
checkCrashRecovery();
startAutoSave();
// Save on page hide (tab close / minimize)
window.addEventListener("beforeunload", autoSave);

// The Creature tab and the import dialog are wired here: the module-level
// constants they read (catalogue, directions) are declared above.
setupCreatureListeners();
setupImportSequenceDialog();

// ════════════════════════════════════════════════════════════
// Export functions to window so llm-bridge.js can access them
// (ES modules loaded via <script type="module"> don't share scope)
// ════════════════════════════════════════════════════════════
window.CANVAS_W = CANVAS_W; window.CANVAS_H = CANVAS_H;
Object.defineProperty(window, 'CANVAS_W', { get: () => CANVAS_W, set: v => { CANVAS_W = v; } });
Object.defineProperty(window, 'CANVAS_H', { get: () => CANVAS_H, set: v => { CANVAS_H = v; } });
Object.defineProperty(window, 'project', { get: () => project });
Object.defineProperty(window, 'currentTool', { get: () => currentTool });
window.setPixel = setPixel;
window.floodFill = floodFill;
window.clearCanvas = clearCanvas;
window.resizeCanvas = resizeCanvas;
window.pushUndo = pushUndo;
window.render = render;
window.renderLayerList = renderLayerList;
window.renderTimeline = renderTimeline;
window.updateStatusBar = updateStatusBar;
window.addLayer = addLayer;
window.duplicateLayer = duplicateLayer;
window.deleteLayer = deleteLayer;
window.selectFrame = selectFrame;
window.addFrame = addFrame;
window.duplicateFrame = duplicateFrame;
window.startPlay = startPlay;
window.stopPlay = stopPlay;
window.isPlaying = () => isPlaying;
window.generateArt = generateArt;
window.doUpscale = doUpscale;
window.serializeProject = serializeProject;
window.undo = undo;
window.redo = redo;
window.hexToRgb = hexToRgb;
window.activeLayerPixels = activeLayerPixels;
window.getScopePixels = getScopePixels;
window.ensureModelLoaded = ensureModelLoaded;
window.setAiStatus = setAiStatus;
window.log = log;
window.doSheetExport = typeof doSheetExport !== 'undefined' ? doSheetExport : null;
window.canvas = canvas;
window.doRemoveBackgroundWithColor = null; // set by llm-bridge.js

// Creature / pipeline API — used by the command bus (llm-bridge.js) and the e2e
window.__CREATURE__ = {
  interpret: (text, engine) => creatureInterpretJob(text, engine),
  guide: (species) => creatureGuideJob(species),
  runJob: (job, params) => runPipelineJob(job, params || {}).promise,
  runBlob: async (element, description) => {
    const { promise } = await runPipelineJob("blob_monster", { element, description });
    const res = await promise;
    res.imports = await importCreatureClips(res.clips || []);
    return res;
  },
  importSprites: (path, clip) => creatureImportFromPath(path, clip),
  importSpriteSequence: (payload) => importSpriteSequence(payload),
  listOutputs: async () => {
    const { promise } = await runPipelineJob("list_outputs", {});
    const res = await promise;
    return res.outputs || [];
  },
  pipelineStatus: () => pipelineStatus(),
  state: () => ({ runnable: _creatureRunnable, runningJob: _creatureRunningJob }),
  // UI flows (e2e drives the real UI through these)
  ui: {
    interpret: (engine) => creatureInterpretFlow(engine),
    guide: () => refreshCreatureGuide(),
    run: () => creatureRunFlow(),
    openImportDialog: () => openImportSequenceDialog(),
  },
};

// ── LLM Bridge setup (command bus + chat) ───────────────────

// Setup the command bus (HTTP API listener)
if (typeof setupCommandBus === "function") {
  setupCommandBus().catch(err => console.error("Command bus setup failed:", err));
}

// ════════════════════════════════════════════════════════════
// RIGHT PANEL TAB SWITCHING
// ════════════════════════════════════════════════════════════

document.querySelectorAll('.panel-tab').forEach(tab => {
  tab.addEventListener('click', () => {
    const target = tab.dataset.tab;
    // the AI panel is a legacy panel: it only opens when the legacy tools are on
    if (target === 'ai' && !legacyToolsOn()) return;
    // Update tab buttons
    document.querySelectorAll('.panel-tab').forEach(t => t.classList.remove('active'));
    tab.classList.add('active');
    // Show/hide panels
    document.querySelectorAll('.panel-content').forEach(p => p.style.display = 'none');
    const panel = document.getElementById('tab-' + target);
    // Créer / Qualité are flex columns (sticky footer, pinned chat input).
    if (panel) panel.style.display = (target === 'ai' || target === 'chat' || target === 'creer' || target === 'quality') ? 'flex' : 'block';
    // If switching to chat tab, initialize chat
    if (target === 'chat' && typeof setupChatPanel === "function") {
      setupChatPanel().catch(err => console.error("Chat panel setup failed:", err));
    }
    // The prototype's "Créer" panel is a chat-first surface.
    document.dispatchEvent(new CustomEvent('pixeliate:tab', { detail: { tab: target } }));
  });
});

// Chat toggle button in menu bar → switches to the Créer tab
document.getElementById("btn-chat-toggle").addEventListener("click", () => {
  const chatTab = document.querySelector('.panel-tab[data-tab="creer"]')
    || document.querySelector('.panel-tab[data-tab="chat"]');
  if (chatTab) chatTab.click();
});

// ════════════════════════════════════════════════════════════
// AI SUB-TABS (Generate | Inpaint | Tools)
// ════════════════════════════════════════════════════════════

document.querySelectorAll('.ai-subtab').forEach(tab => {
  tab.addEventListener('click', () => {
    const target = tab.dataset.aisubtab;
    document.querySelectorAll('.ai-subtab').forEach(t => t.classList.remove('active'));
    tab.classList.add('active');
    document.querySelectorAll('.ai-subpanel').forEach(p => p.style.display = 'none');
    const panel = document.getElementById('aisub-' + target);
    if (panel) panel.style.display = 'flex';
  });
});

// (The old top-bar Inpaint button auto-switch has been removed —
//  the Inpaint button now lives inside the Inpaint subtab directly.)

// ════════════════════════════════════════════════════════════
// SELECTION ACTION BUTTONS
// ════════════════════════════════════════════════════════════

const _selBtn = (id, fn) => {
  const el = document.getElementById(id);
  if (el) el.addEventListener("click", fn);
};
_selBtn("btn-sel-all",     () => { selectAll(); log(t('log.selected_all'), "info"); });
_selBtn("btn-sel-none",    () => { clearSelection(); log(t('log.selection_cleared'), "info"); });
_selBtn("btn-sel-invert",  invertSelection);
_selBtn("btn-sel-grow",    () => growSelection(1));
_selBtn("btn-sel-shrink",  () => shrinkSelection(1));
_selBtn("btn-sel-feather", () => featherSelection(1));

// Sync inpaint prompt input with main prompt input (one-way: inpaint→main)
const _inpPromptEl = document.getElementById("inpaint-prompt-input");
const _mainPromptEl = document.getElementById("prompt-input");
if (_inpPromptEl && _mainPromptEl) {
  _inpPromptEl.addEventListener("input", () => {
    _mainPromptEl.value = _inpPromptEl.value;
  });
  _mainPromptEl.addEventListener("input", () => {
    if (document.activeElement !== _inpPromptEl) {
      _inpPromptEl.value = _mainPromptEl.value;
    }
  });
  // Initialise from main prompt
  _inpPromptEl.value = _mainPromptEl.value;
}


// ════════════════════════════════════════════════════════════
// NOTE: GPU/VRAM limit slider removed for MVP simplicity.
// The sidecar manages VRAM internally. No user-facing control needed.
// ════════════════════════════════════════════════════════════

// Initialise — GPU slider removed for MVP, no init needed here

// Start the sidecar stderr listener (prevents pipe deadlock + shows errors)
setupStderrListener();

// Wire up the copy log button
// ════════════════════════════════════════════════════════════
// RIGHT PANEL RESIZE (drag handle)
// ════════════════════════════════════════════════════════════
(function setupPanelResize() {
  const panel = document.getElementById('right-panel');
  const handle = document.getElementById('right-panel-resize');
  if (!panel || !handle) return;

  let startX, startWidth;
  let isResizing = false;

  function onMouseDown(e) {
    e.preventDefault();
    isResizing = true;
    startX = e.clientX;
    startWidth = panel.getBoundingClientRect().width;
    handle.classList.add('active');
    document.addEventListener('mousemove', onMouseMove);
    document.addEventListener('mouseup', onMouseUp);
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
  }

  function onMouseMove(e) {
    if (!isResizing) return;
    const delta = startX - e.clientX; // moving left = wider panel
    const newWidth = Math.max(180, Math.min(600, startWidth + delta));
    panel.style.width = newWidth + 'px';
  }

  function onMouseUp() {
    isResizing = false;
    handle.classList.remove('active');
    document.removeEventListener('mousemove', onMouseMove);
    document.removeEventListener('mouseup', onMouseUp);
    document.body.style.cursor = '';
    document.body.style.userSelect = '';
  }

  handle.addEventListener('mousedown', onMouseDown);
})();

document.addEventListener("DOMContentLoaded", () => {
  const copyBtn = document.getElementById("btn-copy-log");
  if (copyBtn) copyBtn.addEventListener("click", copyLogToClipboard);
});
if (document.readyState !== "loading") {
  const copyBtn = document.getElementById("btn-copy-log");
  if (copyBtn) copyBtn.addEventListener("click", copyLogToClipboard);
}

// ════════════════════════════════════════════════════════════
// DROPDOWN MENU SYSTEM
// ════════════════════════════════════════════════════════════

const MENU_ITEMS = {
  file: [
    { icon: ICONS.newFile, i18n: 'menu.file.new_project', shortcut: 'Ctrl+N', action: () => { if (confirm(t('confirm.new_project'))) { CANVAS_W = 64; CANVAS_H = 64; initProject(64, 64); render(); renderLayerList(); renderTimeline(); zoomFit(); } } },
    { icon: ICONS.openFile, i18n: 'menu.file.open_project', shortcut: 'Ctrl+Shift+O', action: () => document.getElementById('btn-open-project').click() },
    { icon: ICONS.saveFile, i18n: 'menu.file.save_project', shortcut: 'Ctrl+S', action: () => document.getElementById('btn-save-project').click() },
    { sep: true },
    { icon: ICONS.import, i18n: 'menu.file.import_image', shortcut: 'Ctrl+O', action: () => document.getElementById('btn-import').click() },
    { icon: ICONS.import, i18n: 'menu.file.import_sequence', shortcut: '', action: () => openImportSequenceDialog() },
    { sep: true },
    { icon: ICONS.png, i18n: 'menu.file.export_png', shortcut: 'Ctrl+E', action: () => document.getElementById('btn-export').click() },
    { icon: ICONS.spritesheet, i18n: 'menu.file.export_spritesheet', shortcut: '', action: () => document.getElementById('btn-export-sheet').click() },
    { icon: ICONS.gif, i18n: 'menu.file.export_gif', shortcut: '', action: () => document.getElementById('btn-export-gif').click() },
    { sep: true },
    { icon: ICONS.settings, i18n: 'menu.file.preferences', shortcut: '', action: () => document.getElementById('btn-preferences').click() },
  ],
  edit: [
    { icon: ICONS.undo, i18n: 'menu.edit.undo', shortcut: 'Ctrl+Z', action: undo },
    { icon: ICONS.redo, i18n: 'menu.edit.redo', shortcut: 'Ctrl+Y', action: redo },
    { sep: true },
    { icon: ICONS.selectAll, i18n: 'menu.edit.select_all', shortcut: 'Ctrl+A', action: selectAll },
    { icon: ICONS.close, i18n: 'menu.edit.deselect', shortcut: 'Ctrl+D', action: clearSelection },
    { sep: true },
    { icon: ICONS.clear, i18n: 'menu.edit.clear_layer', shortcut: '', action: () => clearCanvas() },
  ],
  view: [
    { icon: ICONS.zoomIn, i18n: 'menu.view.zoom_in', shortcut: '+', action: () => setZoom(PIXEL_SIZE + 1) },
    { icon: ICONS.zoomOut, i18n: 'menu.view.zoom_out', shortcut: '-', action: () => setZoom(PIXEL_SIZE - 1) },
    { icon: ICONS.zoomFit, i18n: 'menu.view.zoom_fit', shortcut: '', action: zoomFit },
    { sep: true },
    { icon: ICONS.grid, i18n: 'menu.view.toggle_grid', shortcut: '#', action: () => document.getElementById('btn-grid').click() },
    { icon: ICONS.onionSkin, i18n: 'menu.view.toggle_onion', shortcut: '', action: () => document.getElementById('btn-onion').click() },
    { sep: true },
    {
      type: 'radiogroup',
      labelKey: 'menu.view.language',
      options: [
        { key: 'menu.view.language.en', isActive: () => getLang() === 'en', onSelect: () => setLang('en') },
        { key: 'menu.view.language.fr', isActive: () => getLang() === 'fr', onSelect: () => setLang('fr') },
        { key: 'menu.view.language.es', isActive: () => getLang() === 'es', onSelect: () => setLang('es') },
      ],
    },
  ],
  image: [
    { icon: ICONS.resize, i18n: 'menu.image.resize_canvas', shortcut: 'N', action: () => document.getElementById('btn-resize').click() },
    { sep: true },
    { icon: ICONS.flipH, i18n: 'menu.image.flip_h', shortcut: '', action: dockFlipH },
    { icon: ICONS.flipV, i18n: 'menu.image.flip_v', shortcut: '', action: dockFlipV },
    { icon: ICONS.rotate, i18n: 'menu.image.rotate_cw', shortcut: '', action: dockRotate },
    { icon: ICONS.shift, i18n: 'menu.image.shift_canvas', shortcut: '', action: dockShift },
    { sep: true },
    { icon: ICONS.colorReplace, i18n: 'menu.image.color_replace', shortcut: '', action: dockColorReplace },
    { icon: ICONS.outline, i18n: 'menu.image.add_outline', shortcut: '', action: dockOutline },
    { icon: ICONS.dither, i18n: 'menu.image.dithering', shortcut: '', action: dockDither },
    { icon: ICONS.symmetry, i18n: 'menu.image.symmetry', shortcut: 'X', action: dockSymmetry },
  ],
  layer: [
    { icon: ICONS.addLayer, i18n: 'menu.layer.add', shortcut: '', action: () => addLayer() },
    { icon: ICONS.duplicate, i18n: 'menu.layer.duplicate', shortcut: '', action: () => duplicateLayer() },
    { icon: ICONS.deleteFrame, i18n: 'menu.layer.delete', shortcut: '', action: () => deleteLayer() },
    { sep: true },
    { icon: ICONS.layerUp, i18n: 'menu.layer.move_up', shortcut: ']', action: () => { project.activeLayer = Math.min(project.layers.length - 1, project.activeLayer + 1); renderLayerList(); updateStatusBar(); } },
    { icon: ICONS.layerDown, i18n: 'menu.layer.move_down', shortcut: '[', action: () => { project.activeLayer = Math.max(0, project.activeLayer - 1); renderLayerList(); updateStatusBar(); } },
    { icon: ICONS.mergeDown, i18n: 'menu.layer.merge_down', shortcut: '', action: () => document.getElementById('btn-layer-merge').click() },
  ],
  anim: [
    { icon: ICONS.addFrame, i18n: 'menu.anim.add_frame', shortcut: '', action: () => document.getElementById('btn-frame-add').click() },
    { icon: ICONS.duplicateFrame, i18n: 'menu.anim.duplicate_frame', shortcut: '', action: () => document.getElementById('btn-frame-dup').click() },
    { icon: ICONS.deleteFrame, i18n: 'menu.anim.delete_frame', shortcut: '', action: () => document.getElementById('btn-frame-del').click() },
    { sep: true },
    { icon: ICONS.play, i18n: 'menu.anim.play_pause', shortcut: 'Space', action: togglePlay },
    { icon: ICONS.tag, i18n: 'menu.anim.add_tag', shortcut: '', action: () => document.getElementById('btn-tag-add').click() },
  ],
  ai: [
    { icon: ICONS.sparkles, i18n: 'menu.ai.generate', shortcut: '', action: () => {
      // The AI panel is replaced by the chat-first "Créer" tab.
      const creerTab = document.querySelector('.panel-tab[data-tab="creer"]');
      if (creerTab) { creerTab.click(); return; }
      const aiTab = document.querySelector('.panel-tab[data-tab="ai"]');
      if (aiTab && !aiTab.classList.contains('active')) aiTab.click();
      const tool = getActiveTool();
      const btnId = tool === 'character' ? 'btn-generate-character'
                  : tool === 'scene'     ? 'btn-generate-scene'
                  : tool === 'tile'      ? 'btn-generate-tile'
                  : 'btn-generate';
      const btn = document.getElementById(btnId) || document.getElementById('btn-generate');
      if (btn) btn.click();
    } },
    { icon: ICONS.wandAI, i18n: 'menu.ai.inpaint_area', shortcut: '', action: () => {
      // Switch to AI tab → inpaint subtab → click inpaint
      switchAISubtab('inpaint');
      const aiTab = document.querySelector('.panel-tab[data-tab="ai"]');
      if (aiTab && !aiTab.classList.contains('active')) aiTab.click();
      document.getElementById('btn-inpaint-go')?.click();
    } },
    { sep: true },
    { icon: ICONS.removeBg, i18n: 'menu.ai.remove_bg', shortcut: '', action: () => document.getElementById('btn-remove-bg').click() },
    { icon: ICONS.upscale, i18n: 'menu.ai.upscale', shortcut: '', action: () => document.getElementById('btn-upscale').click() },
    { sep: true },
    { icon: ICONS.package, i18n: 'menu.ai.model_manager', shortcut: '', legacy: true, action: () => document.getElementById('btn-model-manager').click() },
  ],
  help: [
    { icon: ICONS.keyboard, i18n: 'menu.help.shortcuts', shortcut: '?', action: showShortcuts },
    { icon: ICONS.help, i18n: 'menu.help.about', shortcut: '', action: () => alert(t('alert.about')) },
  ],
};

let activeMenu = null;

function openMenu(menuKey, btnEl) {
  closeMenu();
  const items = MENU_ITEMS[menuKey];
  if (!items) return;

  const dropdown = document.getElementById('menu-dropdown');
  const rect = btnEl.getBoundingClientRect();

  // One entry per clickable row, in the order they are rendered.
  const clickables = [];
  let html = '';
  for (const item of items.filter((i) => !i.legacy || legacyToolsOn())) {
    if (item.sep) {
      html += '<div class="dd-separator"></div>';
      continue;
    }
    if (item.type === 'radiogroup') {
      html += `<div class="dd-group"><div class="dd-group-title">${t(item.labelKey)}</div>`;
      for (const opt of item.options) {
        const checked = opt.isActive();
        html += `<div class="dd-item dd-radio" data-i18n-key="${opt.key}"><span class="dd-label">${checked ? '✓ ' : '&nbsp;&nbsp;'}${t(opt.key)}</span></div>`;
        clickables.push(opt.onSelect);
      }
      html += '</div>';
      continue;
    }
    const sc = item.shortcut ? `<span class="dd-shortcut">${item.shortcut}</span>` : '';
    const label = item.i18n ? t(item.i18n) : (item.label || '');
    html += `<div class="dd-item" data-i18n-key="${item.i18n || ''}"><span class="dd-label">${item.icon || ''}${label}</span>${sc}</div>`;
    clickables.push(item.action);
  }
  dropdown.innerHTML = html;
  dropdown.style.display = 'block';
  dropdown.style.left = rect.left + 'px';
  dropdown.style.top = (rect.bottom + 2) + 'px';

  // Wire up actions
  dropdown.querySelectorAll('.dd-item').forEach((el, i) => {
    el.addEventListener('click', () => {
      const action = clickables[i];
      if (action) action();
      closeMenu();
    });
  });

  btnEl.classList.add('open');
  activeMenu = menuKey;
}

function closeMenu() {
  const dropdown = document.getElementById('menu-dropdown');
  dropdown.style.display = 'none';
  document.querySelectorAll('.menu-item').forEach(m => m.classList.remove('open'));
  activeMenu = null;
}

// Wire up menu items
document.querySelectorAll('.menu-item').forEach(item => {
  item.addEventListener('click', (e) => {
    e.stopPropagation();
    const menuKey = item.dataset.menu;
    if (activeMenu === menuKey) {
      closeMenu();
    } else {
      openMenu(menuKey, item);
    }
  });
  item.addEventListener('mouseenter', () => {
    if (activeMenu && activeMenu !== item.dataset.menu) {
      openMenu(item.dataset.menu, item);
    }
  });
});

// Close menu when clicking outside
document.addEventListener('click', (e) => {
  if (!e.target.closest('.menu-item') && !e.target.closest('.menu-dropdown')) {
    closeMenu();
  }
  if (!e.target.closest('#btn-dock-more') && !e.target.closest('.dock-dropdown')) {
    closeDockMore();
  }
});

// ════════════════════════════════════════════════════════════
// DOCK OVERFLOW MENU ("..." button on the tool dock)
// ════════════════════════════════════════════════════════════

const DOCK_OVERFLOW_ITEMS = [
  { icon: ICONS.flipH,     i18n: 'menu.image.flip_h',       shortcut: "",  action: dockFlipH },
  { icon: ICONS.flipV,     i18n: 'menu.image.flip_v',       shortcut: "",  action: dockFlipV },
  { icon: ICONS.rotate,    i18n: 'menu.image.rotate_cw',    shortcut: "",  action: dockRotate },
  { icon: ICONS.shift,     i18n: 'menu.image.shift_canvas', shortcut: "",  action: dockShift },
  { sep: true },
  { icon: ICONS.colorReplace, i18n: 'menu.image.color_replace', shortcut: "", action: dockColorReplace },
  { icon: ICONS.outline,     i18n: 'menu.image.add_outline',    shortcut: "", action: dockOutline },
  { icon: ICONS.dither,      i18n: 'menu.image.dithering',      shortcut: "", action: dockDither },
  { icon: ICONS.clear,       i18n: 'menu.edit.clear_layer',     shortcut: "", action: dockClearCanvas },
  { sep: true },
  { icon: ICONS.symmetry,    i18n: 'menu.image.symmetry',       shortcut: "X", action: dockSymmetry },
];

let dockDropdownOpen = false;

function openDockMore() {
  const dropdown = document.getElementById("dock-dropdown");
  const btn = document.getElementById("btn-dock-more");
  if (!dropdown || !btn) return;

  // Toggle if already open
  if (dockDropdownOpen) {
    closeDockMore();
    return;
  }
  closeMenu(); // close any other open menu

  let html = "";
  for (const item of DOCK_OVERFLOW_ITEMS) {
    if (item.sep) {
      html += '<div class="dd-separator"></div>';
    } else {
      const sc = item.shortcut ? `<span class="dd-shortcut">${item.shortcut}</span>` : "";
      const label = item.i18n ? t(item.i18n) : (item.label || "");
      html += `<div class="dd-item" data-i18n-key="${item.i18n || ''}"><span class="dd-label">${item.icon}${label}</span>${sc}</div>`;
    }
  }
  dropdown.innerHTML = html;

  // Position: just to the right of the dock, aligned to the button
  const rect = btn.getBoundingClientRect();
  dropdown.style.display = "block";
  dropdown.style.left = (rect.right + 4) + "px";
  dropdown.style.top = (rect.top - 4) + "px";

  // Wire up clicks
  dropdown.querySelectorAll(".dd-item").forEach((el, i) => {
    // Index needs to account for separators. Find by index in the visible list.
    const visibleItems = DOCK_OVERFLOW_ITEMS.filter(it => !it.sep);
    const realItem = visibleItems[i];
    el.addEventListener("click", () => {
      if (realItem && realItem.action) realItem.action();
      closeDockMore();
    });
  });

  btn.classList.add("open");
  dockDropdownOpen = true;
}

function closeDockMore() {
  const dropdown = document.getElementById("dock-dropdown");
  if (dropdown) dropdown.style.display = "none";
  const btn = document.getElementById("btn-dock-more");
  if (btn) btn.classList.remove("open");
  dockDropdownOpen = false;
}

// Wire up the "..." button
document.getElementById("btn-dock-more")?.addEventListener("click", (e) => {
  e.stopPropagation();
  openDockMore();
});

// ════════════════════════════════════════════════════════════
// KEYBOARD SHORTCUTS OVERLAY
// ════════════════════════════════════════════════════════════

const SHORTCUTS = {
  'shortcuts.tools': [
    ['tool.pencil', 'B'], ['tool.eraser', 'E'], ['tool.fill', 'G'], ['tool.eyedropper', 'I'],
    ['tool.line', 'L'], ['tool.rect', 'R'], ['tool.ellipse', 'O'], ['tool.inpaint', 'M'],
  ],
  'shortcuts.selection': [
    ['tool.rect-select', 'S'], ['tool.lasso', 'J'], ['tool.magic-wand', 'W'],
    ['menu.edit.select_all', 'Ctrl+A'], ['menu.edit.deselect', 'Ctrl+D / Esc'],
  ],
  'shortcuts.edit': [
    ['menu.edit.undo', 'Ctrl+Z'], ['menu.edit.redo', 'Ctrl+Y'],
    ['menu.file.save_project', 'Ctrl+S'], ['menu.file.export_png', 'Ctrl+E'],
    ['menu.file.import_image', 'Ctrl+O'], ['menu.file.open_project', 'Ctrl+Shift+O'],
  ],
  'shortcuts.view': [
    ['menu.view.toggle_grid', '#'], ['menu.image.symmetry', 'X'],
    ['menu.view.zoom_in', '+'], ['menu.view.zoom_out', '-'],
  ],
  'shortcuts.animation': [
    ['menu.anim.play_pause', 'Space'], ['shortcuts.prev_frame', '← / ,'], ['shortcuts.next_frame', '→ / .'],
    ['menu.layer.move_up', ']'], ['menu.layer.move_down', '['],
  ],
  'shortcuts.help': [
    ['shortcuts.show_dialog', '?'],
  ],
};

function showShortcuts() {
  const grid = document.getElementById('shortcuts-grid');
  let html = '';
  for (const [category, items] of Object.entries(SHORTCUTS)) {
    html += '<div class="shortcuts-category"><h4>' + t(category) + '</h4>';
    for (const [labelKey, key] of items) {
      html += `<div class="sc-row"><span>${t(labelKey)}</span><span class="sc-key">${key}</span></div>`;
    }
    html += '</div>';
  }
  grid.innerHTML = html;
  document.getElementById('shortcuts-overlay').style.display = 'flex';
}

document.getElementById('shortcuts-overlay').addEventListener('click', () => {
  document.getElementById('shortcuts-overlay').style.display = 'none';
});
document.getElementById('shortcuts-close').addEventListener('click', () => {
  document.getElementById('shortcuts-overlay').style.display = 'none';
});

// ════════════════════════════════════════════════════════════
// SETUP WIZARD (first-run experience)
// ════════════════════════════════════════════════════════════

let wizardChoice = "cpu";

function setupWizardListeners() {
  document.getElementById("choice-gpu").addEventListener("click", () => {
    wizardChoice = "gpu";
    document.querySelectorAll(".wizard-choice").forEach((c) => c.classList.remove("selected"));
    document.getElementById("choice-gpu").classList.add("selected");
  });
  document.getElementById("choice-cpu").addEventListener("click", () => {
    wizardChoice = "cpu";
    document.querySelectorAll(".wizard-choice").forEach((c) => c.classList.remove("selected"));
    document.getElementById("choice-cpu").classList.add("selected");
  });
  document.getElementById("wizard-install").addEventListener("click", async () => {
    await runWizardInstall(wizardChoice === "gpu" ? "cuda" : "cpu");
  });
  document.getElementById("wizard-skip").addEventListener("click", async () => {
    await runWizardInstall("cpu");
  });
  document.getElementById("wizard-launch").addEventListener("click", () => {
    document.getElementById("setup-wizard").style.display = "none";
    log(t('log.setup_complete_log'), "success");
  });
  document.getElementById("wizard-download-models")?.addEventListener("click", async () => {
    await downloadDefaultModels();
  });
  document.getElementById("wizard-skip-models")?.addEventListener("click", () => {
    document.getElementById("wizard-models-download").style.display = "none";
    document.getElementById("wizard-launch").style.display = "inline-block";
  });
  checkSetupNeeded();
}

async function downloadDefaultModels() {
  const { invoke } = await import("@tauri-apps/api/core");
  const { listen } = await import("@tauri-apps/api/event");

  document.getElementById("wizard-models-download").style.display = "none";
  document.getElementById("wizard-model-progress").style.display = "block";
  const msgEl = document.getElementById("wizard-model-msg");
  const fillEl = document.getElementById("wizard-model-fill");
  const detailEl = document.getElementById("wizard-model-detail");

  const downloads = [
    { repo_id: "PublicPrompts/All-In-One-Pixel-Model", name: "All-In-One Pixel Model", lora: false },
    { repo_id: "runwayml/stable-diffusion-inpainting", name: "SD 1.5 Inpainting", lora: false },
    { repo_id: "artificialguybr/pixelartredmond-1-5v-pixel-art-loras-for-sd-1-5", name: "PixelArtRedmond LoRA", lora: true },
    // V8 sprite pipeline deps: BiRefNet ONNX (~1GB, cached in ~/.u2net)
    { spriteDeps: true, name: "Sprite pipeline deps + BiRefNet" },
  ];

  let unlisten;
  try {
    unlisten = await listen("download_progress", (event) => {
      const payload = event.payload;
      if (payload.message) detailEl.textContent = payload.message;
      if (payload.percent !== undefined) {
        fillEl.style.width = Math.round(payload.percent) + "%";
      }
    });
  } catch (e) {
    console.error("Progress listener failed:", e);
  }

  for (let i = 0; i < downloads.length; i++) {
    const dl = downloads[i];
    msgEl.textContent = t('mm.installing_model', { name: dl.name, index: i + 1, total: downloads.length });
    fillEl.style.width = "0%";
    try {
      if (dl.spriteDeps) {
        // V8 pipeline: pip deps (rembg/onnxruntime/cv2/sklearn) + BiRefNet ONNX prefetch
        await invoke("install_sprite_deps");
      } else if (dl.lora) {
        // Download LoRA file directly
        const url = `https://huggingface.co/${dl.repo_id}/resolve/main/PixelArtRedmond15V-PixelArt-PIXARFK.safetensors`;
        await invoke("download_lora", { url, filename: "PixelArtRedmond15V-PixelArt-PIXARFK.safetensors" });
      } else {
        await invoke("download_model", { repoId: dl.repo_id });
      }
      detailEl.textContent = '✅ ' + t('mm.downloaded_item', { name: dl.name });
    } catch (e) {
      console.error(`Download failed for ${dl.name}:`, e);
      detailEl.textContent = '⚠️ ' + t('mm.download_failed_item', { name: dl.name, error: e });
    }
  }

  if (unlisten) unlisten();
  msgEl.textContent = '✅ ' + t('mm.all_downloaded');
  fillEl.style.width = "100%";
  document.getElementById("wizard-launch").style.display = "inline-block";
}

// ── Outils IA hérités (torch), Préférences › Général (2026-11-30) ─────────
// Off by default: the old AI panel (generate_pixel_art, generate_animation), the first-run torch install, the
// model downloads and the model manager are hidden, and nothing calls install_torch / install_sprite_deps /
// load_model / download_model at startup. On: they come back. The editor's retouch tools never need them.
const LEGACY_TOOLS_KEY = "pixeliate.legacyTools";

function legacyToolsOn() {
  try {
    return localStorage.getItem(LEGACY_TOOLS_KEY) === "1";
  } catch (e) {
    return false;                                   // private mode: off
  }
}

function setLegacyTools(on) {
  try {
    localStorage.setItem(LEGACY_TOOLS_KEY, on ? "1" : "0");
  } catch (e) { /* private mode: the choice lasts this session only */ }
  applyLegacyTools();
}

function applyLegacyTools() {
  const on = legacyToolsOn();
  document.body.classList.toggle("legacy-tools-on", on);
  const model = document.getElementById("btn-model-manager");
  if (model) model.style.display = on ? "" : "none";
  const tabBtn = document.getElementById("tab-ai-btn");
  if (tabBtn) tabBtn.style.display = on ? "" : "none";
  const aiPanel = document.getElementById("tab-ai");
  if (aiPanel && !on) aiPanel.style.display = "none";
  if (aiPanel && on && aiPanel.classList.contains("active")) aiPanel.style.display = "flex";
}

async function checkSetupNeeded() {
  if (!legacyToolsOn()) return;                     // the first-run torch setup is a legacy step
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const needsSetup = await invoke("check_setup");
    if (needsSetup === true) {
      document.getElementById("setup-wizard").style.display = "flex";
      log(t('log.setup_detected'));
      await populateWizardPaths();
      await detectGpuForWizard();
    } else {
      log(t('log.setup_complete'), "success");
    }
  } catch (e) {
    console.error("Setup check failed:", e);
    log(t('log.setup_check_failed'), "error");
  }
}

async function populateWizardPaths() {
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const config = await invoke("get_config");
    if (config.models_dir) document.getElementById("wizard-models-path").value = config.models_dir;
    if (config.loras_dir) document.getElementById("wizard-loras-path").value = config.loras_dir;
    document.getElementById("wizard-storage").style.display = "block";
  } catch (e) {
    console.error("Failed to get config for paths:", e);
  }
}

async function detectGpuForWizard() {
  const gpuInfoDiv = document.getElementById("wizard-gpu-info");
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const result = await invoke("detect_gpu");
    if (result && result.vendor) {
      let html = "";
      html += `<div class="gpu-row"><span>${t('wizard.gpu_vendor')}</span><span>${result.vendor}</span></div>`;
      if (result.name) html += `<div class="gpu-row"><span>${t('wizard.gpu_name')}</span><span>${result.name}</span></div>`;
      if (result.vram_gb) html += `<div class="gpu-row"><span>${t('wizard.vram')}</span><span>${result.vram_gb} GB</span></div>`;
      html += `<div class="gpu-row"><span>${t('wizard.recommended')}</span><span style="color: #00b4ff; font-weight: bold;">${result.recommended_variant?.toUpperCase()}</span></div>`;
      html += `<div class="gpu-row"><span>${t('wizard.current')}</span><span>${result.current_variant?.toUpperCase()}</span></div>`;
      gpuInfoDiv.innerHTML = html;
      const hasGpu = result.recommended_variant && result.recommended_variant !== "cpu";
      if (hasGpu) {
        document.getElementById("choice-gpu").style.display = "block";
        document.getElementById("wizard-install").style.display = "inline-block";
        document.getElementById("choice-gpu-desc").textContent = t('wizard.fast_generation', { gpu: result.name || "your GPU" });
      }
    } else {
      gpuInfoDiv.innerHTML = `<p>${t('wizard.no_gpu')}</p>`;
    }
    document.getElementById("wizard-options").style.display = "block";
    document.getElementById("wizard-buttons").style.display = "flex";
    if (result.recommended_variant && result.recommended_variant !== "cpu") {
      wizardChoice = "gpu";
      document.getElementById("choice-gpu").classList.add("selected");
    } else {
      wizardChoice = "cpu";
      document.getElementById("choice-cpu").classList.add("selected");
    }
  } catch (e) {
    console.error("GPU detect failed:", e);
    gpuInfoDiv.innerHTML = `<p>${t('wizard.gpu_detect_failed')}</p>`;
    document.getElementById("wizard-options").style.display = "block";
    document.getElementById("wizard-buttons").style.display = "flex";
    document.getElementById("choice-cpu").classList.add("selected");
  }
}

async function runWizardInstall(variant) {
  document.getElementById("wizard-options").style.display = "none";
  document.getElementById("wizard-buttons").style.display = "none";
  document.getElementById("wizard-progress").style.display = "block";
  const msgEl = document.getElementById("wizard-progress-msg");
  const fillEl = document.getElementById("wizard-progress-fill");
  const detailEl = document.getElementById("wizard-progress-detail");

  if (variant === "cpu") {
    msgEl.textContent = t('wizard.cpu_ready');
    fillEl.style.width = "100%";
    detailEl.textContent = "";
    try {
      const { invoke } = await import("@tauri-apps/api/core");
      const modelsDir = document.getElementById("wizard-models-path")?.value || null;
      const lorasDir = document.getElementById("wizard-loras-path")?.value || null;
      await invoke("complete_setup", { torchVariant: variant, modelsDir, lorasDir });
    } catch (e) { console.error("Failed to save config:", e); }
    setTimeout(() => {
      document.getElementById("wizard-progress").style.display = "none";
      document.getElementById("wizard-done").style.display = "block";
    }, 800);
    return;
  }

  msgEl.textContent = t('wizard.downloading_libraries', { variant: variant.toUpperCase() });
  fillEl.style.width = "0%";
  detailEl.textContent = t('wizard.one_time_download');

  try {
    const { listen } = await import("@tauri-apps/api/event");
    const unlisten = await listen("install_progress", (event) => {
      const payload = event.payload;
      if (payload.message) detailEl.textContent = payload.message;
      if (payload.step !== undefined && payload.total) {
        const pct = Math.round((payload.step / payload.total) * 100);
        fillEl.style.width = pct + "%";
        detailEl.textContent = t('wizard.packages', { step: payload.step, total: payload.total });
      }
    });
    const { invoke } = await import("@tauri-apps/api/core");
    const result = await invoke("install_torch", { variant });
    unlisten();

    if (result && result.status === "ok") {
      msgEl.textContent = '✅ ' + t('wizard.install_complete');
      fillEl.style.width = "100%";
      detailEl.textContent = t('wizard.torch_installed', { version: result.torch_version || "" });
      const modelsDir = document.getElementById("wizard-models-path")?.value || null;
      const lorasDir = document.getElementById("wizard-loras-path")?.value || null;
      await invoke("complete_setup", { torchVariant: variant, modelsDir, lorasDir });
      setTimeout(() => {
        document.getElementById("wizard-progress").style.display = "none";
        document.getElementById("wizard-done").style.display = "block";
      }, 1000);
    } else {
      throw new Error(result?.message || "Install failed");
    }
  } catch (err) {
    msgEl.innerHTML = `❌ ${t('wizard.install_failed', { error: err })}`;
    msgEl.style.color = "#ff5555";
    detailEl.textContent = t('wizard.cpu_still');
    setTimeout(() => {
      const done = document.getElementById("wizard-done");
      done.style.display = "block";
      done.querySelector(".wizard-success").textContent = '⚠️ ' + t('wizard.using_cpu');
    }, 2000);
    try {
      const { invoke } = await import("@tauri-apps/api/core");
      const modelsDir = document.getElementById("wizard-models-path")?.value || null;
      const lorasDir = document.getElementById("wizard-loras-path")?.value || null;
      await invoke("complete_setup", { torchVariant: "cpu", modelsDir, lorasDir });
    } catch (e) { console.error("Failed to save fallback config:", e); }
  }
}

// ════════════════════════════════════════════════════════════
// MODEL MANAGER
// ════════════════════════════════════════════════════════════

function setupModelManagerListeners() {
  document.getElementById("btn-model-manager").addEventListener("click", openModelManager);
  document.getElementById("modal-close").addEventListener("click", closeModelManager);
  document.getElementById("model-manager").addEventListener("click", (e) => {
    if (e.target.id === "model-manager") closeModelManager();
  });
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      switchTab(btn.dataset.tab);
      if (btn.dataset.tab === "discover") searchDiscover();
      if (btn.dataset.tab === "models") loadModelsList();
      if (btn.dataset.tab === "loras") loadLorasList();
    });
  });
  document.getElementById("btn-discover-search").addEventListener("click", searchDiscover);
  document.getElementById("discover-search").addEventListener("keypress", (e) => {
    if (e.key === "Enter") searchDiscover();
  });
  document.getElementById("btn-refresh-models").addEventListener("click", loadModelsList);
  document.getElementById("btn-refresh-loras").addEventListener("click", loadLorasList);
  document.getElementById("btn-download-model").addEventListener("click", () => {
    const repoId = document.getElementById("model-repo-input").value.trim();
    if (repoId) downloadModel(repoId);
  });
  document.getElementById("btn-download-lora").addEventListener("click", () => {
    const url = document.getElementById("lora-url-input").value.trim();
    const name = document.getElementById("lora-name-input").value.trim();
    if (url) downloadLora(url, name);
  });
  setupDownloadProgressListener();
  document.getElementById("btn-save-paths").addEventListener("click", saveStoragePaths);
}

async function saveStoragePaths() {
  const modelsDir = document.getElementById("mm-models-path").value.trim();
  const lorasDir = document.getElementById("mm-loras-path").value.trim();
  const hintEl = document.getElementById("path-save-hint");
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const config = await invoke("set_paths", { modelsDir: modelsDir || null, lorasDir: lorasDir || null });
    hintEl.textContent = '✅ ' + t('wizard.paths_saved');
    hintEl.style.color = "#50fa7b";
    log(t('log.paths_updated', { models: config.models_dir, loras: config.loras_dir }), "success");
  } catch (e) {
    hintEl.textContent = `❌ ${t('wizard.path_error', { error: e })}`;
    hintEl.style.color = "#ff5555";
    log(t('log.paths_failed', { error: e }), "error");
  }
}

async function loadStoragePathsIntoManager() {
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const config = await invoke("get_config");
    document.getElementById("mm-models-path").value = config.models_dir || "";
    document.getElementById("mm-loras-path").value = config.loras_dir || "";
  } catch (e) { console.error("Failed to load paths:", e); }
}

// ── Discover ──

/// Built-in curated catalog — works without the Python sidecar.
const CURATED_CATALOG = [
  { id: "All-In-One-Pixel-Model", name: "All-In-One Pixel Model", type: "model", source: "local",
    description: "SD 1.5 fine-tuned for pixel art game sprites. Great all-rounder.", base_model: "SD 1.5",
    tags: ["pixel-art", "game-sprite", "retro", "8bit"], recommended: true },
  { id: "kohbanye/pixel-art-style", name: "Pixel Art Style", type: "model", source: "huggingface", repo_id: "kohbanye/pixel-art-style",
    description: "Stable Diffusion model fine-tuned for pixel art aesthetics.", base_model: "SD 1.5",
    tags: ["pixel-art", "style", "retro"] },
  { id: "nerijs/pixel-art-xl", name: "Pixel Art XL", type: "lora", source: "huggingface", repo_id: "nerijs/pixel-art-xl",
    description: "Most popular pixel art LoRA on HuggingFace. 625 likes, 9K+ downloads.", base_model: "SDXL",
    tags: ["pixel-art", "popular", "high-quality", "8bit"], recommended: true },
  { id: "artificialguybr/PixelArtRedmond", name: "PixelArt Redmond", type: "lora", source: "huggingface", repo_id: "artificialguybr/PixelArtRedmond",
    description: "Clean pixel art style LoRA. Good for game assets.", base_model: "SDXL",
    tags: ["pixel-art", "game-assets", "clean"] },
  { id: "artificialguybr/pixelartredmond-1-5v-pixel-art-loras-for-sd-1-5", name: "PixelArt Redmond v1.5 (SD 1.5)", type: "lora", source: "huggingface", repo_id: "artificialguybr/pixelartredmond-1-5v-pixel-art-loras-for-sd-1-5",
    description: "SD 1.5 compatible pixel art LoRA. Works with your existing model.", base_model: "SD 1.5",
    tags: ["pixel-art", "sd15", "compatible"], recommended: true },
  { id: "Limbicnation/pixel-art-lora", name: "Pixel Art LoRA", type: "lora", source: "huggingface", repo_id: "Limbicnation/pixel-art-lora",
    description: "General pixel art style. 1500+ downloads.", base_model: "SD 1.5",
    tags: ["pixel-art", "general", "style"] },
  { id: "tarn59/pixel_art_style_lora_z_image_turbo", name: "Pixel Art Style Turbo", type: "lora", source: "huggingface", repo_id: "tarn59/pixel_art_style_lora_z_image_turbo",
    description: "Fast pixel art generation. 19K+ downloads, most popular.", base_model: "SD 1.5",
    tags: ["pixel-art", "turbo", "fast", "popular"], recommended: true },
];

/// Check if a catalog item is installed locally.
async function _checkInstalled(item) {
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const type = item.type;
    const list = type === "model"
      ? await invoke("native_list_models")
      : await invoke("native_list_loras");
    if (list.status !== "ok") return false;
    const norm = (s) => s.toLowerCase().replace(/[^a-z0-9]/g, "");
    const checkNames = new Set();
    if (item.repo_id) {
      checkNames.add(norm(item.repo_id));
      checkNames.add(norm(item.repo_id.split("/").pop()));
    }
    if (item.id) checkNames.add(norm(item.id));
    const items = type === "model" ? list.models : list.loras;
    return items.some(i => checkNames.has(norm(i.name)));
  } catch { return false; }
}

async function searchDiscover() {
  const query = document.getElementById("discover-search").value.trim();
  const type = document.getElementById("discover-type").value;
  const source = document.getElementById("discover-source").value;
  const grid = document.getElementById("discover-grid");
  const info = document.getElementById("discover-info");
  grid.innerHTML = `<div class="catalog-empty">${t('mm.searching')}</div>`;
  info.textContent = "";

  // Try the sidecar-based search first (includes HuggingFace live results)
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const result = await invoke("search_catalog", {
      query: query || null,
      itemType: type !== "all" ? type : null,
      source: source !== "all" ? source : null,
    });
    if (result.status === "ok" && result.items && result.items.length > 0) {
      info.textContent = query
        ? t('mm.results_filtered', { count: result.count, query })
        : t('mm.results_found', { count: result.count });
      grid.innerHTML = "";
      result.items.forEach((item) => grid.appendChild(createCatalogCard(item)));
      return;
    } else if (result.status === "ok") {
      grid.innerHTML = `<div class="catalog-empty">${t('mm.no_results')}</div>`;
      info.textContent = t('mm.no_results_found');
      return;
    }
  } catch (e) {
    console.log("Sidecar search unavailable, using built-in catalog:", e);
  }

  // Fallback: built-in curated catalog (no sidecar needed)
  const queryLower = query.toLowerCase();
  let items = CURATED_CATALOG.filter(item => {
    if (type !== "all" && item.type !== type) return false;
    if (source !== "all" && source !== "curated" && item.source !== source) return false;
    if (queryLower) {
      const searchable = (item.name + " " + item.description + " " + item.tags.join(" ")).toLowerCase();
      if (!searchable.includes(queryLower)) return false;
    }
    return true;
  });

  // Check installed status
  for (const item of items) {
    item.installed = await _checkInstalled(item);
  }

  // Sort: recommended first
  items.sort((a, b) => (b.recommended ? 1 : 0) - (a.recommended ? 1 : 0));

  if (items.length > 0) {
    info.textContent = query
      ? t('mm.results_filtered', { count: items.length, query })
      : t('mm.results_found', { count: items.length });
    grid.innerHTML = "";
    items.forEach((item) => grid.appendChild(createCatalogCard(item)));
  } else {
    grid.innerHTML = `<div class="catalog-empty">${t('mm.no_results')}</div>`;
    info.textContent = t('mm.no_results_found');
  }
}

function createCatalogCard(item) {
  const card = document.createElement("div");
  card.className = "catalog-card";
  if (item.recommended) card.classList.add("recommended");
  const typeClass = item.type === "model" ? "type-model" : "type-lora";
  const typeLabel = item.type === "model" ? t('mm.badge.model') : t('mm.badge.lora');
  const badges = [];
  badges.push(`<span class="catalog-badge ${typeClass}">${typeLabel}</span>`);
  if (item.recommended) badges.push(`<span class="catalog-badge recommended">⭐ ${t('mm.badge.top_pick')}</span>`);
  if (item.installed) badges.push(`<span class="catalog-badge installed">✅ ${t('mm.badge.installed')}</span>`);
  const metaParts = [];
  if (item.base_model) metaParts.push(`<span>🏗️ ${item.base_model}</span>`);
  if (item.downloads) metaParts.push(`<span>⬇️ ${formatNum(item.downloads)}</span>`);
  if (item.likes) metaParts.push(`<span>❤️ ${item.likes}</span>`);
  if (item.source) metaParts.push(`<span>📦 ${item.source}</span>`);
  const tagsHtml = item.tags && item.tags.length > 0
    ? `<div class="catalog-card-tags">${item.tags.slice(0, 5).map(t => `<span class="meta-tag">${t}</span>`).join("")}</div>`
    : "";
  const actionBtn = item.installed
    ? `<button class="catalog-card-btn installed-btn" disabled>✅ ${t('mm.badge.installed')}</button>`
    : `<button class="catalog-card-btn download" data-item-id="${item.id}">⬇ ${t('mm.download_btn')}</button>`;
  card.innerHTML = `
    <div class="catalog-card-header">
      <div class="catalog-card-title">${item.name}</div>
      <div class="catalog-card-badges">${badges.join("")}</div>
    </div>
    <div class="catalog-card-desc">${item.description || ""}</div>
    <div class="catalog-card-meta">${metaParts.join("")}</div>
    ${tagsHtml}
    <div class="catalog-card-action">${actionBtn}</div>
  `;
  const dlBtn = card.querySelector(".catalog-card-btn.download");
  if (dlBtn) dlBtn.addEventListener("click", () => downloadFromCatalog(item, dlBtn));
  return card;
}

function formatNum(n) {
  if (n >= 1000000) return (n / 1000000).toFixed(1) + "M";
  if (n >= 1000) return (n / 1000).toFixed(1) + "K";
  return String(n);
}

async function downloadFromCatalog(item, btn) {
  btn.disabled = true;
  btn.textContent = t('mm.downloading_item', { name: item.name });
  log(t('log.downloading_item', { type: item.type, name: item.name }));
  const area = document.getElementById("download-progress-area");
  const msg = document.getElementById("download-msg");
  const fill = document.getElementById("download-progress-fill");
  area.style.display = "block";
  msg.textContent = `Downloading ${item.name}...`;
  fill.style.width = "0%";
  _showGlobalDownloadBar(`Downloading ${item.name}...`);
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    if (item.type === "model") {
      const result = await invoke("download_model", { repoId: item.repo_id || item.id });
      if (result.status === "ok") {
        msg.textContent = '✅ ' + t('mm.model_downloaded');
        fill.style.width = "100%";
        btn.textContent = '✅ ' + t('mm.download_btn_installed');
        btn.classList.remove("download");
        btn.classList.add("installed-btn");
        log(t('log.model_downloaded_item', { name: item.name }), "success");
        loadModelsList();
      } else throw new Error(result.message || "Download failed");
    } else {
      let loraUrl = item.download_url;
      if (!loraUrl && item.repo_id) {
        // Try native resolve first (queries HuggingFace API in Rust, no sidecar needed)
        try {
          msg.textContent = t('mm.resolving_file', { name: item.name });
          const resolved = await invoke("native_resolve_hf_file", { repoId: item.repo_id });
          if (resolved.status === "ok" && resolved.download_url) {
            loraUrl = resolved.download_url;
          } else if (resolved.status === "error") {
            throw new Error(resolved.message);
          }
        } catch (e) {
          throw new Error(`Could not resolve LoRA file: ${e.message || e}`);
        }
        if (!loraUrl) throw new Error("Could not find weight file in repo");
      }
      if (!loraUrl) throw new Error("No download URL available for this LoRA");
      const repoPart = (item.repo_id || item.id || item.name).split('/').pop();
      const loraName = repoPart.replace(/[^a-zA-Z0-9-_]/g, "_") + ".safetensors";
      const result = await invoke("native_download_lora", { url: loraUrl, filename: loraName });
      if (result.status === "ok") {
        msg.textContent = '✅ ' + t('mm.lora_downloaded');
        fill.style.width = "100%";
        btn.textContent = '✅ ' + t('mm.download_btn_installed');
        btn.classList.remove("download");
        btn.classList.add("installed-btn");
        log(t('log.lora_downloaded_item', { name: item.name }), "success");
        loadLorasList();
        refreshLoraDropdown();
      } else throw new Error(result.message || "Download failed");
    }
    _hideGlobalDownloadBar();
  } catch (e) {
    btn.disabled = false;
    btn.textContent = "⬇ " + t('mm.download_btn');
    msg.textContent = `❌ ${e}`;
    _hideGlobalDownloadBar();
    log(t('log.download_failed', { error: e }), "error");
  }
}

// ── Global download bar helpers (always visible in modal header) ──

function _showGlobalDownloadBar(text) {
  const bar = document.getElementById("global-download-bar");
  const txt = document.getElementById("global-download-text");
  const fill = document.getElementById("global-download-fill");
  if (bar) bar.style.display = "flex";
  if (txt) txt.textContent = text || t('mm.downloading_item', { name: '' });
  if (fill) fill.style.width = "0%";
}

function _hideGlobalDownloadBar() {
  setTimeout(() => {
    const bar = document.getElementById("global-download-bar");
    const fill = document.getElementById("global-download-fill");
    if (bar) bar.style.display = "none";
    if (fill) fill.style.width = "0%";
  }, 3000);
}

async function setupDownloadProgressListener() {
  const { listen } = await import("@tauri-apps/api/event");
  await listen("download_progress", (event) => {
    const payload = event.payload;

    // ── Update global progress bar (always visible in modal header) ──
    const globalBar = document.getElementById("global-download-bar");
    const globalText = document.getElementById("global-download-text");
    const globalFill = document.getElementById("global-download-fill");
    if (globalBar) globalBar.style.display = "flex";

    // ── Update in-tab progress (Download tab) ──
    const area = document.getElementById("download-progress-area");
    const msg = document.getElementById("download-msg");
    const fill = document.getElementById("download-progress-fill");
    if (area) area.style.display = "block";

    let displayText = payload.message || "Downloading...";
    if (payload.percent !== undefined && payload.percent >= 0) {
      const pctStr = Math.round(payload.percent) + "%";
      if (payload.downloaded && payload.total_bytes) {
        const dl = (payload.downloaded / 1e6).toFixed(1);
        const tot = (payload.total_bytes / 1e6).toFixed(1);
        displayText = `Downloading... ${pctStr} (${dl} / ${tot} MB)`;
      } else {
        displayText = `Downloading... ${pctStr}`;
      }

      // Update global bar
      if (globalFill) globalFill.style.width = payload.percent + "%";
      // Update in-tab bar
      if (fill) fill.style.width = payload.percent + "%";
    }

    // Update text labels
    if (msg) msg.textContent = displayText;
    if (globalText) {
      globalText.textContent = displayText.length > 60
        ? displayText.substring(0, 57) + "..."
        : displayText;
    }

    // Handle completion (100% or "complete" in message)
    if ((payload.percent >= 100) || (payload.message && payload.message.includes("complete"))) {
      if (globalFill) globalFill.style.width = "100%";
      setTimeout(() => {
        if (globalBar) globalBar.style.display = "none";
        if (globalFill) globalFill.style.width = "0%";
      }, 3000);
    }
  });
}

function switchTab(tabName) {
  document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
  document.querySelector(`.tab-btn[data-tab="${tabName}"]`).classList.add("active");
  document.querySelectorAll(".tab-content").forEach((c) => c.classList.remove("active"));
  document.getElementById(`tab-${tabName}`).classList.add("active");
}

function openModelManager() {
  document.getElementById("model-manager").style.display = "flex";
  switchTab("models");
  loadModelsList();
  loadLorasList();
  loadStoragePathsIntoManager();
}

function closeModelManager() {
  document.getElementById("model-manager").style.display = "none";
  document.getElementById("download-progress-area").style.display = "none";
}

// ── Load model list ──

async function loadModelsList() {
  const listEl = document.getElementById("model-list");
  const infoEl = document.getElementById("models-disk-info");
  listEl.innerHTML = `<div class="model-empty">${t('mm.loading')}</div>`;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const result = await invoke("native_list_models");
    if (result.status === "ok" && result.models && result.models.length > 0) {
      infoEl.textContent = t('mm.total', { size: result.total_size_mb?.toFixed(0) || "?" });
      listEl.innerHTML = "";
      result.models.forEach((model) => listEl.appendChild(createModelItem(model, "model")));
    } else if (result.status === "ok") {
      listEl.innerHTML = `<div class="model-empty">${t('mm.no_models')}</div>`;
      infoEl.textContent = "";
    } else {
      listEl.innerHTML = `<div class="model-empty">${t('mm.error', { message: result.message || 'Unknown' })}</div>`;
      infoEl.textContent = "";
    }
  } catch (e) {
    listEl.innerHTML = `<div class="model-empty">${t('mm.failed_load', { error: e })}</div>`;
    infoEl.textContent = "";
  }
}

// ── Load lora list ──

async function loadLorasList() {
  const listEl = document.getElementById("lora-list-mgr");
  const infoEl = document.getElementById("loras-disk-info");
  listEl.innerHTML = `<div class="model-empty">${t('mm.loading')}</div>`;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const result = await invoke("native_list_loras");
    if (result.status === "ok" && result.loras && result.loras.length > 0) {
      infoEl.textContent = t('mm.total', { size: result.total_size_mb?.toFixed(0) || "?" });
      listEl.innerHTML = "";
      result.loras.forEach((lora) => listEl.appendChild(createModelItem(lora, "lora")));
    } else if (result.status === "ok") {
      listEl.innerHTML = `<div class="model-empty">${t('mm.no_loras')}</div>`;
      infoEl.textContent = "";
    } else {
      listEl.innerHTML = `<div class="model-empty">${t('mm.error', { message: result.message || 'Unknown' })}</div>`;
      infoEl.textContent = "";
    }
  } catch (e) {
    listEl.innerHTML = `<div class="model-empty">${t('mm.failed_load', { error: e })}</div>`;
    infoEl.textContent = "";
  }
}

// ── Create a model/lora item card ──

function createModelItem(item, type) {
  const div = document.createElement("div");
  div.className = "model-item";
  const name = item.name || item.repo_id || item.filename || "Unknown";
  const size = item.size_mb ? `${item.size_mb.toFixed(1)} MB` : "";
  const loaded = type === "model" && modelLoaded && name.toLowerCase().includes("pixel");
  const meta = item.metadata || null;
  let metaHtml = "";
  if (meta) {
    const tags = meta.tags ? meta.tags.slice(0, 5).map(t => `<span class="meta-tag">${t}</span>`).join("") : "";
    const words = meta.trained_words && meta.trained_words.length > 0
      ? `<div class="meta-words">${t('mm.item.trigger')} <code>${meta.trained_words.join(", ")}</code></div>` : "";
    const baseModel = meta.base_model ? `<span class="meta-base">${meta.base_model}</span>` : "";
    const source = meta.source ? `<span class="meta-source">${meta.source}</span>` : "";
    const desc = meta.description ? `<div class="meta-desc">${meta.description.substring(0, 150)}${meta.description.length > 150 ? "…" : ""}</div>` : "";
    metaHtml = `<div class="model-item-metadata">${baseModel}${source}${desc}${words}${tags ? `<div class="meta-tags">${tags}</div>` : ""}</div>`;
  }
  div.innerHTML = `
    <div class="model-item-info">
      <div class="model-item-name">${name}</div>
      <div class="model-item-meta">${type === "model" ? t('mm.badge.model') : t('mm.badge.lora')}${size ? " · " + size : ""}${loaded ? " · ✅ " + t('mm.item.active') : ""}${meta ? " · 📋 " + t('mm.item.indexed') : ""}</div>
      ${metaHtml}
    </div>
    <div class="model-item-actions">
      ${loaded ? `<button class="model-item-btn loaded" disabled>${t('mm.btn.loaded')}</button>` : ""}
      <button class="model-item-btn fetch-info" data-path="${item.path}" data-type="${type}">📋 ${t('mm.btn.info')}</button>
      <button class="model-item-btn danger" data-type="${type}" data-name="${name}">${t('mm.btn.delete')}</button>
    </div>
  `;
  const deleteBtn = div.querySelector(".model-item-btn.danger");
  deleteBtn.addEventListener("click", () => handleDelete(type, name));
  const fetchBtn = div.querySelector(".model-item-btn.fetch-info");
  if (fetchBtn) fetchBtn.addEventListener("click", () => handleFetchInfo(item.path, type));
  return div;
}

// ── Fetch metadata ──

async function handleFetchInfo(itemPath, type) {
  log(t('log.fetching_metadata'));
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const result = await invoke("fetch_metadata", { path: itemPath, itemType: type, civitaiId: null });
    if (result.status === "ok" && result.metadata) {
      const m = result.metadata;
      log(t('log.indexed', { name: m.name || 'Unknown', source: m.source }), "success");
      if (m.base_model) log(t('log.base_model', { model: m.base_model }));
      if (m.trained_words && m.trained_words.length > 0) log(t('log.trigger_words', { words: m.trained_words.join(', ') }));
      if (type === "model") loadModelsList();
      else loadLorasList();
    } else {
      log(t('log.no_metadata', { message: result.message || 'Unknown' }), "error");
    }
  } catch (e) {
    log(t('log.fetch_info_error', { error: e }), "error");
  }
}

// ── Delete ──

async function handleDelete(type, name) {
  if (!confirm(t('confirm.delete_model', { name }))) return;
  log(t('log.deleting', { type, name }));
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const cmd = type === "model" ? "native_delete_model" : "native_delete_lora";
    const paramName = type === "model" ? "modelName" : "loraName";
    const result = await invoke(cmd, { [paramName]: name });
    if (result.status === "ok") {
      log(t('log.deleted', { name }), "success");
      if (type === "model") loadModelsList();
      else loadLorasList();
      if (type === "lora") refreshLoraDropdown();
    } else {
      log(t('log.delete_failed', { message: result.message }), "error");
    }
  } catch (e) {
    log(t('log.delete_error', { error: e }), "error");
  }
}

// ── Download model ──

async function downloadModel(repoId) {
  const btn = document.getElementById("btn-download-model");
  btn.disabled = true;
  const area = document.getElementById("download-progress-area");
  const msg = document.getElementById("download-msg");
  const fill = document.getElementById("download-progress-fill");
  area.style.display = "block";
  msg.textContent = t('mm.downloading_model', { repo: repoId });
  fill.style.width = "0%";
  // Show global progress bar
  _showGlobalDownloadBar(`Downloading model: ${repoId}...`);
  log(t('log.downloading_model_repo', { repo: repoId }));
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const result = await invoke("download_model", { repoId });
    if (result.status === "ok") {
      msg.textContent = '✅ ' + t('mm.model_downloaded');
      fill.style.width = "100%";
      _hideGlobalDownloadBar();
      log(t('log.model_downloaded_path', { path: result.path }), "success");
      document.getElementById("model-repo-input").value = "";
      loadModelsList();
    } else {
      msg.textContent = `❌ ${result.message}`;
      _hideGlobalDownloadBar();
      log(t('log.model_download_failed', { message: result.message }), "error");
    }
  } catch (e) {
    msg.textContent = `❌ Error: ${e}`;
    _hideGlobalDownloadBar();
    log(t('log.download_error', { error: e }), "error");
  } finally {
    btn.disabled = false;
  }
}

// ── Download lora ──

async function downloadLora(url, filename) {
  const btn = document.getElementById("btn-download-lora");
  btn.disabled = true;
  const area = document.getElementById("download-progress-area");
  const msg = document.getElementById("download-msg");
  const fill = document.getElementById("download-progress-fill");
  area.style.display = "block";
  msg.textContent = t('mm.downloading_lora_btn');
  fill.style.width = "0%";
  // Show global progress bar
  _showGlobalDownloadBar("Downloading LoRA...");
  log(t('log.downloading_lora_url', { url }));
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const result = await invoke("native_download_lora", { url, filename: filename || null });
    if (result.status === "ok") {
      msg.textContent = '✅ ' + t('mm.lora_downloaded');
      fill.style.width = "100%";
      _hideGlobalDownloadBar();
      log(t('log.lora_downloaded_path', { path: result.path }), "success");
      document.getElementById("lora-url-input").value = "";
      document.getElementById("lora-name-input").value = "";
      loadLorasList();
      refreshLoraDropdown();
    } else {
      msg.textContent = `❌ ${result.message}`;
      _hideGlobalDownloadBar();
      log(t('log.lora_download_failed', { message: result.message }), "error");
    }
  } catch (e) {
    msg.textContent = `❌ Error: ${e}`;
    _hideGlobalDownloadBar();
    log(t('log.download_error', { error: e }), "error");
  } finally {
    btn.disabled = false;
  }
}

// ── Refresh lora dropdown ──

async function refreshLoraDropdown() {
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const result = await invoke("native_list_loras");
    if (result.status === "ok" && result.loras) {
      availableLoras = result.loras.map(l => typeof l === "string" ? l : l.name);
      updateLoraDropdown();
      log(t('log.loras_refreshed', { count: availableLoras.length }));
    }
  } catch (e) {
    console.error("Lora dropdown refresh failed:", e);
  }
}

// ════════════════════════════════════════════════════════════
// LAYER PANEL
// ════════════════════════════════════════════════════════════

function setupLayerPanelListeners() {
  document.getElementById("btn-layer-add").addEventListener("click", () => addLayer());
  document.getElementById("btn-layer-dup").addEventListener("click", () => duplicateLayer());
  document.getElementById("btn-layer-del").addEventListener("click", () => deleteLayer());
  document.getElementById("btn-layer-up").addEventListener("click", () => moveLayer(-1));
  document.getElementById("btn-layer-down").addEventListener("click", () => moveLayer(1));
  document.getElementById("btn-layer-merge").addEventListener("click", () => mergeDown());
}

function addLayer(name) {
  // Add transparent buffer to all frames
  for (const frame of project.frames) {
    frame.layerPixels.push(createTransparentBuffer(CANVAS_W, CANVAS_H));
  }
  const layerName = name || `Layer ${project.layers.length + 1}`;
  project.layers.push({ name: layerName, visible: true, opacity: 1.0, blendMode: "normal" });
  project.activeLayer = project.layers.length - 1;
  renderLayerList();
  render();
  updateStatusBar();
}

function duplicateLayer() {
  // Copy active layer's pixels across all frames
  for (const frame of project.frames) {
    frame.layerPixels.push(new Uint8ClampedArray(frame.layerPixels[project.activeLayer]));
  }
  const src = project.layers[project.activeLayer];
  const newName = `${src.name} copy`;
  project.layers.push({ name: newName, visible: true, opacity: src.opacity, blendMode: src.blendMode || "normal" });
  project.activeLayer = project.layers.length - 1;
  renderLayerList();
  render();
  updateStatusBar();
}

function deleteLayer() {
  if (project.layers.length <= 1) {
    log(t('log.cannot_delete_last_layer'), "error");
    return;
  }
  const idx = project.activeLayer;
  for (const frame of project.frames) {
    frame.layerPixels.splice(idx, 1);
  }
  project.layers.splice(idx, 1);
  if (project.activeLayer >= project.layers.length) {
    project.activeLayer = project.layers.length - 1;
  }
  renderLayerList();
  render();
  updateStatusBar();
}

function moveLayer(direction) {
  // direction: -1 = up (towards top of stack), +1 = down
  // Array index 0 = top of stack. Moving "up" = index decreases.
  const idx = project.activeLayer;
  const newIdx = idx + direction; // direction -1 (up) → newIdx = idx+1? No...
  // Actually: top of array = top of stack = drawn last.
  // "Up" visually = higher in the list = lower index.
  // So moveLayer(-1) should decrease index, moveLayer(+1) should increase.
  const target = idx + direction;
  if (target < 0 || target >= project.layers.length) return;

  // Swap layers
  const tmpLayer = project.layers[idx];
  project.layers[idx] = project.layers[target];
  project.layers[target] = tmpLayer;

  // Swap pixel buffers in all frames
  for (const frame of project.frames) {
    const tmp = frame.layerPixels[idx];
    frame.layerPixels[idx] = frame.layerPixels[target];
    frame.layerPixels[target] = tmp;
  }

  project.activeLayer = target;
  renderLayerList();
  render();
  updateStatusBar();
}

function mergeDown() {
  // Merge active layer into the one below (higher index = lower in stack)
  const idx = project.activeLayer;
  if (idx >= project.layers.length - 1) {
    log(t('log.no_layer_to_merge'), "error");
    return;
  }
  const below = idx + 1;
  for (const frame of project.frames) {
    const src = frame.layerPixels[idx];
    const dst = frame.layerPixels[below];
    const opacity = project.layers[idx].opacity;
    // Alpha-blend src onto dst
    for (let p = 0; p < dst.length; p += 4) {
      const srcA = (src[p + 3] / 255) * opacity;
      if (srcA === 0) continue;
      const inv = 1 - srcA;
      dst[p]     = src[p]     * srcA + dst[p]     * inv;
      dst[p + 1] = src[p + 1] * srcA + dst[p + 1] * inv;
      dst[p + 2] = src[p + 2] * srcA + dst[p + 2] * inv;
      dst[p + 3] = Math.max(dst[p + 3] / 255, srcA) * 255;
    }
    // Remove the src layer buffer
    frame.layerPixels.splice(idx, 1);
  }
  project.layers.splice(idx, 1);
  project.activeLayer = below > project.layers.length - 1 ? project.layers.length - 1 : below - 1;
  if (project.activeLayer < 0) project.activeLayer = 0;
  renderLayerList();
  render();
  updateStatusBar();
}

function renderLayerList() {
  const listEl = document.getElementById("layer-list");
  listEl.innerHTML = "";
  // Display top of stack first (index 0 = top)
  project.layers.forEach((layer, idx) => {
    const item = document.createElement("div");
    item.className = "layer-item";
    if (idx === project.activeLayer) item.classList.add("active");

    const eye = document.createElement("span");
    eye.className = "layer-eye";
    eye.textContent = layer.visible ? "👁" : "🚫";
    if (!layer.visible) eye.classList.add("hidden");
    eye.addEventListener("click", (e) => {
      e.stopPropagation();
      layer.visible = !layer.visible;
      renderLayerList();
      render();
    });

    const name = document.createElement("span");
    name.className = "layer-name";
    name.textContent = layer.name;
    name.addEventListener("dblclick", (e) => {
      e.stopPropagation();
      const input = document.createElement("input");
      input.className = "layer-name-input";
      input.value = layer.name;
      name.replaceWith(input);
      input.focus();
      input.select();
      const commit = () => {
        layer.name = input.value || layer.name;
        renderLayerList();
      };
      input.addEventListener("blur", commit);
      input.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") commit();
        if (ev.key === "Escape") renderLayerList();
      });
    });

    const opacityLabel = document.createElement("span");
    opacityLabel.className = "layer-opacity";
    opacityLabel.textContent = Math.round(layer.opacity * 100) + "%";

    // Blend mode dropdown
    const blendSelect = document.createElement("select");
    blendSelect.className = "layer-blend-select";
    blendSelect.value = layer.blendMode || "normal";
    blendSelect.innerHTML = BLEND_MODES.map(m => `<option value="${m}" ${m === (layer.blendMode || "normal") ? "selected" : ""}>${t('blend.' + m)}</option>`).join("");
    blendSelect.addEventListener("change", (e) => {
      e.stopPropagation();
      layer.blendMode = e.target.value;
      render();
    });
    blendSelect.addEventListener("click", (e) => e.stopPropagation());

    // Opacity slider on click
    item.addEventListener("click", () => {
      project.activeLayer = idx;
      renderLayerList();
      updateStatusBar();
    });

    // Right-click for opacity slider
    item.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      const slider = prompt(t('prompt.opacity', { name: layer.name }), Math.round(layer.opacity * 100));
      if (slider !== null) {
        layer.opacity = Math.max(0, Math.min(1, parseInt(slider) / 100));
        renderLayerList();
        render();
      }
    });

    item.appendChild(eye);
    item.appendChild(name);
    item.appendChild(blendSelect);
    item.appendChild(opacityLabel);
    listEl.appendChild(item);
  });
}

// ════════════════════════════════════════════════════════════
// ANIMATION TIMELINE
// ════════════════════════════════════════════════════════════

let isPlaying = false;
let playTimeout = null;

function setupTimelineListeners() {
  document.getElementById("btn-frame-add").addEventListener("click", addFrame);
  document.getElementById("btn-frame-dup").addEventListener("click", duplicateFrame);
  document.getElementById("btn-frame-del").addEventListener("click", deleteFrame);
  document.getElementById("btn-frame-left").addEventListener("click", () => moveFrame(-1));
  document.getElementById("btn-frame-right").addEventListener("click", () => moveFrame(1));
  document.getElementById("btn-play").addEventListener("click", togglePlay);
  document.getElementById("btn-onion").addEventListener("click", toggleOnionSkin);
  document.getElementById("fps-input").addEventListener("change", (e) => {
    project.fps = Math.max(1, Math.min(60, parseInt(e.target.value) || 8));
    if (isPlaying) { stopPlay(); startPlay(); }
  });
  document.getElementById("frame-duration-input").addEventListener("change", (e) => {
    const ms = Math.max(0, parseInt(e.target.value) || 0);
    if (project.frames[project.activeFrame]) {
      project.frames[project.activeFrame].duration = ms;
      if (isPlaying) { stopPlay(); startPlay(); }
    }
  });
  document.getElementById("btn-tag-add").addEventListener("click", () => openTagDialog(-1));
}

function addFrame() {
  // Copy all layer pixels from active frame
  const srcFrame = project.frames[project.activeFrame];
  const newLayerPixels = srcFrame.layerPixels.map(buf => new Uint8ClampedArray(buf));
  project.frames.splice(project.activeFrame + 1, 0, {
    layerPixels: newLayerPixels,
    duration: srcFrame.duration,
  });
  project.activeFrame++;
  undoStack = [];
  redoStack = [];
  updateUndoRedoButtons();
  render();
  renderTimeline();
  updateStatusBar();
}

function duplicateFrame() {
  addFrame(); // addFrame already copies from active frame
}

function deleteFrame() {
  if (project.frames.length <= 1) {
    log(t('log.cannot_delete_last_frame'), "error");
    return;
  }
  project.frames.splice(project.activeFrame, 1);
  if (project.activeFrame >= project.frames.length) {
    project.activeFrame = project.frames.length - 1;
  }
  // Adjust tags that reference deleted frame
  for (const tag of project.tags) {
    if (tag.end >= project.frames.length) tag.end = project.frames.length - 1;
    if (tag.start >= project.frames.length) tag.start = project.frames.length - 1;
    if (tag.start > tag.end) tag.start = tag.end;
  }
  undoStack = [];
  redoStack = [];
  updateUndoRedoButtons();
  render();
  renderTimeline();
  updateStatusBar();
}

function moveFrame(direction) {
  const idx = project.activeFrame;
  const target = idx + direction;
  if (target < 0 || target >= project.frames.length) return;
  const tmp = project.frames[idx];
  project.frames[idx] = project.frames[target];
  project.frames[target] = tmp;
  project.activeFrame = target;
  render();
  renderTimeline();
  updateStatusBar();
}

function selectFrame(idx) {
  if (isPlaying) stopPlay();
  project.activeFrame = Math.max(0, Math.min(project.frames.length - 1, idx));
  undoStack = [];
  redoStack = [];
  updateUndoRedoButtons();
  // Sync duration input
  const durInput = document.getElementById("frame-duration-input");
  if (durInput) durInput.value = project.frames[project.activeFrame]?.duration || 0;
  render();
  renderTimeline();
  updateStatusBar();
}

function togglePlay() {
  if (isPlaying) stopPlay();
  else startPlay();
}

function startPlay() {
  isPlaying = true;
  document.getElementById("btn-play").textContent = "⏸";

  function scheduleNext() {
    const frame = project.frames[project.activeFrame];
    const tagFps = activeTagIdx >= 0 ? project.tags[activeTagIdx].fps : project.fps;
    // Per-frame duration: if > 0 use it, else derive from FPS
    const frameMs = (frame && frame.duration && frame.duration > 0)
      ? frame.duration
      : 1000 / tagFps;

    playTimeout = setTimeout(() => {
      let next;
      if (activeTagIdx >= 0) {
        const tag = project.tags[activeTagIdx];
        if (project.activeFrame >= tag.end) next = tag.start;
        else next = project.activeFrame + 1;
      } else {
        if (project.activeFrame >= project.frames.length - 1) next = 0;
        else next = project.activeFrame + 1;
      }
      project.activeFrame = next;
      render();
      renderTimeline();
      updateStatusBar();
      if (isPlaying) scheduleNext();
    }, frameMs);
  }
  scheduleNext();
}

function stopPlay() {
  isPlaying = false;
  document.getElementById("btn-play").textContent = "▶";
  if (playTimeout) clearTimeout(playTimeout);
  playTimeout = null;
}

function toggleOnionSkin() {
  project.onionSkin = !project.onionSkin;
  document.getElementById("btn-onion").classList.toggle("active", project.onionSkin);
  render();
}

function renderTimeline() {
  renderFrameThumbnails();
  renderTagBar();
}

function renderFrameThumbnails() {
  const container = document.getElementById("timeline-frames");
  container.innerHTML = "";
  const thumbSize = 48;

  project.frames.forEach((frame, idx) => {
    const thumb = document.createElement("div");
    thumb.className = "frame-thumb";
    if (idx === project.activeFrame) thumb.classList.add("active");

    const tc = document.createElement("canvas");
    tc.width = CANVAS_W;
    tc.height = CANVAS_H;
    tc.style.width = thumbSize + "px";
    tc.style.height = thumbSize + "px";
    const tctx = tc.getContext("2d");
    tctx.imageSmoothingEnabled = false;

    // Onion skin: draw prev frame in blue
    if (project.onionSkin && idx === project.activeFrame && idx > 0) {
      const prevFrame = project.frames[idx - 1];
      const onionData = tctx.createImageData(CANVAS_W, CANVAS_H);
      compositeFrameInto(onionData.data, idx - 1);
      for (let p = 0; p < onionData.data.length; p += 4) {
        if (onionData.data[p + 3] > 0) {
          onionData.data[p] = 96;
          onionData.data[p + 1] = 165;
          onionData.data[p + 2] = 250;
          onionData.data[p + 3] = 77;
        }
      }
      tctx.putImageData(onionData, 0, 0);
    }

    // Composite this frame
    const fData = tctx.createImageData(CANVAS_W, CANVAS_H);
    compositeFrameInto(fData.data, idx);
    // If this is the active frame and onion skin, overlay on top of blue ghost
    tctx.putImageData(fData, 0, 0);

    // Onion skin: draw next frame in red (only for active frame)
    if (project.onionSkin && idx === project.activeFrame && idx < project.frames.length - 1) {
      const nextFrame = project.frames[idx + 1];
      const onionData2 = tctx.createImageData(CANVAS_W, CANVAS_H);
      compositeFrameInto(onionData2.data, idx + 1);
      // Need to blend, not overwrite. Use a temp canvas.
      const tmpC = document.createElement("canvas");
      tmpC.width = CANVAS_W;
      tmpC.height = CANVAS_H;
      const tmpCtx = tmpC.getContext("2d");
      for (let p = 0; p < onionData2.data.length; p += 4) {
        if (onionData2.data[p + 3] > 0) {
          onionData2.data[p] = 248;
          onionData2.data[p + 1] = 113;
          onionData2.data[p + 2] = 113;
          onionData2.data[p + 3] = 77;
        }
      }
      tmpCtx.putImageData(onionData2, 0, 0);
      tctx.drawImage(tmpC, 0, 0);
    }

    thumb.appendChild(tc);
    const num = document.createElement("span");
    num.className = "frame-thumb-num";
    num.textContent = idx + 1;
    thumb.appendChild(num);

    thumb.addEventListener("click", () => selectFrame(idx));
    container.appendChild(thumb);
  });
}

// Composite a specific frame's layers into a provided buffer
function compositeFrameInto(buf, frameIdx) {
  const frame = project.frames[frameIdx];
  buf.fill(0);
  for (let li = project.layers.length - 1; li >= 0; li--) {
    const layer = project.layers[li];
    if (!layer.visible) continue;
    const layerPx = frame.layerPixels[li];
    const opacity = layer.opacity;
    const blendMode = layer.blendMode || "normal";
    for (let p = 0; p < buf.length; p += 4) {
      const srcA = (layerPx[p + 3] / 255) * opacity;
      if (srcA === 0) continue;
      const inv = 1 - srcA;
      const [bR, bG, bB] = applyBlend(blendMode, layerPx[p], layerPx[p + 1], layerPx[p + 2], buf[p], buf[p + 1], buf[p + 2]);
      buf[p]     = bR * srcA + buf[p]     * inv;
      buf[p + 1] = bG * srcA + buf[p + 1] * inv;
      buf[p + 2] = bB * srcA + buf[p + 2] * inv;
      buf[p + 3] = Math.max(buf[p + 3] / 255, srcA) * 255;
    }
  }
}

function renderTagBar() {
  const tagsEl = document.getElementById("timeline-tags");
  const inlineEl = document.getElementById("tag-list-inline");
  tagsEl.innerHTML = "";
  inlineEl.innerHTML = "";

  project.tags.forEach((tag, idx) => {
    // Tag bar (above timeline)
    const bar = document.createElement("div");
    bar.className = "timeline-tag";
    if (idx === activeTagIdx) bar.classList.add("active");
    bar.style.background = tag.color + "33";
    bar.style.color = tag.color;
    bar.style.borderLeft = `3px solid ${tag.color}`;
    bar.textContent = `${tag.name} (${tag.start + 1}-${tag.end + 1})`;
    bar.addEventListener("click", () => {
      activeTagIdx = (activeTagIdx === idx) ? -1 : idx;
      renderTagBar();
    });
    bar.addEventListener("dblclick", () => openTagDialog(idx));
    tagsEl.appendChild(bar);

    // Inline tag chip
    const chip = document.createElement("span");
    chip.className = "tag-chip";
    chip.style.background = tag.color + "33";
    chip.style.color = tag.color;
    chip.textContent = tag.name;
    chip.addEventListener("click", () => {
      activeTagIdx = (activeTagIdx === idx) ? -1 : idx;
      selectFrame(tag.start);
      renderTagBar();
    });
    inlineEl.appendChild(chip);
  });
}

// ════════════════════════════════════════════════════════════
// TAG EDITING
// ════════════════════════════════════════════════════════════

function openTagDialog(idx) {
  editingTagIdx = idx;
  const dialog = document.getElementById("tag-dialog");
  if (idx >= 0 && project.tags[idx]) {
    const t = project.tags[idx];
    document.getElementById("tag-name").value = t.name;
    document.getElementById("tag-color").value = t.color;
    document.getElementById("tag-start").value = t.start;
    document.getElementById("tag-end").value = t.end;
    document.getElementById("tag-fps").value = t.fps;
    document.getElementById("tag-delete").style.display = "inline-block";
  } else {
    document.getElementById("tag-name").value = "New Tag";
    document.getElementById("tag-color").value = "#4ade80";
    document.getElementById("tag-start").value = project.activeFrame;
    document.getElementById("tag-end").value = project.activeFrame;
    document.getElementById("tag-fps").value = project.fps;
    document.getElementById("tag-delete").style.display = "none";
  }
  dialog.style.display = "flex";
}

function setupExportListeners() {
  // Tag dialog buttons
  document.getElementById("tag-save").addEventListener("click", () => {
    const name = document.getElementById("tag-name").value || "Tag";
    const color = document.getElementById("tag-color").value;
    const start = Math.max(0, Math.min(project.frames.length - 1, parseInt(document.getElementById("tag-start").value) || 0));
    const end = Math.max(start, Math.min(project.frames.length - 1, parseInt(document.getElementById("tag-end").value) || start));
    const fps = Math.max(1, Math.min(60, parseInt(document.getElementById("tag-fps").value) || 8));

    if (editingTagIdx >= 0) {
      project.tags[editingTagIdx] = { name, color, start, end, fps };
    } else {
      project.tags.push({ name, color, start, end, fps });
      activeTagIdx = project.tags.length - 1;
    }
    document.getElementById("tag-dialog").style.display = "none";
    renderTagBar();
  });

  document.getElementById("tag-cancel").addEventListener("click", () => {
    document.getElementById("tag-dialog").style.display = "none";
  });

  document.getElementById("tag-delete").addEventListener("click", () => {
    if (editingTagIdx >= 0) {
      project.tags.splice(editingTagIdx, 1);
      if (activeTagIdx === editingTagIdx) activeTagIdx = -1;
    }
    document.getElementById("tag-dialog").style.display = "none";
    renderTagBar();
  });

  // Spritesheet export dialog
  document.getElementById("btn-export-sheet").addEventListener("click", openSheetExport);
  document.getElementById("sheet-cancel").addEventListener("click", () => {
    document.getElementById("sheet-dialog").style.display = "none";
  });
  document.getElementById("sheet-export").addEventListener("click", doSheetExport);
  document.querySelectorAll('input[name="sheet-layout"]').forEach(r => {
    r.addEventListener("change", renderSheetPreview);
  });
  document.getElementById("sheet-scale").addEventListener("change", renderSheetPreview);
  document.getElementById("sheet-json").addEventListener("change", renderSheetPreview);
}

// ════════════════════════════════════════════════════════════
// SPRITESHEET EXPORT
// ════════════════════════════════════════════════════════════

function openSheetExport() {
  document.getElementById("sheet-dialog").style.display = "flex";
  renderSheetPreview();
}

function renderSheetPreview() {
  const layout = document.querySelector('input[name="sheet-layout"]:checked')?.value || "per-tag";
  const scale = parseInt(document.getElementById("sheet-scale").value) || 1;
  const jsonOn = document.getElementById("sheet-json").checked;
  const previewEl = document.getElementById("sheet-preview");

  let cols, rows, sheetW, sheetH, layoutLabel;
  const fw = CANVAS_W;
  const fh = CANVAS_H;

  if (layout === "horizontal") {
    cols = project.frames.length;
    rows = 1;
    layoutLabel = t('dialog.sheet.horizontal');
  } else if (layout === "per-tag") {
    // The preview label always follows the checked option — even when the
    // project has no tag yet (one row of frames then).
    rows = Math.max(1, project.tags.length);
    cols = project.tags.length
      ? Math.max(...project.tags.map(t => t.end - t.start + 1))
      : project.frames.length;
    layoutLabel = t('dialog.sheet.per_tag');
  } else {
    cols = Math.max(1, Math.ceil(Math.sqrt(project.frames.length)));
    rows = Math.max(1, Math.ceil(project.frames.length / cols));
    layoutLabel = t('dialog.sheet.grid');
  }

  sheetW = cols * fw * scale;
  sheetH = rows * fh * scale;

  let html = `<p>${t('dialog.sheet.preview', { layout: layoutLabel, cols, rows, width: sheetW, height: sheetH })}</p>`;

  // Build a mini preview canvas
  const previewScale = Math.max(1, Math.floor(200 / sheetW));
  const pc = document.createElement("canvas");
  pc.width = cols * fw;
  pc.height = rows * fh;
  const pctx = pc.getContext("2d");
  pctx.imageSmoothingEnabled = false;

  if (layout === "per-tag" && project.tags.length > 0) {
    project.tags.forEach((tag, row) => {
      const frameCount = tag.end - tag.start + 1;
      for (let col = 0; col < frameCount; col++) {
        const frameIdx = tag.start + col;
        drawCompositeToCanvas(pctx, col * fw, row * fh, frameIdx);
      }
    });
  } else {
    for (let i = 0; i < project.frames.length; i++) {
      const col = i % cols;
      const row = Math.floor(i / cols);
      drawCompositeToCanvas(pctx, col * fw, row * fh, i);
    }
  }

  pc.style.width = (pc.width * previewScale) + "px";
  pc.style.height = (pc.height * previewScale) + "px";
  html += `<div style="display:flex;justify-content:center;margin-top:8px;"></div>`;
  previewEl.innerHTML = html;
  previewEl.appendChild(pc);

  if (jsonOn && layout === "per-tag" && project.tags.length > 0) {
    let jsonPreview = '{\n';
    jsonPreview += `  "frame_width": ${fw * scale},\n`;
    jsonPreview += `  "frame_height": ${fh * scale},\n`;
    project.tags.forEach((tag, row) => {
      jsonPreview += `  "${tag.name}": { "row": ${row}, "frame_count": ${tag.end - tag.start + 1}, "fps": ${tag.fps} },\n`;
    });
    jsonPreview = jsonPreview.slice(0, -2) + '\n}';
    previewEl.appendChild(document.createElement("br"));
    const pre = document.createElement("pre");
    pre.style.cssText = "text-align:left;font-size:10px;color:var(--text-dim);margin-top:8px;white-space:pre-wrap;";
    pre.textContent = jsonPreview;
    previewEl.appendChild(pre);
  }
}

function drawCompositeToCanvas(targetCtx, dx, dy, frameIdx) {
  const tmpData = targetCtx.createImageData(CANVAS_W, CANVAS_H);
  compositeFrameInto(tmpData.data, frameIdx);
  const tmpC = document.createElement("canvas");
  tmpC.width = CANVAS_W;
  tmpC.height = CANVAS_H;
  tmpC.getContext("2d").putImageData(tmpData, 0, 0);
  targetCtx.drawImage(tmpC, dx, dy);
}

/**
 * The universal sheet description: the standard Aseprite / TexturePacker JSON-Array format, read by Godot,
 * Unity, GameMaker, Phaser, Defold, LÖVE… Pure: the e2e suite checks it through window.__EXPORT__.sheetJson.
 * opts: { usePerTag, cols, fw, fh, scale, sheetW, sheetH, fname }
 */
function buildSheetJson({ usePerTag, cols, fw, fh, scale, sheetW, sheetH, fname }) {
  const S = scale;
  const tagOf = (f) => project.tags.find(tg => f >= tg.start && f <= tg.end);
  const durationOf = (f) => {
    const d = project.frames[f]?.duration || 0;
    return d > 0 ? d : Math.round(1000 / (tagOf(f)?.fps || 8));
  };
  const cells = [];          // in sheet order: { f, x, y }
  const frameTags = [];
  if (usePerTag) {
    project.tags.forEach((tag, row) => {
      const from = cells.length;
      for (let f = tag.start; f <= tag.end; f++) cells.push({ f, x: (f - tag.start) * fw, y: row * fh });
      frameTags.push({ name: tag.name, from, to: cells.length - 1, direction: "forward" });
    });
  } else {
    for (let i = 0; i < project.frames.length; i++) cells.push({ f: i, x: (i % cols) * fw, y: Math.floor(i / cols) * fh });
    project.tags.forEach(tag => frameTags.push({ name: tag.name, from: tag.start, to: tag.end, direction: "forward" }));
  }
  const meta = {
    frames: cells.map(({ f, x, y }, i) => ({
      filename: `${tagOf(f)?.name || "frame"} ${i}`,
      frame: { x: x * S, y: y * S, w: fw * S, h: fh * S },
      rotated: false,
      trimmed: false,
      spriteSourceSize: { x: 0, y: 0, w: fw * S, h: fh * S },
      sourceSize: { w: fw * S, h: fh * S },
      duration: durationOf(f),
    })),
    meta: {
      app: "Pixeliate",
      version: "0.1",
      image: `${fname}.png`,
      format: "RGBA8888",
      size: { w: sheetW, h: sheetH },
      scale: "1",
      frameTags,
      layers: [],
      slices: [],
    },
  };
  return meta;
}

async function doSheetExport() {
  const layout = document.querySelector('input[name="sheet-layout"]:checked')?.value || "per-tag";
  const scale = parseInt(document.getElementById("sheet-scale").value) || 1;
  const jsonOn = document.getElementById("sheet-json").checked;

  let cols, rows;
  const fw = CANVAS_W;
  const fh = CANVAS_H;
  const usePerTag = layout === "per-tag" && project.tags.length > 0;

  if (layout === "horizontal" || (layout === "per-tag" && project.tags.length === 0)) {
    cols = project.frames.length;
    rows = 1;
  } else if (usePerTag) {
    rows = project.tags.length;
    cols = Math.max(...project.tags.map(t => t.end - t.start + 1));
  } else {
    cols = Math.ceil(Math.sqrt(project.frames.length));
    rows = Math.ceil(project.frames.length / cols);
  }

  const sheetW = cols * fw * scale;
  const sheetH = rows * fh * scale;

  // Build the sheet at native resolution first
  const sheetC = document.createElement("canvas");
  sheetC.width = cols * fw;
  sheetC.height = rows * fh;
  const sheetCtx = sheetC.getContext("2d");
  sheetCtx.imageSmoothingEnabled = false;

  if (usePerTag) {
    project.tags.forEach((tag, row) => {
      const frameCount = tag.end - tag.start + 1;
      for (let col = 0; col < frameCount; col++) {
        drawCompositeToCanvas(sheetCtx, col * fw, row * fh, tag.start + col);
      }
    });
  } else {
    for (let i = 0; i < project.frames.length; i++) {
      const col = i % cols;
      const row = Math.floor(i / cols);
      drawCompositeToCanvas(sheetCtx, col * fw, row * fh, i);
    }
  }

  // Scale up if needed
  let finalC = sheetC;
  if (scale > 1) {
    finalC = document.createElement("canvas");
    finalC.width = sheetW;
    finalC.height = sheetH;
    const fctx = finalC.getContext("2d");
    fctx.imageSmoothingEnabled = false;
    fctx.drawImage(sheetC, 0, 0, sheetW, sheetH);
  }

  // Save PNG via native dialog
  const blob = await canvasToBlob(finalC, "image/png");
  const ts = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
  const fname = `spritesheet_${cols}x${rows}_${ts}`;
  const saved = await saveBlobWithDialog(
    blob, `${fname}.png`,
    [{ description: "PNG Image", accept: {"image/png": [".png"]}}]
  );
  if (saved) log('✅ ' + t('log.exported_spritesheet', { w: sheetW, h: sheetH }), "success");

  // The universal description file (2026-11-26, owner: "un export en spritesheet utilisable partout"):
  // the standard Aseprite / TexturePacker JSON-Array format, read by Godot, Unity, GameMaker, Phaser,
  // Defold, LÖVE… Written for every layout, always.
  if (jsonOn !== false) {
    const meta = buildSheetJson({ usePerTag, cols, fw, fh, scale, sheetW, sheetH, fname });
    const jsonBlob = new Blob([JSON.stringify(meta, null, 2)], { type: "application/json" });
    const jsonSaved = await saveBlobWithDialog(
      jsonBlob, `${fname}.json`,
      [{ description: "JSON Metadata", accept: {"application/json": [".json"]}}]
    );
    if (jsonSaved) log('✅ ' + t('log.exported_json'), "success");
  }

  document.getElementById("sheet-dialog").style.display = "none";
}

// ════════════════════════════════════════════════════════════
// STATUS BAR
// ════════════════════════════════════════════════════════════

function updateStatusBar() {
  const layerName = project.layers[project.activeLayer]?.name || "?";
  document.getElementById("status-layer").textContent = t('statusbar.layer', { name: layerName });
  document.getElementById("status-frame").textContent = t('statusbar.frame', { index: project.activeFrame + 1, total: project.frames.length });
  let tagText = "";
  if (activeTagIdx >= 0 && project.tags[activeTagIdx]) {
    tagText = t('statusbar.tag', { name: project.tags[activeTagIdx].name });
  }
  const tagEl = document.getElementById("status-tag");
  if (tagEl) tagEl.textContent = tagText;
}

// ════════════════════════════════════════════════════════════
// PROJECT SAVE / LOAD (.pixial)
// ════════════════════════════════════════════════════════════

function serializeProject() {
  return JSON.stringify({
    version: 1,
    width: CANVAS_W,
    height: CANVAS_H,
    fps: project.fps,
    layers: project.layers,
    frames: project.frames.map(f => ({
      duration: f.duration,
      // Convert Uint8ClampedArray → regular array for JSON
      layerPixels: f.layerPixels.map(buf => Array.from(buf)),
    })),
    tags: project.tags,
  });
}

function deserializeProject(json) {
  const data = JSON.parse(json);
  CANVAS_W = data.width;
  CANVAS_H = data.height;
  project.fps = data.fps || 8;
  project.layers = data.layers.map(l => ({
    ...l,
    blendMode: l.blendMode || "normal",
  }));
  project.frames = data.frames.map(f => ({
    duration: f.duration || 125,
    layerPixels: f.layerPixels.map(arr => new Uint8ClampedArray(arr)),
  }));
  project.tags = data.tags || [];
  project.activeLayer = 0;
  project.activeFrame = 0;
  activeTagIdx = -1;
  resizeCanvases(CANVAS_W, CANVAS_H);
  render();
  renderLayerList();
  renderTimeline();
  updateCanvasInfo();
  updateStatusBar();
  undoStack = [];
  redoStack = [];
  updateUndoRedoButtons();
}

async function saveProject() {
  const json = serializeProject();
  const blob = new Blob([json], { type: "application/json" });
  const ts = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
  const saved = await saveBlobWithDialog(
    blob,
    `pixeliate_project_${CANVAS_W}x${CANVAS_H}_${project.frames.length}f_${ts}.pixial`,
    [
      { description: "Pixeliate Project", accept: {"application/json": [".pixial"]}},
      { description: "JSON", accept: {"application/json": [".json"]}},
    ]
  );
  if (saved) {
    log('💾 ' + t('log.project_saved', { frames: project.frames.length, layers: project.layers.length }), "success");
    showToast(t('toast.project_saved', { frames: project.frames.length, layers: project.layers.length }), "success");
  }
}
document.getElementById("btn-save-project").addEventListener("click", saveProject);
// Also wire the visible menubar save button to the same handler
const _visibleSave = document.getElementById("btn-save");
if (_visibleSave) _visibleSave.addEventListener("click", saveProject);

document.getElementById("btn-open-project").addEventListener("click", () => {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = ".pixial,.json,application/json";
  input.addEventListener("change", (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (ev) => {
      try {
        deserializeProject(ev.target.result);
        log(t('log.project_loaded', { file: file.name }), "success");
        showToast(t('toast.project_loaded', { file: file.name }), "success");
      } catch (err) {
        log(t('log.project_load_failed', { error: err }), "error");
        showToast(t('toast.project_load_failed', { error: err }), "error");
      }
    };
    reader.readAsText(file);
  });
  input.click();
});

// ════════════════════════════════════════════════════════════
// APP API — consumed by src/creer-ui.js (Créer tab, Qualité, job queue)
// ════════════════════════════════════════════════════════════
export const Pixeliate = {
  get project() { return project; },
  get canvasW() { return CANVAS_W; },
  get canvasH() { return CANVAS_H; },
  get activeTagIdx() { return activeTagIdx; },
  set activeTagIdx(v) { activeTagIdx = v; },
  get activeFrame() { return project.activeFrame; },
  set activeFrame(v) { project.activeFrame = v; },
  get activeLayer() { return project.activeLayer; },
  set activeLayer(v) { project.activeLayer = v; },
  render, renderLayerList, renderTimeline, updateStatusBar, updateUndoRedoButtons,
  addLayer, showToast, log, importSpriteSequence, zoomFit, setZoom,
  runPipelineJob, cancelPipelineJob,
  legacyToolsOn, setLegacyTools,
  pushUndoScoped: pushUndo,
  CREATURE_DIRECTIONS, DIRECTION_COLORS, CREATURE_SPRITE_FPS,
};

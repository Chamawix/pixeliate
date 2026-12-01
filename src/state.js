/**
 * state.js — Centralized shared state for Pixeliate.
 *
 * All mutable globals that were previously top-level `let`/`const` live here.
 * Modules import `S` and read/write properties on it.
 *
 * Convention: S is the single source of truth for all cross-module state.
 */

// ── Canvas dimensions ──
export const S = {
  // Canvas state (dynamic)
  CANVAS_W: 64,
  CANVAS_H: 64,
  PIXEL_SIZE: 10,

  // Project data model
  project: {
    layers: [],
    frames: [],
    tags: [],
    activeLayer: 0,
    activeFrame: 0,
    fps: 8,
    onionSkin: false,
  },

  // Tag state
  activeTagIdx: -1,
  editingTagIdx: -1,

  // Composited pixels cache
  compositedData: null,
  compositedPixels: null,

  // Inpaint mask
  maskData: null,
  maskPixels: null,
  maskCanvas: null,
  maskCtx: null,

  // AI generation counter
  aiGenCounter: 0,

  // Tool state
  currentTool: 'pencil',
  currentColor: { r: 255, g: 0, b: 255, a: 255 },
  isDrawing: false,
  lastX: -1,
  lastY: -1,
  shapeStartX: -1,
  shapeStartY: -1,
  shapeSnapshot: null,

  // Selection state
  selectionMask: null,
  hasSelection: false,
  selStartX: -1,
  selStartY: -1,
  lassoPoints: [],
  floatingPixels: null,
  floatingOffset: { x: 0, y: 0 },
  isMovingSelection: false,
  moveStartX: 0,
  moveStartY: 0,
  moveOriginOffset: { x: 0, y: 0 },

  // Symmetry
  symmetryMode: 0,

  // Undo/redo
  undoStack: [],
  redoStack: [],

  // Color picker
  currentHue: 300,
  currentSat: 1.0,
  currentVal: 1.0,
  recentColors: [],

  // Display toggles
  showGrid: false,
  showTilePreview: false,

  // Animation playback
  isPlaying: false,
  playTimeout: null,

  // AI state
  modelLoaded: false,
  availableLoras: [],
  _activeLoadId: null,
  _pendingLoadTimeout: null,
  _activeGenId: null,
  _batchRemaining: 0,
  _batchParams: null,

  // Progress
  _lastProgressUpdate: 0,
  _pendingProgress: null,
  _indeterminateTimer: null,
  _indeterminateFrame: 0,
  _progressThrottleTimer: null,

  // Pan
  isPanning: false,
  panStartX: 0,
  panStartY: 0,
  panScrollX: 0,
  panScrollY: 0,

  // Auto-save
  autosaveTimer: null,

  // Menus
  activeMenu: null,
  dockDropdownOpen: false,
  wizardChoice: null,

  // Stderr bridge
  _stderrBuffer: '',
  _stderrFlushTimer: null,
};

// ── Canvas element references (const — set once at init) ──
export const canvas = document.getElementById('pixel-canvas');
export const ctx = canvas.getContext('2d');
export const overlayCanvas = document.getElementById('overlay-canvas');
export const overlayCtx = overlayCanvas.getContext('2d');
export const previewCanvas = document.getElementById('preview-canvas');
export const previewCtx = previewCanvas.getContext('2d');
export const selectionCanvas = document.getElementById('selection-canvas');
export const selectionCtx = selectionCanvas.getContext('2d');

// ── Constants ──
export const MAX_HISTORY = 50;
export const MAX_RECENT = 12;
export const BLEND_MODES = ['normal', 'multiply', 'screen', 'overlay', 'add', 'lighten', 'darken'];
export const AUTOSAVE_KEY = 'pixeliate-autosave';
export const AUTOSAVE_INTERVAL = 30000;

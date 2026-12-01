// ════════════════════════════════════════════════════════════
// Pixeliate — Lucide-style SVG icon system
// All icons are 24×24 stroke icons rendered at 18px in the UI.
// Usage: import { ICONS } from './icons.js'
//        el.innerHTML = ICONS.pencil
// ════════════════════════════════════════════════════════════

const S = (paths) => `<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${paths}</svg>`;

export const ICONS = {
  // ── Drawing tools ──
  pencil:      S('<path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/>'),
  eraser:      S('<path d="m7 21-4.3-4.3c-1-1-1-2.5 0-3.4l9.6-9.6c1-1 2.5-1 3.4 0l5.6 5.6c1 1 1 2.5 0 3.4L13 21"/><path d="M22 21H7"/><path d="m5 11 9 9"/>'),
  fill:        S('<path d="m19 11-8-8-8.6 8.6a2 2 0 0 0 0 2.8l5.2 5.2c.8.8 2 .8 2.8 0L19 11Z"/><path d="m5 2 5 5"/><path d="M2 13h15"/><path d="M22 20a2 2 0 1 1-4 0c0-1.6 1.7-2.4 2-4 .3 1.6 2 2.4 2 4Z"/>'),
  eyedropper:  S('<path d="m2 22 1-1h3l9-9"/><path d="M3 21v-3l9-9"/><path d="m15 6 3.4-3.4a2.1 2.1 0 1 1 3 3L18 9l.4.4a2.1 2.1 0 1 1-3 3l-3.8-3.8a2.1 2.1 0 1 1 3-3l.4.4Z"/>'),
  line:        S('<line x1="5" y1="19" x2="19" y2="5"/>'),
  rect:        S('<rect width="14" height="14" x="4" y="4" rx="0"/>'),
  ellipse:     S('<ellipse cx="12" cy="12" rx="9" ry="9"/>'),

  // ── Selection tools ──
  rectSelect:  S('<rect width="14" height="14" x="3" y="3" rx="0" stroke-dasharray="4 2"/>'),
  lasso:       S('<path d="M7 22a5 5 0 0 1-2-4"/><path d="m3.3 14A6.8 6.8 0 0 1 2 10c0-4.4 4.5-8 10-8s10 3.6 10 8-4.5 8-10 8a12 12 0 0 1-5-1"/>'),
  magicWand:   S('<path d="m15 4 5 5"/><path d="M3 21l9-9"/><path d="M16 8l4-4"/><path d="M9 3l1.5 1.5L12 3l-1.5 1.5L12 6l-1.5-1.5L9 6l1.5-1.5L9 3Z"/><path d="M19 13l.7.7L20.4 13l.7.7-.7.7.7.7-.7.7-.7-.7-.7.7-.7-.7.7-.7-.7-.7.7-.7Z"/>'),
  inpaint:     S('<path d="M12 22c5-3 9-7 9-12a5 5 0 0 0-9-3 5 5 0 0 0-9 3c0 5 4 9 9 12Z"/><path d="M8 12h4"/><path d="M12 8v8"/>'),

  // ── Transform ──
  flipH:       S('<path d="M12 3v18"/><path d="M4 8l3-3 3 3"/><path d="M20 8l-3-3-3 3"/><rect width="16" height="14" x="4" y="5" rx="1"/>'),
  flipV:       S('<path d="M3 12h18"/><path d="M8 4l-3 3 3 3"/><path d="M8 20l-3-3 3-3"/>'),
  rotate:      S('<path d="M3 2v6h6"/><path d="M3 13a9 9 0 1 0 9-9"/>'),
  shift:       S('<polyline points="5 9 2 12 5 15"/><polyline points="9 5 12 2 15 5"/><polyline points="15 19 12 22 9 19"/><polyline points="19 9 22 12 19 15"/><line x1="2" y1="12" x2="22" y2="12"/><line x1="12" y1="2" x2="12" y2="22"/>'),
  symmetry:    S('<line x1="12" y1="3" x2="12" y2="21"/><path d="M5 8l3-3 3 3"/><path d="M19 8l-3-3-3 3"/>'),

  // ── Edit / Effects ──
  colorReplace:S('<path d="M19 11h2m-1-1v2"/><path d="M15 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z"/><path d="M5 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z"/><path d="M9 12h6"/>'),
  outline:     S('<rect x="3" y="3" width="18" height="18" rx="0"/><rect x="7" y="7" width="10" height="10" fill="currentColor" opacity="0.3"/>'),
  dither:      S('<circle cx="6" cy="6" r="1.5" fill="currentColor"/><circle cx="12" cy="6" r="1.5" fill="currentColor"/><circle cx="18" cy="6" r="1.5" fill="currentColor"/><circle cx="6" cy="12" r="1.5" fill="currentColor"/><circle cx="18" cy="12" r="1.5" fill="currentColor"/><circle cx="6" cy="18" r="1.5" fill="currentColor"/><circle cx="12" cy="18" r="1.5" fill="currentColor"/><circle cx="18" cy="18" r="1.5" fill="currentColor"/>'),
  clear:       S('<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>'),
  moreHoriz:   S('<circle cx="5" cy="12" r="1.2" fill="currentColor"/><circle cx="12" cy="12" r="1.2" fill="currentColor"/><circle cx="19" cy="12" r="1.2" fill="currentColor"/>'),

  // ── File / Project ──
  undo:        S('<path d="M3 7v6h6"/><path d="M21 17a9 9 0 0 0-9-9 9 9 0 0 0-6 2.3L3 13"/>'),
  redo:        S('<path d="M21 7v6h-6"/><path d="M3 17a9 9 0 0 1 9-9 9 9 0 0 1 6 2.3L21 13"/>'),
  newFile:     S('<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/>'),
  openFile:    S('<path d="M4 22h14a2 2 0 0 0 2-2V7l-5-5H6a2 2 0 0 0-2 2v4"/><polyline points="8 13 4 17 8 21"/>'),
  saveFile:    S('<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><polyline points="17 21 17 13 7 13 7 21"/><polyline points="7 3 7 8 15 8"/>'),
  import:      S('<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>'),
  export:      S('<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/>'),

  // ── Export types ──
  png:         S('<path d="M21 8v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2Z"/><circle cx="9" cy="10" r="1.5" fill="currentColor"/><path d="m21 16-5-5L5 18"/>'),
  gif:         S('<rect x="2" y="4" width="20" height="16" rx="2"/><path d="M7 8v8"/><path d="M11 8v8"/><path d="M11 12h3"/><path d="M15 8v8"/><circle cx="17" cy="12" r="1.5"/>'),
  spritesheet: S('<rect x="3" y="3" width="18" height="18" rx="1"/><path d="M9 3v18"/><path d="M15 3v18"/><path d="M3 9h18"/><path d="M3 15h18"/>'),

  // ── View ──
  grid:        S('<rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/>'),
  zoomIn:      S('<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/><line x1="11" y1="8" x2="11" y2="14"/><line x1="8" y1="11" x2="14" y2="11"/>'),
  zoomOut:     S('<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/><line x1="8" y1="11" x2="14" y2="11"/>'),
  zoomFit:     S('<polyline points="4 14 4 20 10 20"/><polyline points="20 10 20 4 14 4"/><line x1="14" y1="10" x2="21" y2="3"/><line x1="3" y1="21" x2="10" y2="14"/>'),
  onionSkin:   S('<rect x="3" y="6" width="14" height="14" rx="1" opacity="0.4"/><rect x="7" y="4" width="14" height="14" rx="1"/>'),

  // ── Layers ──
  layers:      S('<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>'),
  addLayer:    S('<path d="M12 2v20"/><path d="M2 7l10-5 10 5"/><path d="M2 12l10 5 10-5"/><path d="M2 17l10 5 10-5"/>'),
  duplicate:   S('<rect x="8" y="8" width="12" height="12" rx="1"/><path d="M4 16V4a2 2 0 0 1 2-2h10"/>'),
  mergeDown:   S('<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 12 12 17 22 12"/><polyline points="12 17 12 22"/>'),
  layerUp:     S('<polyline points="18 15 12 9 6 15"/>'),
  layerDown:   S('<polyline points="6 9 12 15 18 9"/>'),

  // ── AI ──
  sparkles:    S('<path d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2L12 3Z"/><path d="M5 3v4"/><path d="M19 17v4"/><path d="M3 5h4"/><path d="M17 19h4"/>'),
  wandAI:      S('<path d="m15 4 5 5"/><path d="M3 21l9-9"/><path d="M18 8l2-2"/><path d="M9 2l.7 2.3L12 5l-2.3.7L9 8l-.7-2.3L6 5l2.3-.7L9 2Z"/>'),
  removeBg:    S('<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 3l18 18"/><circle cx="10" cy="10" r="2" fill="currentColor" opacity="0.3"/>'),
  upscale:     S('<circle cx="11" cy="11" r="8"/><path d="m21 21-4.35-4.35"/><path d="M8 11h6"/><path d="M11 8v6"/>'),
  brain:       S('<path d="M9.5 2A2.5 2.5 0 0 1 12 4.5v15a2.5 2.5 0 0 1-4.96.44 2.5 2.5 0 0 1-2.96-3.08 3 3 0 0 1-.34-5.58 2.5 2.5 0 0 1 1.32-4.24 2.5 2.5 0 0 1 1.98-3A2.5 2.5 0 0 1 9.5 2Z"/><path d="M14.5 2A2.5 2.5 0 0 0 12 4.5v15a2.5 2.5 0 0 0 4.96.44 2.5 2.5 0 0 0 2.96-3.08 3 3 0 0 0 .34-5.58 2.5 2.5 0 0 0-1.32-4.24 2.5 2.5 0 0 0-1.98-3A2.5 2.5 0 0 0 14.5 2Z"/>'),
  chat:        S('<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>'),
  close:       S('<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>'),
  package:     S('<path d="m7.5 4.27 9 5.15"/><path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/>'),
  settings:    S('<path d="M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z"/>'),

  // ── Timeline / Animation ──
  play:        S('<polygon points="5 3 19 12 5 21 5 3" fill="currentColor"/>'),
  pause:       S('<rect x="6" y="4" width="4" height="16" fill="currentColor"/><rect x="14" y="4" width="4" height="16" fill="currentColor"/>'),
  addFrame:    S('<rect x="3" y="6" width="18" height="14" rx="1"/><path d="M12 10v6"/><path d="M9 13h6"/>'),
  duplicateFrame: S('<rect x="8" y="6" width="12" height="14" rx="1"/><path d="M4 14V4a2 2 0 0 1 2-2h10"/>'),
  deleteFrame: S('<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/>'),
  frameLeft:   S('<polyline points="15 18 9 12 15 6"/>'),
  frameRight:  S('<polyline points="9 18 15 12 9 6"/>'),
  tag:         S('<path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z"/><line x1="7" y1="7" x2="7.01" y2="7"/>'),

  // ── Misc ──
  palette:     S('<circle cx="13.5" cy="6.5" r="1.5" fill="currentColor"/><circle cx="17.5" cy="10.5" r="1.5" fill="currentColor"/><circle cx="8.5" cy="7.5" r="1.5" fill="currentColor"/><circle cx="6.5" cy="12.5" r="1.5" fill="currentColor"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.926 0 1.648-.746 1.648-1.688 0-.437-.18-.835-.437-1.125-.29-.289-.438-.652-.438-1.125a1.64 1.64 0 0 1 1.668-1.668h1.996c3.051 0 5.555-2.503 5.555-5.554C21.965 6.012 17.5 2 12 2z"/>'),
  palettePlus: S('<path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.9 0 1.6-.7 1.6-1.6 0-.4-.2-.8-.4-1.1-.3-.3-.4-.6-.4-1.1a1.6 1.6 0 0 1 1.6-1.6h2c3 0 5.6-2.5 5.6-5.6C22 6 17.5 2 12 2Z"/><path d="M9 3v4M7 5h4"/>'),
  paletteDown: S('<path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.9 0 1.6-.7 1.6-1.6 0-.4-.2-.8-.4-1.1-.3-.3-.4-.6-.4-1.1a1.6 1.6 0 0 1 1.6-1.6h2c3 0 5.6-2.5 5.6-5.6C22 6 17.5 2 12 2Z"/><path d="M9 5l3 3 3-3"/>'),
  chevronDown: S('<polyline points="6 9 12 15 18 9"/>'),
  chevronRight:S('<polyline points="9 18 15 12 9 6"/>'),
  menu:        S('<line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="18" x2="21" y2="18"/>'),
  more:        S('<circle cx="5" cy="12" r="1" fill="currentColor"/><circle cx="12" cy="12" r="1" fill="currentColor"/><circle cx="19" cy="12" r="1" fill="currentColor"/>'),
  resize:      S('<path d="M3 3h18v18H3z" stroke-dasharray="4 2"/><path d="M8 8h8v8H8z"/>'),
  refresh:     S('<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M3 21v-5h5"/>'),
  keyboard:    S('<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M8 14h.01M12 14h.01M16 14h.01"/>'),
  help:        S('<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><line x1="12" y1="17" x2="12.01" y2="17"/>'),
  cube:        S('<path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/>'),
  edit:        S('<path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/>'),
  image:       S('<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-5-5L5 21"/>'),
  selectAll:   S('<rect x="3" y="3" width="18" height="18" rx="0" stroke-dasharray="4 2"/>'),
  scissors:    S('<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><line x1="20" y1="4" x2="8.12" y2="15.88"/><line x1="14.47" y1="14.48" x2="20" y2="20"/><line x1="8.12" y1="8.12" x2="12" y2="12"/>'),
  copy:        S('<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>'),
  clipboard:   S('<rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/>'),
  eye:         S('<path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/>'),
  chevronUp:   S('<polyline points="18 15 12 9 6 15"/>'),
  // Selection action icons
  deselect:    S('<rect x="3" y="3" width="18" height="18" rx="0" stroke-dasharray="4 2" opacity="0.4"/><line x1="3" y1="3" x2="21" y2="21"/>'),
  invert:      S('<rect x="3" y="3" width="18" height="18" rx="0" stroke-dasharray="4 2"/><path d="M9 9h6v6H9z" fill="currentColor" opacity="0.4"/>'),
  grow:        S('<rect x="3" y="3" width="18" height="18" rx="0" stroke-dasharray="4 2"/><path d="M3 9h18M3 15h18M9 3v18M15 3v18" stroke="currentColor" stroke-width="1.5"/>'),
  shrink:      S('<rect x="5" y="5" width="14" height="14" rx="0" stroke-dasharray="4 2"/><path d="M8 8h8v8H8z" fill="currentColor" opacity="0.3"/>'),
  feather:     S('<rect x="2" y="2" width="20" height="20" rx="0" stroke-dasharray="4 2"/><path d="M2 2l20 20" stroke="currentColor" stroke-width="1" opacity="0.5"/>'),
};

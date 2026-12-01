/**
 * color-picker.js — HSV color picker, hex input, palette swatches, recent colors.
 */

import { S, MAX_RECENT } from './state.js';

const PALETTE = [
  '#000000', '#1d2b53', '#7e2553', '#008751',
  '#ab5236', '#5f574f', '#c2c3c7', '#fff1e8',
  '#ff004d', '#ffa300', '#ffec27', '#00e436',
  '#29adff', '#83769c', '#ff77a8', '#ffccaa',
  '#ff00ff', '#00ffff', '#ffff00', '#ff0000',
  '#00ff00', '#0000ff', '#ffffff', '#808080',
];

// ── Color conversion utilities ──

export function hsvToRgb(h, s, v) {
  const c = v * s;
  const hp = h / 60;
  const x = c * (1 - Math.abs(hp % 2 - 1));
  let r = 0, g = 0, b = 0;
  if (hp >= 0 && hp < 1) { r = c; g = x; b = 0; }
  else if (hp < 2) { r = x; g = c; b = 0; }
  else if (hp < 3) { r = 0; g = c; b = x; }
  else if (hp < 4) { r = 0; g = x; b = c; }
  else if (hp < 5) { r = x; g = 0; b = c; }
  else { r = c; g = 0; b = x; }
  const m = v - c;
  return {
    r: Math.round((r + m) * 255),
    g: Math.round((g + m) * 255),
    b: Math.round((b + m) * 255),
    a: 255,
  };
}

export function rgbToHsv(r, g, b) {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const d = max - min;
  let h = 0;
  if (d > 0) {
    if (max === r) h = ((g - b) / d) % 6;
    else if (max === g) h = (b - r) / d + 2;
    else h = (r - g) / d + 4;
    h *= 60;
    if (h < 0) h += 360;
  }
  const s = max > 0 ? d / max : 0;
  return { h, s, v: max };
}

export function rgbToHex(r, g, b) {
  return '#' + [r, g, b].map(v => v.toString(16).padStart(2, '0')).join('').toUpperCase();
}

export function hexToRgb(hex) {
  hex = hex.replace('#', '');
  if (hex.length === 3) hex = hex.split('').map(c => c + c).join('');
  return {
    r: parseInt(hex.slice(0, 2), 16),
    g: parseInt(hex.slice(2, 4), 16),
    b: parseInt(hex.slice(4, 6), 16),
    a: 255,
  };
}

// ── SV canvas ──

const svCanvas = document.getElementById('sv-canvas');
const svCtx = svCanvas.getContext('2d');
const hueSlider = document.getElementById('hue-slider');

function drawSvCanvas() {
  const w = svCanvas.width;
  const h = svCanvas.height;
  const baseRgb = hsvToRgb(S.currentHue, 1, 1);
  svCtx.fillStyle = `rgb(${baseRgb.r},${baseRgb.g},${baseRgb.b})`;
  svCtx.fillRect(0, 0, w, h);
  const gradH = svCtx.createLinearGradient(0, 0, w, 0);
  gradH.addColorStop(0, 'rgba(255,255,255,1)');
  gradH.addColorStop(1, 'rgba(255,255,255,0)');
  svCtx.fillStyle = gradH;
  svCtx.fillRect(0, 0, w, h);
  const gradV = svCtx.createLinearGradient(0, 0, 0, h);
  gradV.addColorStop(0, 'rgba(0,0,0,0)');
  gradV.addColorStop(1, 'rgba(0,0,0,1)');
  svCtx.fillStyle = gradV;
  svCtx.fillRect(0, 0, w, h);
  const cx = Math.round(S.currentSat * w);
  const cy = Math.round((1 - S.currentVal) * h);
  svCtx.strokeStyle = '#fff';
  svCtx.lineWidth = 2;
  svCtx.beginPath();
  svCtx.arc(cx, cy, 6, 0, Math.PI * 2);
  svCtx.stroke();
  svCtx.strokeStyle = '#000';
  svCtx.lineWidth = 1;
  svCtx.beginPath();
  svCtx.arc(cx, cy, 5, 0, Math.PI * 2);
  svCtx.stroke();
}

export function updateColorFromHsv() {
  S.currentColor = hsvToRgb(S.currentHue, S.currentSat, S.currentVal);
  const hex = rgbToHex(S.currentColor.r, S.currentColor.g, S.currentColor.b);
  const hexInput = document.getElementById('hex-input');
  if (hexInput) hexInput.value = hex;
  const preview = document.getElementById('color-preview');
  if (preview) preview.style.background = hex;
  const native = document.getElementById('color-picker-native');
  if (native) native.value = hex.toLowerCase();
  document.querySelectorAll('.color-swatch').forEach(s => s.classList.remove('selected'));
}

export function setColorFromRgb(r, g, b) {
  const hsv = rgbToHsv(r, g, b);
  S.currentHue = hsv.h;
  S.currentSat = hsv.s;
  S.currentVal = hsv.v;
  hueSlider.value = Math.round(S.currentHue);
  drawSvCanvas();
  updateColorFromHsv();
}

export function setColorFromHex(hex) {
  const rgb = hexToRgb(hex);
  setColorFromRgb(rgb.r, rgb.g, rgb.b);
}

export function addRecentColor(hex) {
  S.recentColors = S.recentColors.filter(c => c !== hex);
  S.recentColors.unshift(hex);
  if (S.recentColors.length > MAX_RECENT) S.recentColors.pop();
  renderRecentColors();
}

function renderRecentColors() {
  const el = document.getElementById('recent-colors');
  if (!el) return;
  el.innerHTML = '';
  S.recentColors.forEach(hex => {
    const sw = document.createElement('div');
    sw.className = 'recent-swatch';
    sw.style.background = hex;
    sw.title = hex;
    sw.addEventListener('click', () => setColorFromHex(hex));
    el.appendChild(sw);
  });
}

// ── Palette ──

export function buildPalette() {
  const grid = document.getElementById('color-grid');
  grid.innerHTML = '';
  PALETTE.forEach((hex) => {
    const swatch = document.createElement('div');
    swatch.className = 'color-swatch';
    swatch.style.background = hex;
    swatch.title = hex;
    swatch.addEventListener('click', () => {
      setColorFromHex(hex);
      addRecentColor(hex);
    });
    grid.appendChild(swatch);
  });
}

// ── Event listeners ──

let svDragging = false;

export function setupColorPickerListeners() {
  svCanvas.addEventListener('mousedown', (e) => {
    svDragging = true;
    pickSv(e);
  });
  svCanvas.addEventListener('mousemove', (e) => {
    if (svDragging) pickSv(e);
  });
  document.addEventListener('mouseup', () => { svDragging = false; });

  hueSlider.addEventListener('input', (e) => {
    S.currentHue = parseInt(e.target.value);
    drawSvCanvas();
    updateColorFromHsv();
  });

  document.getElementById('hex-input').addEventListener('change', (e) => {
    let hex = e.target.value.trim();
    if (!hex.startsWith('#')) hex = '#' + hex;
    if (/^#[0-9a-fA-F]{6}$/.test(hex)) {
      setColorFromHex(hex);
    } else {
      e.target.value = rgbToHex(S.currentColor.r, S.currentColor.g, S.currentColor.b);
    }
  });

  document.getElementById('color-picker-native').addEventListener('input', (e) => {
    setColorFromHex(e.target.value);
  });
}

function pickSv(e) {
  const rect = svCanvas.getBoundingClientRect();
  const x = Math.max(0, Math.min(rect.width, e.clientX - rect.left));
  const y = Math.max(0, Math.min(rect.height, e.clientY - rect.top));
  S.currentSat = x / rect.width;
  S.currentVal = 1 - y / rect.height;
  drawSvCanvas();
  updateColorFromHsv();
}

// Initialize the SV canvas display
drawSvCanvas();

// ─────────────────────────────────────────────────────────────
// Pixeliate browser mock harness (DEV ONLY)
//
// Interposes window.__TAURI_INTERNALS__ so the real frontend runs in a
// plain browser (Vite dev server) with NO Tauri binary, NO sidecar, NO
// GPU. Generation is mocked with canned results derived from the
// validated Krea-2 sprite pipeline outputs.
//
// Load order: index.html imports this BEFORE src/main.js.
// It is inert inside real Tauri (only installs if internals absent).
//
// Persona gates (see docs/implementation-plans/PIXELIATE-PERSONAS.md):
//   window.__UXTEST__ = { persona: 'axelle' | 'lena' | 'marco' }
// ─────────────────────────────────────────────────────────────

(() => {
  if (window.__TAURI_INTERNALS__) return; // real Tauri — do nothing

  const log = (...a) => console.log('%c[mock]', 'color:#8b5cf6', ...a);

  // ── Event bus (mirrors Tauri event plugin) ─────────────────
  const listeners = new Map();   // event -> Map(id -> handler)
  const callbacks = new Map();   // id -> handler
  let cbSeq = 1;
  let listenSeq = 1;

  function emit(event, payload) {
    const set = listeners.get(event);
    if (!set) return;
    for (const h of set.values()) h({ event, payload, id: listenSeq });
  }

  // ── REAL pipeline assets (autopilot bake-off, 2026-09-16) ──
  // lane_B_knight: deterministic LPC lane, 7 actions x 5 orientations,
  // 64x64 RGBA frames — produced by the real pipeline (not diffusion
  // art direction, but the REAL artifact format the app must handle).
  // Served by Vite via /public_assets/* junction.
  const ASSET_BASE = '/public_assets/lane_B_knight';
  const assetCache = new Map();

  async function loadFramePng(action, orient, idx, size = 64) {
    const key = `${action}_${orient}_f${idx}`;
    if (assetCache.has(key)) return assetCache.get(key);
    const url = `${ASSET_BASE}/${key}.png`;
    const resp = await fetch(url);
    if (!resp.ok) throw new Error(`asset missing: ${url} (${resp.status})`);
    const blob = await resp.blob();
    const bmp = await createImageBitmap(blob);
    const c = new OffscreenCanvas(size, size);
    const ctx = c.getContext('2d');
    ctx.drawImage(bmp, 0, 0, size, size);
    const data = ctx.getImageData(0, 0, size, size).data;
    const arr = Array.from(data);
    assetCache.set(key, arr);
    return arr;
  }

  async function loadSheetPanel(size = 64) {
    // The style sheet's first 64px panel as the "generated character"
    const key = '__sheet_panel0';
    if (assetCache.has(key)) return assetCache.get(key);
    const resp = await fetch(`${ASSET_BASE}/walk_style_sheet.png`);
    if (!resp.ok) throw new Error(`style sheet missing (${resp.status})`);
    const blob = await resp.blob();
    const bmp = await createImageBitmap(blob);
    const c = new OffscreenCanvas(size, size);
    const ctx = c.getContext('2d');
    ctx.imageSmoothingEnabled = false;
    // sheet is 1024x832, 4x4 grid of ~256x208 panels; take panel (0,1) =
    // row 1 col 0 (a walking pose, more interesting than row 0 turnaround)
    const pw = bmp.width / 4, ph = bmp.height / 4;
    ctx.drawImage(bmp, 0, ph, pw, ph, 0, 0, size, size);
    const data = ctx.getImageData(0, 0, size, size).data;
    const arr = Array.from(data);
    assetCache.set(key, arr);
    return arr;
  }

  // Action + orientation mapping for generate_animation
  const ANIM_ASSETS = {
    walk:  { action: 'walk',  frames: 9 },
    run:   { action: 'run',   frames: 8 },
    attack:{ action: 'slash', frames: 6 },
    idle:  { action: 'idle',  frames: 2 },
    jump:  { action: 'hurt',  frames: 6 },  // closest to jump
  };

  // ── Canned sprite pixels (fallback when assets unavailable) ──
  // Simple deterministic pixel generator: a 64x64 knight-ish blob
  // with 16 colors. Stands in for the real Krea output so the UI
  // flow (layers, timeline, export) can be judged without a GPU.
  function synthPixels(w, h, seed, variant = 0) {
    const px = new Array(w * h * 4).fill(0);
    // 16-color palette (RGBA) derived from seed
    const base = (seed >>> 0) % 360;
    const cols = [];
    for (let i = 0; i < 16; i++) {
      const l = 0.18 + (i / 15) * 0.72;
      const s2 = 0.55 - Math.abs(i - 8) * 0.04;
      const c = hslToRgb((base + i * 18 + variant * 40) % 360 / 360, s2, l);
      cols.push(c);
    }
    // Character silhouette: head+body+legs, bottom-anchored
    const cx = w / 2, cy = h * 0.46;
    const headR = w * 0.16, bodyW = w * 0.30, bodyH = h * 0.38;
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const idx = (y * w + x) * 4;
        const v = (x * 7 + y * 13 + seed) % 16; // texture
        let c = null;
        // head (circle)
        if ((x - cx) ** 2 + (y - cy + h * 0.18) ** 2 < headR ** 2) c = cols[v % 5];
        // body (rounded rect)
        else if (y > cy && y < cy + bodyH && Math.abs(x - cx) < bodyW / 2) c = cols[5 + (v % 5)];
        // legs
        else if (y >= cy + bodyH && y < h && Math.abs(x - cx) < bodyW / 2.6) c = cols[10 + (v % 6)];
        if (c) { px[idx] = c[0]; px[idx + 1] = c[1]; px[idx + 2] = c[2]; px[idx + 3] = 255; }
      }
    }
    return Array.from(px, v => v); // plain array like Rust sends
  }

  function hslToRgb(h, s, l) {
    const f = n => {
      const k = (n + h * 12) % 12;
      const a = s * Math.min(l, 1 - l);
      return Math.round(255 * (l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1))));
    };
    return [f(0), f(8), f(4)];
  }

  // Walk frames: 4 frames with legs alternating (W-T-W-T-ish)
  function synthWalkFrames(w, h, seed) {
    const frames = [];
    for (let f = 0; f < 4; f++) {
      const px = synthPixels(w, h, seed, f);
      // Shift leg pixels to fake stride: swap left/right leg columns
      // based on frame parity for a crude pendulum.
      const half = Math.floor(w / 2);
      for (let y = Math.floor(h * 0.72); y < h; y++) {
        for (let x = 0; x < w; x++) {
          const idx = (y * w + x) * 4;
          const srcX = f % 2 === 0 ? x : (x < half ? x + Math.floor(w * 0.06) : x - Math.floor(w * 0.06));
          const sIdx = (y * w + Math.min(w - 1, Math.max(0, srcX))) * 4;
          px[idx] = px[sIdx]; px[idx + 1] = px[sIdx + 1]; px[idx + 2] = px[sIdx + 2]; px[idx + 3] = px[sIdx + 3];
        }
        // draw transparent gap between legs per frame phase
      }
      frames.push({ pixels: px, width: w, height: h, seed: seed + f });
    }
    return frames;
  }

  // ── Command implementations ─────────────────────────────────
  const LATENCY = {
    gen: 1800,   // ms — feels like a fast local GPU
    anim: 3200,  // ms — walk pack
  };

  let reqSeq = 1;

  // ── Pipeline mock (Creature tab) ───────────────────────────
  // The real pipeline runs one Python process per job, started by Rust
  // (invoke("pipeline_start")) and streamed back as "pipeline_event".
  // Here everything is synthetic: no Python, no Krea, no GPU.
  const MOCK_DIRS = ['S', 'SE', 'E', 'NE', 'N', 'NW', 'W', 'SW'];
  const MOCK_JOB_DIR = 'C:\\mock\\pixeliate_jobs\\blob_demo';
  const MOCK_OUTPUTS = [{
    name: 'blob acide (demo)',
    path: MOCK_JOB_DIR,
    clips: [
      { clip: 'idle', dirs: MOCK_DIRS, frames: 16 },
      { clip: 'hop', dirs: MOCK_DIRS, frames: 16 },
    ],
  }];
  const MOCK_SPECIES = ['slime', 'nuage', 'champignon', 'fantome', 'rat', 'chat', 'dragon'];
  const MOCK_ELEMENTS = ['feu', 'eclair', 'eau', 'glace', 'plante', 'roche', 'air', 'lumiere', 'tenebres', 'acide'];

  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  const mockPngCache = new Map();

  function encodePngBase64(canvas) {
    return canvas.convertToBlob({ type: 'image/png' })
      .then(blob => blob.arrayBuffer())
      .then(buf => {
        const bytes = new Uint8Array(buf);
        let bin = '';
        const CHUNK = 0x8000;
        for (let i = 0; i < bytes.length; i += CHUNK) {
          bin += String.fromCharCode.apply(null, bytes.subarray(i, i + CHUNK));
        }
        return btoa(bin);
      });
  }

  // A blob-ish silhouette, animated by the frame index.
  function mockFrameCanvas(dir, idx, size) {
    const c = new OffscreenCanvas(size, size);
    const g = c.getContext('2d');
    g.clearRect(0, 0, size, size);
    const hue = (MOCK_DIRS.indexOf(dir) * 45 + 200) % 360;
    const cx = size / 2;
    const cy = size * 0.55;
    const r = size * (0.28 + 0.05 * Math.sin(idx / 2));
    const squash = 1 - 0.18 * Math.sin(idx * Math.PI / 8);
    g.fillStyle = `hsl(${hue} 70% 55%)`;
    g.beginPath();
    g.ellipse(cx, cy, r, r * squash, 0, 0, Math.PI * 2);
    g.fill();
    g.fillStyle = '#101018';
    g.fillRect(Math.round(cx - r * 0.45), Math.round(cy - r * 0.25), 2, 2);
    g.fillRect(Math.round(cx + r * 0.2), Math.round(cy - r * 0.25), 2, 2);
    return c;
  }

  async function mockFrameB64(dir, idx, size = 128) {
    const key = `${dir}_${idx}_${size}`;
    if (mockPngCache.has(key)) return mockPngCache.get(key);
    const b64 = await encodePngBase64(mockFrameCanvas(dir, idx, size));
    mockPngCache.set(key, b64);
    return b64;
  }

  // Grey front view of the body — the "shadow" of the guide.
  async function mockGuideB64(size = 512) {
    const key = `guide_${size}`;
    if (mockPngCache.has(key)) return mockPngCache.get(key);
    const c = new OffscreenCanvas(size, size);
    const g = c.getContext('2d');
    g.fillStyle = '#242430';
    g.fillRect(0, 0, size, size);
    g.fillStyle = '#9c9cac';
    const cx = size / 2;
    g.beginPath();
    g.ellipse(cx, size * 0.62, size * 0.26, size * 0.22, 0, 0, Math.PI * 2);
    g.fill();
    g.beginPath();
    g.arc(cx, size * 0.34, size * 0.14, 0, Math.PI * 2);
    g.fill();
    g.fillStyle = '#3a3a48';
    g.fillRect(Math.round(cx - size * 0.08), Math.round(size * 0.31), 3, 3);
    g.fillRect(Math.round(cx + size * 0.04), Math.round(size * 0.31), 3, 3);
    const b64 = await encodePngBase64(c);
    mockPngCache.set(key, b64);
    return b64;
  }

  async function mockRunPipelineJob(job, params, jobId) {
    const progress = (pct, message, stage) =>
      emit('pipeline_event', { type: 'progress', job_id: jobId, stage, pct, message });
    const done = (payload) =>
      emit('pipeline_event', { type: 'result', job_id: jobId, status: 'ok', ...payload });
    const fail = (message) =>
      emit('pipeline_event', { type: 'result', job_id: jobId, status: 'error', message });

    try {
      if (job === 'interpret') {
        progress(30, 'Interprétation locale', 'interpreter');
        await sleep(200);
        const text = String(params.text || '').toLowerCase();
        const element = MOCK_ELEMENTS.find(e => text.includes(e)) || 'none';
        const species = MOCK_SPECIES.find(s => text.includes(s)) || 'slime';
        done({
          kind: 'monstre',
          species,
          element,
          raw: `monstre|${species}|${element}`,
          engine: 'rules',
          ms: 12,
          species_info: { class: 'blob', status: 'archetype', base: 'slime' },
        });
      } else if (job === 'guide') {
        progress(40, 'Lecture du mannequin', 'guide');
        await sleep(180);
        done({
          guide_png_b64: await mockGuideB64(512),
          status_text: 'Corps : bouboule generique (animable : idle + bonds)',
          runnable_chain: 'blob',
          body: 'blob_base',
        });
      } else if (job === 'list_outputs') {
        progress(20, 'Lecture des sorties', 'outputs');
        await sleep(120);
        done({ outputs: MOCK_OUTPUTS });
      } else if (job === 'load_sprites') {
        progress(10, 'Lecture des PNG', 'sprites');
        await sleep(200);
        const directions = [];
        for (const dir of MOCK_DIRS) {
          const frames = [];
          for (let i = 0; i < 16; i++) frames.push(await mockFrameB64(dir, i, 128));
          directions.push({ dir, frames });
        }
        progress(100, 'Frames prêtes', 'sprites');
        done({ width: 128, height: 128, directions });
      } else if (job === 'blob_monster') {
        // Synthetic stand-in for the 7 Krea2 paintings — no model, no GPU.
        for (let i = 1; i <= 7; i++) {
          progress(Math.round((i / 7) * 100), `Krea2 : vue ${i}/7 (mock)`, 'krea');
          await sleep(120);
        }
        done({
          out_dir: MOCK_JOB_DIR,
          clips: [
            { clip: 'idle', path: `${MOCK_JOB_DIR}\\idle\\sprites` },
            { clip: 'hop', path: `${MOCK_JOB_DIR}\\hop\\sprites` },
          ],
        });
      } else {
        fail(`Job inconnu : ${job}`);
      }
    } catch (e) {
      fail(String((e && e.message) || e));
    }
  }

  async function handleInvoke(cmd, args) {
    log('invoke', cmd, args);
    switch (cmd) {
      // ── Boot / config ──────────────────────────────────────
      case 'check_setup': return false;
      case 'get_config': return {
        models_dir: 'C:\\models', loras_dir: 'C:\\loras',
        comfy_server: 'http://127.0.0.1:8188', cloud_provider: 'fal',
      };
      case 'detect_gpu': return { status: 'ok', vendor: 'nvidia', name: 'GTX 1660 SUPER', vram_mb: 6144, torch: 'cu124' };
      case 'get_gpu_limit': return { status: 'ok', gpu_limit_pct: 90, min_gpu_pct: 75, max: 95 };
      case 'set_gpu_limit': return {
        status: 'ok',
        gpu_limit_pct: Math.max(0, Math.min(95, Number(args?.pct) || 0)),
        min_gpu_pct: 75,
        message: 'GPU memory limit set (mock)',
      };
      case 'get_sidecar_status': return { status: 'ok', running: true };
      case 'get_api_port': return 7808;
      case 'get_sidecar_stderr': return '';

      // ── Model / LoRA lists ─────────────────────────────────
      case 'native_list_models': return {
        status: 'ok',
        models: [
          { name: 'Krea-2-Turbo-Q3_K_M.gguf', path: 'E:\\ComfyUI\\ComfyUI\\models\\unet\\Krea-2-Turbo-Q3_K_M.gguf', size_mb: 5140, metadata: { name: 'Krea-2 Turbo (Q3_K_M)', base_model: 'krea-2' } },
        ],
      };
      case 'native_list_loras':
      case 'list_loras': return { status: 'ok', loras: ['krea2_charactersheet_full_v1.safetensors'] };
      case 'list_models': return { status: 'ok', models: [{ name: 'Krea-2-Turbo-Q3_K_M.gguf', size_mb: 5140 }] };
      case 'list_loras_full': return { status: 'ok', loras: [{ name: 'krea2_charactersheet_full_v1.safetensors', size_mb: 153 }] };

      // ── Model load (async event) ───────────────────────────
      case 'load_model': {
        const id = 'load-' + (reqSeq++);
        setTimeout(() => emit('load_model_result', {
          request_id: id, ok: true,
          result: { status: 'ok', device: 'cuda:0 (mock)' },
        }), 600);
        return id;
      }

      // ── Generation (async event) ───────────────────────────
      case 'generate_pixel_art': {
        const id = 'gen-' + (reqSeq++);
        const w = args?.width || 64, h = args?.height || 64;
        const seed = args?.seed && args.seed !== -1 ? args.seed : 2024;
        const prompt = (args?.prompt || '').slice(0, 40);
        // progress events
        let step = 0;
        const total = 10;
        const tick = setInterval(() => {
          emit('generate_progress', { step: ++step, total });
          if (step >= total) clearInterval(tick);
        }, LATENCY.gen / (total + 1));
        const pixels = await loadSheetPanel(Math.min(w, 128)).catch(() => synthPixels(w, h, seed));
        setTimeout(() => {
          emit('generate_result', {
            request_id: id, ok: true,
            result: {
              status: 'ok', pixels, width: w, height: h,
              seed, gen_time: (LATENCY.gen / 1000).toFixed(1), gen_resolution: '1024x832',
              quality: args?.quality || 'balanced', steps_used: 10, colors_used: 16,
              prompt, method: 'real-asset (autopilot lane_B_knight sheet)',
            },
          });
        }, LATENCY.gen);
        return id;
      }

      // ── Refine from canvas (Janette: draft → accuracy) ─────
      // No backend command exists yet — the button is disabled in the UI.
      // The mock answers the same clear message instead of faking a result.
      case 'refine_drawing': {
        const id = 'ref-' + (reqSeq++);
        setTimeout(() => emit('generate_result', {
          request_id: id, ok: false,
          error: 'Bientot disponible / Coming soon',
          result: { status: 'error', message: 'Bientot disponible / Coming soon' },
        }), 200);
        return id;
      }

      // ── Animation (async event) ────────────────────────────
      // REAL pipeline frames from the autopilot bake-off, chosen by
      // animType. Fall back to synth if assets 404.
      case 'generate_animation': {
        const id = 'anim-' + (reqSeq++);
        const w = args?.width || 64, h = args?.height || 64;
        const seed = args?.animType === 'idle' ? 7 : 2024;
        const animType = args?.animType || 'walk';
        const spec = ANIM_ASSETS[animType] || ANIM_ASSETS.walk;
        let frame = 0;
        const totalF = spec.frames;
        const tick = setInterval(() => {
          emit('animation_progress', { frame: (frame % totalF) + 1, total_frames: totalF, step: 10, total: 10 });
          frame++;
          if (frame > totalF) clearInterval(tick);
        }, LATENCY.anim / (totalF + 1));
        // Pre-fetch real frames (side_right by default)
        let frames = null;
        try {
          const loads = [];
          for (let i = 0; i < totalF; i++) loads.push(loadFramePng(spec.action, 'side_right', i, Math.min(w, 64)));
          const pxs = await Promise.all(loads);
          frames = pxs.map((pixels, i) => ({ pixels, width: w, height: h, seed: seed + i }));
        } catch (e) {
          log('real frames unavailable, falling back to synth:', e.message);
          frames = synthWalkFrames(w, h, seed);
        }
        setTimeout(() => {
          emit('animation_result', {
            request_id: id, ok: true,
            result: {
              status: 'ok', frames, frame_count: frames.length,
              anim_type: animType, seed,
              method: 'real-asset walk pack (autopilot lane_B_knight)', total_gen_time: (LATENCY.anim / 1000).toFixed(1),
              gen_resolution: '1024x832',
              // QA verdicts computed by the pipeline gate (mocked PASS here;
              // real values come from produce_walk QA in the sidecar port)
              qa: { loop: 'PASS', pendulum: 'W-T-W-T', pixels: '64px', colors: '16c' },
            },
          });
        }, LATENCY.anim);
        return id;
      }

      // ── Remove BG / Upscale (sync) ─────────────────────────
      case 'remove_background': {
        const w = args?.width || 64, h = args?.height || 64;
        const src = args?.image_pixels || [];
        const out = Array.from(src);
        for (let i = 3; i < out.length; i += 4) if (out[i] < 10) out[i] = 0;
        return { status: 'ok', pixels: out, width: w, height: h };
      }
      case 'upscale': {
        const s = args?.scale || 2;
        const w = args?.width || 64, h = args?.height || 64;
        const src = args?.image_pixels || [];
        const nw = w * s, nh = h * s;
        const out = new Array(nw * nh * 4).fill(0);
        for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
          const si = (y * w + x) * 4;
          for (let dy = 0; dy < s; dy++) for (let dx = 0; dx < s; dx++) {
            const di = ((y * s + dy) * nw + (x * s + dx)) * 4;
            out[di] = src[si]; out[di+1] = src[si+1]; out[di+2] = src[si+2]; out[di+3] = src[si+3];
          }
        }
        return { status: 'ok', pixels: out, width: nw, height: nh };
      }

      // ── Pipeline jobs (Creature tab) ───────────────────────
      // One job per call; progress then result, like the real Rust side.
      case 'pipeline_start': {
        const job = args?.job || 'unknown';
        const params = args?.params || {};
        const jobId = `job-mock-${reqSeq++}`;
        mockRunPipelineJob(job, params, jobId);
        return jobId;
      }
      case 'pipeline_cancel': {
        const jobId = args?.job_id || args?.jobId || '';
        emit('pipeline_event', { type: 'result', job_id: jobId, status: 'cancelled' });
        return null;
      }
      case 'pipeline_list': return { jobs: [] };

      default:
        log('UNKNOWN COMMAND (returning ok stub):', cmd);
        return { status: 'ok' };
    }
  }

  // ── Install ────────────────────────────────────────────────
  window.__TAURI_INTERNALS__ = {
    invoke: async (cmd, args) => {
      try {
        return await handleInvoke(cmd, args);
      } catch (e) {
        console.error('[mock] handler error', cmd, e);
        throw e;
      }
    },
    transformCallback: (cb) => {
      const id = cbSeq++;
      callbacks.set(id, cb);
      return id;
    },
    unregisterCallback: (id) => { callbacks.delete(id); },
  };

  // Event plugin: listen() calls invoke('plugin:event|listen')
  const nativeInvoke = window.__TAURI_INTERNALS__.invoke;
  window.__TAURI_INTERNALS__.invoke = async (cmd, args) => {
    if (cmd === 'plugin:event|listen') {
      const ev = args.event;
      const handlerId = args.handler;
      if (!listeners.has(ev)) listeners.set(ev, new Map());
      const id = listenSeq++;
      listeners.get(ev).set(id, callbacks.get(handlerId));
      return id;
    }
    if (cmd === 'plugin:event|unlisten') {
      listeners.get(args?.event)?.delete(args?.eventId);
      return null;
    }
    return nativeInvoke(cmd, args);
  };

  // Plugin marker some modules check
  window.__TAURI_EVENT_PLUGIN_INTERNALS__ = {
    unregisterListener: (ev, id) => listeners.get(ev)?.delete(id),
  };

  window.__UXTEST__ = { persona: null, emit, log };
  log('mock harness installed — persona gates ready');
})();

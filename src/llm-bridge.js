/**
 * Pixeliate — LLM Command Bus & AI Assistant
 *
 * Two integration layers:
 * 1. Command Bus: Listens for "llm-command" events from the Rust HTTP API server.
 *    External tools (scripts, VS Code Copilot, Claude) send commands via HTTP.
 *    The command bus dispatches to editor functions and returns results.
 *
 * 2. Embedded AI Chat: A chat panel inside Pixeliate that connects to either:
 *    - llama.cpp (llama-server) — local, default, fastest single-binary
 *    - LM Studio — local GUI, OpenAI-compatible
 *    - GPT4All — local, runs well on CPU
 *    - KoboldCpp — local, great for low-end hardware
 *    - Any OpenAI-compatible API (cloud) — user provides URL + key
 *    All local backends use the same /v1/chat/completions endpoint.
 *    The LLM uses function calling to control the editor.
 */

import { t } from './i18n.js';

// ════════════════════════════════════════════════════════════
// COMMAND BUS — Dispatches HTTP API commands to editor functions
// ════════════════════════════════════════════════════════════

/**
 * Execute a command and return a JSON-serializable result.
 * @param {string} command - The command name
 * @param {object} params - Command parameters
 * @returns {Promise<object>} - Result with {status, message, ...}
 */
async function executeCommand(command, params) {
  const p = params || {};
  try {
    switch (command) {

      // ── State queries ──
      case "get_state": {
        return {
          status: "ok",
          canvas: { width: CANVAS_W, height: CANVAS_H },
          layers: project.layers.map((l, i) => ({ index: i, name: l.name, visible: l.visible, opacity: l.opacity })),
          activeLayer: project.activeLayer,
          frames: { count: project.frames.length, active: project.activeFrame },
          tags: project.tags.map(t => ({ name: t.name, color: t.color, start: t.start, end: t.end, fps: t.fps })),
          fps: project.fps,
          onionSkin: project.onionSkin,
        };
      }

      case "get_screenshot": {
        // Composite current frame and return as base64 PNG
        render();
        const dataUrl = canvas.toDataURL("image/png");
        return {
          status: "ok",
          image: dataUrl.split(",")[1], // base64 without prefix
          format: "png",
          width: CANVAS_W,
          height: CANVAS_H,
        };
      }

      // ── Pixel operations ──
      case "set_pixel": {
        pushUndo();
        const color = parseColorParam(p.color);
        setPixel(p.x, p.y, color);
        render();
        return { status: "ok", message: `Pixel (${p.x},${p.y}) set to ${p.color}` };
      }

      case "fill_rect": {
        pushUndo();
        const color = parseColorParam(p.color);
        const px = activeLayerPixels();
        for (let y = p.y; y < p.y + p.h && y < CANVAS_H; y++) {
          for (let x = p.x; x < p.x + p.w && x < CANVAS_W; x++) {
            if (x < 0 || y < 0) continue;
            const idx = (y * CANVAS_W + x) * 4;
            px[idx] = color.r;
            px[idx + 1] = color.g;
            px[idx + 2] = color.b;
            px[idx + 3] = color.a;
          }
        }
        render();
        return { status: "ok", message: `Filled ${p.w}x${p.h} rect at (${p.x},${p.y})` };
      }

      case "flood_fill": {
        pushUndo();
        const color = parseColorParam(p.color);
        floodFill(p.x, p.y, color);
        render();
        return { status: "ok", message: `Flood fill from (${p.x},${p.y}) with ${p.color}` };
      }

      case "clear_layer": {
        if (p.layer !== undefined) {
          const prevLayer = project.activeLayer;
          project.activeLayer = p.layer;
          clearCanvas();
          project.activeLayer = prevLayer;
        } else {
          clearCanvas();
        }
        return { status: "ok", message: "Layer cleared" };
      }

      // ── Canvas operations ──
      case "resize_canvas": {
        resizeCanvas(p.width, p.height);
        return { status: "ok", message: `Canvas resized to ${p.width}x${p.height}` };
      }

      // ── Layer operations ──
      case "select_layer": {
        if (p.name !== undefined) {
          const idx = project.layers.findIndex(l => l.name === p.name);
          if (idx >= 0) project.activeLayer = idx;
          else return { status: "error", message: `Layer "${p.name}" not found` };
        } else if (p.index !== undefined) {
          project.activeLayer = Math.max(0, Math.min(project.layers.length - 1, p.index));
        }
        renderLayerList();
        updateStatusBar();
        return { status: "ok", message: `Active layer: ${project.layers[project.activeLayer].name}`, activeLayer: project.activeLayer };
      }

      case "add_layer": {
        addLayer(p.name || `Layer ${project.layers.length + 1}`);
        return { status: "ok", message: `Added layer: ${project.layers[project.activeLayer].name}`, activeLayer: project.activeLayer };
      }

      // ── Frame operations ──
      case "select_frame": {
        selectFrame(p.index);
        return { status: "ok", message: `Active frame: ${project.activeFrame + 1}`, activeFrame: project.activeFrame };
      }

      case "add_frame": {
        addFrame();
        return { status: "ok", message: `Added frame ${project.activeFrame + 1}`, activeFrame: project.activeFrame };
      }

      case "duplicate_frame": {
        duplicateFrame();
        return { status: "ok", message: `Duplicated frame`, activeFrame: project.activeFrame };
      }

      case "play_animation": {
        if (p.play) {
          if (!isPlaying) startPlay();
        } else {
          if (isPlaying) stopPlay();
        }
        return { status: "ok", message: p.play ? "Playing" : "Stopped" };
      }

      // ── AI operations ──
      case "generate_art": {
        // Set prompt in UI if provided.
        // NOTE: write BOTH fields — the Character tab reads
        // "char-prompt-input" while the legacy tab reads "prompt-input".
        // Writing only the legacy one silently generated the default prompt.
        if (p.prompt) {
          for (const id of ["char-prompt-input", "prompt-input"]) {
            const el = document.getElementById(id);
            if (el) el.value = p.prompt;
          }
        }
        // Character tab seed field (generateCharacter reads this one)
        if (p.seed !== undefined) {
          const seedEl = document.getElementById("char-seed-input");
          if (seedEl) seedEl.value = p.seed;
          const legacySeed = document.getElementById("seed-input");
          if (legacySeed) legacySeed.value = p.seed;
        }
        // Optionally override canvas size
        if (p.width && p.height && (p.width !== CANVAS_W || p.height !== CANVAS_H)) {
          resizeCanvas(p.width, p.height);
        }
        if (p.steps) document.getElementById("steps-input").value = p.steps;
        if (p.colors) document.getElementById("colors-input").value = p.colors;
        // Call generateArt and wait
        await generateArt();
        return {
          status: "ok",
          message: `Generated: ${p.prompt}`,
          activeLayer: project.activeLayer,
          layerName: project.layers[project.activeLayer]?.name,
        };
      }

      case "remove_background": {
        const bgColor = p.bg_color ? hexToRgbArray(p.bg_color) : null;
        await doRemoveBackgroundWithColor(bgColor);
        return { status: "ok", message: p.bg_color ? `Background set to ${p.bg_color}` : "Background removed (transparent)" };
      }

      case "upscale": {
        if (p.scale) document.getElementById("upscale-scale-select").value = p.scale;
        if (p.ai_refine !== undefined) document.getElementById("upscale-ai-refine").checked = p.ai_refine;
        await doUpscale();
        return { status: "ok", message: `Upscaled ${p.scale || 2}x`, width: CANVAS_W, height: CANVAS_H };
      }

      // ── Export ──
      case "export_png": {
        render();
        const dataUrl = canvas.toDataURL("image/png");
        const link = document.createElement("a");
        const fname = p.filename || `pixeliate_export_${Date.now()}.png`;
        link.download = fname;
        link.href = dataUrl;
        link.click();
        return { status: "ok", message: `Exported: ${fname}` };
      }

      case "export_spritesheet": {
        // Open and trigger export with params
        const layout = p.layout || "per-tag";
        const scale = p.scale || 1;
        // Set form values if the dialog elements exist
        const layoutRadio = document.querySelector(`input[name="sheet-layout"][value="${layout}"]`);
        if (layoutRadio) layoutRadio.checked = true;
        const scaleEl = document.getElementById("sheet-scale");
        if (scaleEl) scaleEl.value = scale;
        doSheetExport();
        return { status: "ok", message: `Spritesheet exported (${layout}, ${scale}x)` };
      }

      case "save_project": {
        const json = serializeProject();
        const blob = new Blob([json], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.download = p.filename || `pixeliate_project_${Date.now()}.pixial`;
        link.href = url;
        link.click();
        URL.revokeObjectURL(url);
        return { status: "ok", message: "Project saved" };
      }

      // ── Undo/Redo ──
      case "undo": {
        undo();
        return { status: "ok", message: "Undo" };
      }

      case "redo": {
        redo();
        return { status: "ok", message: "Redo" };
      }

      // ── Creature / generation pipelines ──
      // The pipeline jobs run in their own Python process (started by Rust);
      // the frontend only starts them and listens to "pipeline_event".
      case "creature_interpret": {
        const api = window.__CREATURE__;
        if (!api) return { status: "error", message: "Pipeline indisponible (frontend non initialisé)" };
        const res = await api.interpret(p.text || "");
        return { status: "ok", ...res };
      }

      case "creature_guide": {
        const api = window.__CREATURE__;
        if (!api) return { status: "error", message: "Pipeline indisponible (frontend non initialisé)" };
        const res = await api.guide(p.species || "");
        return { status: "ok", ...res };
      }

      case "creature_run_blob": {
        const api = window.__CREATURE__;
        if (!api) return { status: "error", message: "Pipeline indisponible (frontend non initialisé)" };
        const res = await api.runBlob(p.element || "none", p.description || "");
        return { status: "ok", ...res };
      }

      case "import_sprites": {
        const api = window.__CREATURE__;
        if (!api) return { status: "error", message: "Pipeline indisponible (frontend non initialisé)" };
        const res = await api.importSprites(p.path || "", p.clip || p.clip_name || "sprites");
        return { status: "ok", ...res };
      }

      case "pipeline_status": {
        const api = window.__CREATURE__;
        if (!api) return { status: "error", message: "Pipeline indisponible (frontend non initialisé)" };
        const res = await api.pipelineStatus();
        return { status: "ok", ...res };
      }

      default:
        return { status: "error", message: `Unknown command: ${command}` };
    }
  } catch (err) {
    return { status: "error", message: `Command failed: ${err}`, command };
  }
}

/**
 * Parse a color parameter that can be hex string or {r,g,b,a} object
 */
function parseColorParam(color) {
  if (typeof color === "string") {
    return hexToRgb(color);
  }
  return {
    r: color.r || 0,
    g: color.g || 0,
    b: color.b || 0,
    a: color.a !== undefined ? color.a : 255,
  };
}

/**
 * Helper for remove_background with explicit color (used by command bus)
 */
async function doRemoveBackgroundWithColor(bgColor) {
  const btn = document.getElementById("btn-remove-bg");
  if (btn) btn.disabled = true;
  try {
    const ready = await ensureModelLoaded();
    if (!ready) return;
    setAiStatus("working", t('status.removing_bg'));
    const { frames, frameIndices, width, height, scope } = getScopePixels();
    log(t('log.removing_bg_cmd', { count: frameIndices.length })
      + (bgColor ? ', ' + t('log.bg_fill_color', { color: bgColor }) : ', ' + t('log.bg_transparent')));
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
        const fi = frameIndices[i];
        const lp = project.frames[fi].layerPixels[project.activeLayer];
        for (let j = 0; j < lp.length; j++) lp[j] = result.pixels[j];
      } else {
        log(t('log.bg_frame_error', { n: frameIndices[i] + 1, message: result.message }), "error");
        break;
      }
    }
    setAiStatus(okCount > 0 ? "done" : "error", okCount > 0 ? t('status.done_count', { count: okCount }) : t('status.error'));
    render();
    renderLayerList();
    renderTimeline();
  } catch (err) {
    log(t('log.bg_error', { error: err }), "error");
    setAiStatus("error", t('status.error'));
  } finally {
    if (btn) btn.disabled = false;
    setTimeout(() => setAiStatus("idle", modelLoaded ? t('status.model_ready') : t('status.idle')), 3000);
  }
}

// ════════════════════════════════════════════════════════════
// EVENT LISTENER — Receive commands from Rust HTTP API
// ════════════════════════════════════════════════════════════

async function setupCommandBus() {
  const { listen } = await import("@tauri-apps/api/event");
  await listen("llm-command", async (event) => {
    const { request_id, command, params } = event.payload;
    console.log(`[Command Bus] Received: ${command}`, params);

    // Execute the command
    const result = await executeCommand(command, params);

    // Send result back to Rust
    try {
      const { invoke } = await import("@tauri-apps/api/core");
      await invoke("llm_command_response", { requestId: request_id, result: result });
      console.log(`[Command Bus] Responded: ${command}`, result.status);
    } catch (err) {
      console.error(`[Command Bus] Failed to send response:`, err);
    }
  });
  console.log("[Command Bus] Listening for LLM commands on http://localhost:7569");
}


// ════════════════════════════════════════════════════════════
// EMBEDDED AI ASSISTANT — Chat with function calling
// ════════════════════════════════════════════════════════════

let chatHistory = [];

/**
 * Provider definitions — local + cloud, all OpenAI-compatible.
 * Each provider has a default endpoint, whether it needs an API key,
 * and whether it supports /v1/models discovery.
 */
const PROVIDERS = {
  "ollama": {
    label: "Ollama",
    icon: "🦙",
    defaultUrl: "http://localhost:11434",
    needsApiKey: false,
    supportsModelDiscovery: true,
    modelsPath: "/v1/models",
    isLocal: true,
    description: "Run models locally with Ollama",
  },
  "llama.cpp": {
    label: "llama.cpp",
    icon: "⚡",
    defaultUrl: "http://localhost:8080",
    needsApiKey: false,
    supportsModelDiscovery: true,
    modelsPath: "/v1/models",
    isLocal: true,
    description: "Fastest local inference (llama-server)",
  },
  "lmstudio": {
    label: "LM Studio",
    icon: "🖥️",
    defaultUrl: "http://localhost:1234",
    needsApiKey: false,
    supportsModelDiscovery: true,
    modelsPath: "/v1/models",
    isLocal: true,
    description: "GUI-based local model runner",
  },
  "openai": {
    label: "OpenAI",
    icon: "☁️",
    defaultUrl: "https://api.openai.com",
    needsApiKey: true,
    supportsModelDiscovery: true,
    modelsPath: "/v1/models",
    isLocal: false,
    description: "GPT-4o, GPT-4, GPT-3.5 Turbo",
    popularModels: ["gpt-4o", "gpt-4o-mini", "gpt-4-turbo", "gpt-3.5-turbo"],
  },
  "anthropic": {
    label: "Claude (Anthropic)",
    icon: "🧠",
    defaultUrl: "https://api.anthropic.com",
    needsApiKey: true,
    supportsModelDiscovery: false, // Anthropic has no /v1/models endpoint
    isLocal: false,
    description: "Claude 3.5 Sonnet, Haiku, Opus",
    popularModels: ["claude-3-5-sonnet-20241022", "claude-3-5-haiku-20241022", "claude-3-opus-20240229"],
  },
  "custom": {
    label: "Custom / OpenAI-compatible",
    icon: "🔌",
    defaultUrl: "",
    needsApiKey: "optional",
    supportsModelDiscovery: true,
    modelsPath: "/v1/models",
    isLocal: false,
    description: "Any OpenAI-compatible API (vLLM, Together, Groq, local, etc.)",
  },
};

// Also keep LOCAL_BACKENDS as aliases for backward-compat with auto-detect
const LOCAL_BACKENDS = {
  "ollama": { label: "Ollama", defaultUrl: "http://localhost:11434", modelsPath: "/v1/models" },
  "llama.cpp": { label: "llama.cpp", defaultUrl: "http://localhost:8080", modelsPath: "/v1/models" },
  "lmstudio": { label: "LM Studio", defaultUrl: "http://localhost:1234", modelsPath: "/v1/models" },
};

let llmProvider = "ollama"; // key into PROVIDERS
let llmUrl = PROVIDERS["ollama"].defaultUrl;
let llmModel = ""; // empty = use first available
let llmApiKey = ""; // for cloud APIs; local backends ignore this
let detectedBackend = null; // set by auto-detect

// Load saved LLM config from localStorage
function loadLlmConfig() {
  try {
    const saved = localStorage.getItem("pixeliate_llm_config");
    if (saved) {
      const parsed = JSON.parse(saved);
      if (parsed.provider) llmProvider = parsed.provider;
      if (parsed.url) llmUrl = parsed.url;
      if (parsed.model !== undefined) llmModel = parsed.model;
      if (parsed.apiKey !== undefined) llmApiKey = parsed.apiKey;
    }
  } catch (e) {
    console.warn("Failed to load LLM config:", e);
  }
}

function saveLlmConfig() {
  try {
    localStorage.setItem("pixeliate_llm_config", JSON.stringify({
      provider: llmProvider,
      url: llmUrl,
      model: llmModel,
      apiKey: llmApiKey,
    }));
  } catch (e) {
    console.warn("Failed to save LLM config:", e);
  }
}

/**
 * The system prompt that tells the LLM about Pixeliate and its tools.
 */
const PIXELIATE_SYSTEM_PROMPT = `You are Pixeliate AI, a helpful assistant embedded inside a pixel art editor called Pixeliate. You can control the editor using function calls.

The editor has:
- A canvas with pixel dimensions (typically 64x64)
- Layers (like Photoshop) — each layer is a separate image
- Animation frames (for spritesheets)
- Tags (named animation ranges)

You can:
1. Draw pixels and shapes
2. Resize the canvas
3. Manage layers and frames
4. Generate AI pixel art from prompts
5. Remove backgrounds using AI
6. Upscale images
7. Export PNGs and spritesheets
8. Undo/redo

When the user asks you to do something, use the available tools to accomplish it. Always explain what you're doing briefly. If you need to see the current state, call get_state first.

Be concise and friendly. You're helping a game developer make pixel art.`;

/**
 * Tool definitions for function calling (OpenAI format)
 */
const PIXELIATE_TOOLS = [
  { type: "function", function: { name: "get_state", description: "Get the current editor state: canvas size, layers, frames, tags" } },
  { type: "function", function: { name: "get_screenshot", description: "Get the current canvas as a base64 PNG image" } },
  { type: "function", function: {
    name: "set_pixel", description: "Set a single pixel at coordinates to a color",
    parameters: { type: "object", properties: {
      x: { type: "integer", description: "X coordinate (0-based)" },
      y: { type: "integer", description: "Y coordinate (0-based)" },
      color: { type: "string", description: "Hex color like #ff0000" },
    }, required: ["x", "y", "color"] }
  }},
  { type: "function", function: {
    name: "fill_rect", description: "Fill a rectangle with a solid color",
    parameters: { type: "object", properties: {
      x: { type: "integer" }, y: { type: "integer" },
      w: { type: "integer" }, h: { type: "integer" },
      color: { type: "string", description: "Hex color" },
    }, required: ["x", "y", "w", "h", "color"] }
  }},
  { type: "function", function: {
    name: "flood_fill", description: "Flood fill from a point (paint bucket)",
    parameters: { type: "object", properties: {
      x: { type: "integer" }, y: { type: "integer" },
      color: { type: "string", description: "Hex color" },
    }, required: ["x", "y", "color"] }
  }},
  { type: "function", function: {
    name: "resize_canvas", description: "Resize the canvas to new dimensions",
    parameters: { type: "object", properties: {
      width: { type: "integer" }, height: { type: "integer" },
    }, required: ["width", "height"] }
  }},
  { type: "function", function: {
    name: "generate_art", description: "AI-generate pixel art from a text prompt. Creates a new layer.",
    parameters: { type: "object", properties: {
      prompt: { type: "string", description: "Description of the pixel art" },
      width: { type: "integer" }, height: { type: "integer" },
      steps: { type: "integer", description: "Inference steps (default 30)" },
      colors: { type: "integer", description: "Color count (default 16)" },
      seed: { type: "integer", description: "Random seed (-1 for random)" },
    }, required: ["prompt"] }
  }},
  { type: "function", function: {
    name: "remove_background", description: "Remove the image background using BiRefNet AI",
    parameters: { type: "object", properties: {
      bg_color: { type: "string", description: "Optional hex color for solid background (omit for transparent)" },
    } }
  }},
  { type: "function", function: {
    name: "upscale", description: "Upscale the current image by an integer factor. Creates a new layer.",
    parameters: { type: "object", properties: {
      scale: { type: "integer", description: "Scale factor (2, 3, or 4)" },
      ai_refine: { type: "boolean", description: "Use AI refinement" },
    } }
  }},
  { type: "function", function: {
    name: "add_layer", description: "Add a new empty layer",
    parameters: { type: "object", properties: {
      name: { type: "string", description: "Layer name" },
    } }
  }},
  { type: "function", function: {
    name: "select_layer", description: "Activate a layer by index or name",
    parameters: { type: "object", properties: {
      index: { type: "integer" }, name: { type: "string" },
    } }
  }},
  { type: "function", function: {
    name: "select_frame", description: "Activate a frame by index",
    parameters: { type: "object", properties: {
      index: { type: "integer", description: "Frame index (0-based)" },
    }, required: ["index"] }
  }},
  { type: "function", function: {
    name: "add_frame", description: "Add a new animation frame",
    parameters: { type: "object", properties: {} }
  }},
  { type: "function", function: {
    name: "duplicate_frame", description: "Duplicate the active frame",
    parameters: { type: "object", properties: {} }
  }},
  { type: "function", function: {
    name: "play_animation", description: "Start or stop animation playback",
    parameters: { type: "object", properties: {
      play: { type: "boolean", description: "true to play, false to stop" },
    } }
  }},
  { type: "function", function: {
    name: "export_png", description: "Export the current frame as a PNG file",
    parameters: { type: "object", properties: {
      filename: { type: "string" },
    } }
  }},
  { type: "function", function: {
    name: "export_spritesheet", description: "Export the animation as a spritesheet with JSON",
    parameters: { type: "object", properties: {
      layout: { type: "string", enum: ["horizontal", "per-tag", "grid"] },
      scale: { type: "integer" },
    } }
  }},
  { type: "function", function: {
    name: "save_project", description: "Save the current project to a .pixial file",
    parameters: { type: "object", properties: {
      filename: { type: "string" },
    } }
  }},
  { type: "function", function: { name: "undo", description: "Undo the last action" } },
  { type: "function", function: { name: "redo", description: "Redo the last undone action" } },
];

/**
 * Send a chat message to the LLM and handle function calls.
 * Uses a loop to process multiple tool calls until the LLM gives a final text response.
 */
async function sendChatMessage(userText) {
  chatHistory.push({ role: "user", content: userText });

  const maxRounds = 10; // Safety limit for tool-call loops

  for (let round = 0; round < maxRounds; round++) {
    let response;
    // All backends use the OpenAI-compatible /v1/chat/completions endpoint
    response = await callOpenAICompatible(chatHistory);

    // Check for errors
    if (response.error) {
      throw new Error(response.error);
    }

    // If the LLM wants to call tools
    if (response.tool_calls && response.tool_calls.length > 0) {
      // Add assistant message with tool calls to history
      chatHistory.push({
        role: "assistant",
        content: response.content || "",
        tool_calls: response.tool_calls,
      });

      // Execute each tool call
      for (const toolCall of response.tool_calls) {
        const fnName = toolCall.function.name;
        let fnArgs = {};
        try {
          fnArgs = JSON.parse(toolCall.function.arguments || "{}");
        } catch (e) { /* empty args ok */ }

        appendChatLog(`🔧 ${fnName}(${JSON.stringify(fnArgs).slice(0, 80)})`, "tool");
        console.log(`[Chat] Tool call: ${fnName}`, fnArgs);

        // Execute the command
        const result = await executeCommand(fnName, fnArgs);

        const resultStr = JSON.stringify(result).slice(0, 500);
        appendChatLog(`✓ ${resultStr}...`, "tool-result");

        // Add tool result to history (OpenAI-compatible format for all backends)
        chatHistory.push({
          role: "tool",
          tool_call_id: toolCall.id,
          content: JSON.stringify(result),
        });
      }
      // Continue loop to get next response
      continue;
    }

    // No tool calls — this is the final response
    chatHistory.push({ role: "assistant", content: response.content });
    return response.content;
  }

  throw new Error("Exceeded maximum tool-call rounds");
}

/**
 * Unified caller for any OpenAI-compatible API.
 * Works with llama.cpp, LM Studio, GPT4All, KoboldCpp, and cloud providers.
 * All of these expose POST /v1/chat/completions with the same request/response format.
 */
async function callOpenAICompatible(messages) {
  const baseUrl = llmUrl.replace(/\/+$/, ""); // trim trailing slash
  const endpoint = `${baseUrl}/v1/chat/completions`;

  const apiMessages = [
    { role: "system", content: PIXELIATE_SYSTEM_PROMPT },
    ...messages.map(m => {
      if (m.role === "tool") {
        return { role: "tool", tool_call_id: m.tool_call_id, content: m.content };
      }
      return { role: m.role, content: m.content, ...(m.tool_calls ? { tool_calls: m.tool_calls } : {}) };
    }),
  ];

  const body = {
    messages: apiMessages,
    stream: false,
    tools: PIXELIATE_TOOLS,
  };
  // Model field — some backends (llama-server with single model) don't need it,
  // but including it is harmless and required by cloud APIs.
  if (llmModel) body.model = llmModel;

  const headers = { "Content-Type": "application/json" };
  // Local backends don't need auth, but cloud APIs do.
  // llama-server accepts any Bearer token; real OpenAI requires the key.
  if (llmApiKey) {
    headers["Authorization"] = `Bearer ${llmApiKey}`;
  }

  const resp = await fetch(endpoint, {
    method: "POST",
    headers,
    body: JSON.stringify(body),
  });

  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(`LLM API error (${resp.status}) at ${endpoint}: ${text.slice(0, 200)}`);
  }

  const data = await resp.json();
  const choice = data.choices?.[0]?.message || {};

  return {
    content: choice.content || "",
    tool_calls: choice.tool_calls,
  };
}

/**
 * Auto-detect which local LLM backends are currently running.
 * Probes each backend's default port in parallel and returns the ones that respond.
 * @returns {Promise<Array<{key, label, url, models}>>}
 */
async function autoDetectBackends() {
  const probes = Object.entries(LOCAL_BACKENDS).map(async ([key, backend]) => {
    const baseUrl = backend.defaultUrl.replace(/\/+$/, "");
    try {
      // Try the models endpoint (all OpenAI-compatible servers have this)
      const resp = await fetch(`${baseUrl}${backend.modelsPath}`, {
        method: "GET",
        signal: AbortSignal.timeout(2000),
      });
      if (!resp.ok) return null;
      const data = await resp.json();
      // Parse model IDs — format is { data: [{ id: "model-name" }, ...] }
      const models = (data.data || data.models || [])
        .map(m => m.id || m.name || m)
        .filter(m => typeof m === "string");
      return { key, label: backend.label, url: backend.defaultUrl, models };
    } catch {
      return null; // backend not running on this port
    }
  });

  const results = await Promise.all(probes);
  return results.filter(r => r !== null);
}

/**
 * Check if the currently-configured backend is reachable.
 */
async function checkCurrentBackend() {
  const baseUrl = llmUrl.replace(/\/+$/, "");
  try {
    const resp = await fetch(`${baseUrl}/v1/models`, {
      method: "GET",
      signal: AbortSignal.timeout(2000),
    });
    if (!resp.ok) return { available: false, models: [] };
    const data = await resp.json();
    const models = (data.data || data.models || [])
      .map(m => m.id || m.name || m)
      .filter(m => typeof m === "string");
    return { available: true, models };
  } catch {
    return { available: false, models: [] };
  }
}

/**
 * Append a message to the chat log panel.
 */
function appendChatLog(text, kind) {
  const chatLog = document.getElementById("chat-log");
  if (!chatLog) return;
  const entry = document.createElement("div");
  entry.className = `chat-entry chat-${kind || "assistant"}`;
  entry.textContent = text;
  chatLog.appendChild(entry);
  chatLog.scrollTop = chatLog.scrollHeight;
}

/**
 * Setup the chat panel UI and event listeners.
 */
async function setupChatPanel() {
  loadLlmConfig();

  const input = document.getElementById("chat-input");
  const sendBtn = document.getElementById("chat-send");
  const modelSelect = document.getElementById("llm-model");
  const refreshModelsBtn = document.getElementById("llm-refresh-models");
  const statusDot = document.getElementById("llm-status-dot");
  const statusText = document.getElementById("llm-status-text");
  const urlInput = document.getElementById("llm-api-url");
  const apiKeyInput = document.getElementById("llm-api-key");
  const apiKeyRow = document.getElementById("api-key-row");
  const providerCards = document.getElementById("provider-cards");
  const testBtn = document.getElementById("btn-test-connection");
  const saveBtn = document.getElementById("btn-save-provider");
  const detectBtn = document.getElementById("btn-auto-detect");

  let chatInitialized = false;

  // ── Update UI to reflect current provider config ──
  function syncProviderUI() {
    const provider = PROVIDERS[llmProvider];
    if (!provider) return;
    // Highlight active card
    document.querySelectorAll(".provider-card").forEach(c => {
      c.classList.toggle("active", c.dataset.provider === llmProvider);
    });
    // Update endpoint placeholder
    if (urlInput) {
      urlInput.value = llmUrl;
      urlInput.placeholder = provider.defaultUrl || "https://your-api.com";
    }
    // Show/hide API key row — true = required, "optional" = show but optional, false = hide
    if (apiKeyRow) {
      apiKeyRow.style.display = provider.needsApiKey ? "flex" : "none";
    }
    if (apiKeyInput) {
      apiKeyInput.value = llmApiKey;
      apiKeyInput.placeholder = provider.needsApiKey === "optional" ? t('chat.api_key_optional') : "sk-...";
    }
    // Populate models
    populateModelDropdown();
  }

  function populateModelDropdown() {
    const provider = PROVIDERS[llmProvider];
    if (!provider) return;
    let html = "";
    // If we have discovered models, use those
    if (provider._discoveredModels && provider._discoveredModels.length > 0) {
      html = provider._discoveredModels.map(m => `<option value="${m}" ${m === llmModel ? "selected" : ""}>${m}</option>`).join("");
    }
    // Otherwise show popular models for cloud providers
    else if (provider.popularModels) {
      html = provider.popularModels.map(m => `<option value="${m}" ${m === llmModel ? "selected" : ""}>${m}</option>`).join("");
    }
    // If no models and provider supports discovery, show placeholder
    else if (provider.supportsModelDiscovery) {
      html = `<option value="">${t('chat.discover_models')}</option>`;
    }
    // For providers without discovery, allow manual entry
    else {
      html = `<option value="${llmModel || ""}">${llmModel || t('chat.enter_model')}</option>`;
    }
    modelSelect.innerHTML = html;
  }

  // ── Provider card click ──
  if (providerCards) {
    providerCards.addEventListener("click", (e) => {
      const card = e.target.closest(".provider-card");
      if (!card) return;
      llmProvider = card.dataset.provider;
      const provider = PROVIDERS[llmProvider];
      if (provider) {
        // Only reset URL if it's empty or was a different provider's default
        if (!llmUrl || llmUrl === "" || Object.values(PROVIDERS).some(p => p.defaultUrl === llmUrl)) {
          llmUrl = provider.defaultUrl;
        }
      }
      syncProviderUI();
      saveLlmConfig();
    });
  }

  // ── Test connection ──
  if (testBtn) {
    testBtn.addEventListener("click", async () => {
      testBtn.disabled = true;
      testBtn.textContent = t('chat.testing');
      statusText.textContent = t('chat.testing');
      // Read values from inputs
      if (urlInput) llmUrl = urlInput.value.trim();
      if (apiKeyInput) llmApiKey = apiKeyInput.value.trim();
      const check = await checkCurrentBackend();
      if (check.available) {
        statusDot.className = "chat-status-dot online";
        statusText.textContent = t('chat.connected_models', { count: check.models.length });
        if (check.models.length > 0) {
          const provider = PROVIDERS[llmProvider];
          if (provider) provider._discoveredModels = check.models;
          if (!llmModel) llmModel = check.models[0];
          populateModelDropdown();
        }
        appendChatLog(`✅ Connected to ${PROVIDERS[llmProvider]?.label || llmProvider} at ${llmUrl}`, "system");
        saveLlmConfig();
      } else {
        statusDot.className = "chat-status-dot offline";
        statusText.textContent = t('chat.connection_failed');
        appendChatLog(`❌ Cannot reach ${llmUrl}. Is the server running?`, "system");
      }
      testBtn.disabled = false;
      testBtn.textContent = t('chat.test');
    });
  }

  // ── Save provider config ──
  if (saveBtn) {
    saveBtn.addEventListener("click", () => {
      if (urlInput) llmUrl = urlInput.value.trim();
      if (apiKeyInput) llmApiKey = apiKeyInput.value.trim();
      saveLlmConfig();
      statusText.textContent = t('chat.saved');
      setTimeout(() => statusText.textContent = statusDot.className.includes("online") ? t('chat.connected') : t('chat.not_connected'), 2000);
    });
  }

  // ── Auto-detect local backends ──
  if (detectBtn) {
    detectBtn.addEventListener("click", async () => {
      detectBtn.disabled = true;
      detectBtn.textContent = t('chat.scanning');
      appendChatLog("🔍 Scanning for local LLM servers...", "system");
      const detected = await autoDetectBackends();
      if (detected.length > 0) {
        const names = detected.map(b => PROVIDERS[b.key]?.label || b.key).join(", ");
        appendChatLog(`🟢 Detected: ${names}`, "system");
        // Auto-select first detected (prefer Ollama, then llama.cpp)
        const preferred = detected.find(b => b.key === "ollama")
                      || detected.find(b => b.key === "llama.cpp")
                      || detected[0];
        llmProvider = preferred.key;
        llmUrl = preferred.url;
        const provider = PROVIDERS[llmProvider];
        if (provider) provider._discoveredModels = preferred.models;
        if (preferred.models.length > 0) llmModel = preferred.models[0];
        statusDot.className = "chat-status-dot online";
        statusText.textContent = t('chat.connected_via', { provider: PROVIDERS[llmProvider]?.label });
        syncProviderUI();
        saveLlmConfig();
      } else {
        appendChatLog("⚠️ No local LLM servers detected.", "system");
        appendChatLog("  Start Ollama: `ollama serve` (port 11434)", "system");
        appendChatLog("  Start llama.cpp: `llama-server -m model.gguf --port 8080`", "system");
        appendChatLog("  Or select a cloud provider (OpenAI, Claude) and enter your API key.", "system");
      }
      detectBtn.disabled = false;
      detectBtn.textContent = '🔍 ' + t('chat.auto_detect');
    });
  }

  // ── Refresh models ──
  if (refreshModelsBtn) {
    refreshModelsBtn.addEventListener("click", async () => {
      if (urlInput) llmUrl = urlInput.value.trim();
      refreshModelsBtn.disabled = true;
      const check = await checkCurrentBackend();
      if (check.available && check.models.length > 0) {
        const provider = PROVIDERS[llmProvider];
        if (provider) provider._discoveredModels = check.models;
        if (!llmModel || !check.models.includes(llmModel)) llmModel = check.models[0];
        populateModelDropdown();
        statusDot.className = "chat-status-dot online";
        statusText.textContent = t('chat.models_available', { count: check.models.length });
        appendChatLog(`✅ Found ${check.models.length} model(s)`, "system");
      } else if (check.available) {
        appendChatLog("✅ Connected but no models listed (enter model name manually)", "system");
      } else {
        appendChatLog(`❌ Cannot reach ${llmUrl}`, "system");
      }
      refreshModelsBtn.disabled = false;
    });
  }

  // ── Model selection ──
  modelSelect.addEventListener("change", (e) => {
    llmModel = e.target.value;
    saveLlmConfig();
  });

  // ── API key / URL changes ──
  if (apiKeyInput) {
    apiKeyInput.addEventListener("change", (e) => {
      llmApiKey = e.target.value.trim();
      saveLlmConfig();
    });
  }
  if (urlInput) {
    urlInput.addEventListener("change", (e) => {
      llmUrl = e.target.value.trim();
      saveLlmConfig();
    });
  }

  // ── Send message ──
  const sendMessage = async () => {
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    appendChatLog(`🧑 ${text}`, "user");
    sendBtn.disabled = true;
    sendBtn.textContent = t('chat.send_wait');
    try {
      const response = await sendChatMessage(text);
      appendChatLog(`🤖 ${response}`, "assistant");
    } catch (err) {
      appendChatLog(`❌ Error: ${err.message}`, "system");
    } finally {
      sendBtn.disabled = false;
      sendBtn.textContent = t('chat.send');
    }
  };

  sendBtn.addEventListener("click", sendMessage);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });

  // ── Initialize: sync UI, then auto-detect if first time ──
  syncProviderUI();
  if (!chatInitialized) {
    chatInitialized = true;
    // Quick auto-detect on first open (non-blocking)
    autoDetectBackends().then(detected => {
      if (detected.length > 0) {
        const preferred = detected.find(b => b.key === "ollama")
                      || detected.find(b => b.key === "llama.cpp")
                      || detected[0];
        llmProvider = preferred.key;
        llmUrl = preferred.url;
        const provider = PROVIDERS[llmProvider];
        if (provider) provider._discoveredModels = preferred.models;
        if (preferred.models.length > 0 && !llmModel) llmModel = preferred.models[0];
        statusDot.className = "chat-status-dot online";
        statusText.textContent = t('chat.connected_via', { provider: PROVIDERS[llmProvider]?.label });
        syncProviderUI();
        saveLlmConfig();
        appendChatLog(`🟢 Auto-detected: ${PROVIDERS[llmProvider]?.label} at ${llmUrl}`, "system");
      } else if (llmProvider && PROVIDERS[llmProvider] && !PROVIDERS[llmProvider].isLocal) {
        // Cloud provider — check if URL/key configured
        statusText.textContent = t('chat.ready_hint');
      } else {
        statusText.textContent = t('chat.no_server');
        appendChatLog("⚠️ No local LLM detected. Select a provider above or use Auto-Detect.", "system");
      }
    });
  }
}

// ════════════════════════════════════════════════════════════
// Export functions to window so main.js can access them
// (ES modules loaded via <script type="module"> don't share scope)
// ════════════════════════════════════════════════════════════
window.setupCommandBus = setupCommandBus;
window.setupChatPanel = setupChatPanel;
window.executeCommand = executeCommand;
window.sendChatMessage = sendChatMessage;
window.callOpenAICompatible = callOpenAICompatible;
window.appendChatLog = appendChatLog;

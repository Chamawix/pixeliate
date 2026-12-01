# Pixeliate — Dev Launch Guide

## Prerequisites

1. **Node.js** + npm installed
2. **Rust** (rustup / cargo) installed
3. **Python 3.12** venv with CUDA torch at:
   ```
   pixelAI-aseprite/.pixial/build312/Scripts/python.exe
   ```
   Must have: `torch` (CUDA build), `diffusers`, `transformers`, `accelerate`, `Pillow`, `safetensors`

4. **Models** in a configured directory (default: `%APPDATA%/Pixeliate/models/`)
   - Must contain a `model_index.json` (Stable Diffusion 1.5 format)

---

## Method 1: Full Dev Mode (Vite + Tauri hot reload)

This starts the Vite dev server on port 1420 and launches the Tauri shell pointing to it.
**Hot reload** works for frontend changes (JS/HTML/CSS). Rust changes require restart.

```powershell
cd <path to your clone>\pixeliate
npx tauri dev
```

### What happens:
1. Tauri runs `beforeDevCommand`: `npm run dev` → Vite starts on `http://localhost:1420`
2. Tauri compiles the Rust shell (`cargo build`) if needed
3. Launches a native window pointing to the Vite dev URL
4. Rust backend spawns the Python sidecar from `.pixial/build312/Scripts/python.exe`
5. Frontend changes are hot-reloaded automatically

### To stop: `Ctrl+C` in the terminal

---

## Method 2: Debug Build (standalone exe)

Build once, then launch the exe directly. No Vite server needed — frontend is bundled.

```powershell
# Build (frontend + Rust + NSIS installer)
cd <path to your clone>\pixeliate
npx tauri build --debug

# Launch the debug exe directly
.\src-tauri\target\debug\pixeliate.exe
```

Or use the installer:
```
.\src-tauri\target\debug\bundle\nsis\Pixeliate_0.1.0_x64-setup.exe
```

### When to use:
- Testing the final integrated experience
- When you don't need hot reload
- For release-like validation

---

## Method 3: Vite + Tauri Dev (for UI iteration)

If you only need to iterate on the frontend without touching Rust:

```powershell
# Terminal 1: Start Vite dev server
cd <path to your clone>\pixeliate
npm run dev

# Terminal 2: Launch Tauri pointing to it
cd <path to your clone>\pixeliate
npx tauri dev
```

---

## How the Sidecar is Found (dev mode)

The Rust backend (`get_sidecar_command` in `lib.rs`) searches for Python in this order:

| Priority | Path | Mode |
|----------|------|------|
| 1 | `<exe_dir>/python.exe` | Production (bundled) |
| 2 | `../../.pixial/build312/Scripts/python.exe` | **Dev** (relative to `src-tauri/`) |
| 3 | `python.exe` (system PATH) | Fallback |

The sidecar script is found at:
- **Dev**: `src-tauri/sidecar/sidecar.py` (via `CARGO_MANIFEST_DIR`)
- **Prod**: Bundled as a Tauri resource

---

## Environment Variables (set by Rust from config.json)

| Variable | Purpose | Source |
|----------|---------|--------|
| `PIXELIATE_MODELS_DIR` | Where to find SD models | `config.json → models_dir` |
| `PIXELIATE_LORAS_DIR` | Where to find LoRA files | `config.json → loras_dir` |
| `PIXELIATE_GPU_LIMIT` | GPU VRAM cap percentage | `config.json → gpu_limit_pct` |

Config location: `%APPDATA%/Pixeliate/config.json`

---

## Testing the Sidecar Standalone (no UI)

Validate the Python sidecar protocol without launching the full app:

```powershell
cd <path to your clone>\pixeliate

# Set env vars (simulating what Rust does)
$env:PIXELIATE_GPU_LIMIT = "80"
$env:PIXELIATE_MODELS_DIR = "<path to your models>"
$env:PIXELIATE_LORAS_DIR = "<path to your loras>"

# Run protocol tests
& "..\.pixial\build312\Scripts\python.exe" test\test_sidecar_protocol.py

# Run end-to-end generation test
& "..\.pixial\build312\Scripts\python.exe" test\test_generation_e2e.py
```

---

## Troubleshooting

### "Invalid sidecar response"
- Check the sidecar is actually running: `Get-Process python`
- Check stderr for Python errors
- Ensure the venv has `diffusers` + `torch` installed

### App freezes on launch
- Check the GPU limit isn't blocking: `Get-Content "$env:APPDATA\Pixeliate\config.json"`
- The `gpu_limit_pct` must be >= the machine's minimum (75% for 6GB VRAM)

### "No model loaded"
- Check `PIXELIATE_MODELS_DIR` points to a dir with `model_index.json`
- Use the Model Manager tab to download a model

### Generation produces blank/empty image
- GPU memory too constrained → CPU offload should trigger automatically
- Check stderr for "empty/blank image" warnings
```

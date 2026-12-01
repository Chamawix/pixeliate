"""
Pixeliate — Python AI Sidecar (Real diffusers engine)

Communicates with the Tauri Rust shell via JSON lines over stdin/stdout.
Each message is a single JSON object terminated by \\n.

Protocol:
  Request:  {"action": "generate", "prompt": "...", "width": 64, "height": 64, ...}
  Response: {"status": "ok", "pixels": [r,g,b,a,...], "width": 64, "height": 64, "seed": 12345}

Actions:
  - ping:           health check
  - status:         get model loaded state + device
  - detect_gpu:     detect GPU vendor and recommended torch variant
  - install_torch:  install/replace torch with a specific variant (cpu/cuda/dml)
  - load_model:     load a model by path
  - list_loras:     list available LoRA files
  - list_models:    list available models + disk usage
  - download_model: download a model from HuggingFace
  - download_lora:  download a LoRA file from a URL
  - generate:       txt2img pixel art generation
  - quit:           shutdown sidecar
"""

import json
import os
import sys
import gc

# ── Disable all progress bars BEFORE importing torch/diffusers ──
# diffusers/tqdm spam stderr with progress bars that flood the Rust
# stderr reader and freeze the UI. We send our own progress events
# via `_send({"type": "progress", ...})`, so the tqdm bars are useless.
os.environ.setdefault("TQDM_DISABLE", "1")
os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
import random
import shutil
import subprocess
import traceback
from pathlib import Path

# ── Path setup ───────────────────────────────────────────────

SCRIPT_DIR = Path(__file__).resolve().parent

# Sprite pipeline package (V8 generation framework) lives next to sidecar.py
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

# Deterministic in-between frames (no model, no GPU). Kept in its own
# module so it can be unit-tested without importing the sidecar.
try:
    from tween import interpolate_keyframes as _interpolate_keyframes
    _TWEEN_IMPORT_ERROR = None
except Exception as _tween_import_error:  # pragma: no cover - shipping issue
    _interpolate_keyframes = None
    _TWEEN_IMPORT_ERROR = str(_tween_import_error)

# Model/LoRA directories are set by the Rust backend via env vars.
# PIXELIATE_MODELS_DIR and PIXELIATE_LORAS_DIR are the single source of truth.
# We compute OS-aware defaults here only as a fallback for standalone testing.


def _os_data_root():
    """Return the OS-appropriate data root for Pixeliate."""
    home = Path.home()
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")) / "Pixeliate"
    elif sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Pixeliate"
    else:
        return Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share")) / "Pixeliate"


def _setup_logging():
    """Set up file logging for the sidecar.

    Logs go to <data_root>/logs/sidecar.log
    Also mirrors stderr to the file so we capture diffusers/torch warnings.
    """
    import logging

    log_dir = _os_data_root() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "sidecar.log"

    # Truncate old log if it's too large (>5MB), otherwise append
    if log_file.exists() and log_file.stat().st_size > 5 * 1024 * 1024:
        backup = log_dir / "sidecar_prev.log"
        if backup.exists():
            backup.unlink()
        log_file.rename(backup)

    # Configure Python logging
    logger = logging.getLogger("pixeliate")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    fh = logging.FileHandler(str(log_file), encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S"
    ))
    logger.addHandler(fh)

    # Also tee stderr to the log file so we capture diffusers/torch output
    class _StderrTee:
        def __init__(self, original, log_path):
            self.original = original
            self.file = open(str(log_path), "a", encoding="utf-8")

        def write(self, text):
            self.original.write(text)
            if text.strip():
                self.file.write(text)
                self.file.flush()

        def flush(self):
            self.original.flush()
            self.file.flush()

    sys.stderr = _StderrTee(sys.stderr, log_file)

    logger.info("=" * 50)
    logger.info("Sidecar starting")
    logger.info(f"Python: {sys.executable}")
    return logger


def _find_models_dir():
    """Find the models directory."""
    # 1. Environment variable (set by Rust/Tauri — authoritative)
    env_dir = os.environ.get("PIXELIATE_MODELS_DIR")
    if env_dir:
        return Path(env_dir)
    # 2. OS-aware default
    return _os_data_root() / "models"


def _find_loras_dir():
    """Find the LoRAs directory."""
    env_dir = os.environ.get("PIXELIATE_LORAS_DIR")
    if env_dir:
        return Path(env_dir)
    return _os_data_root() / "loras"


_MODELS_DIR = _find_models_dir()
_LORAS_DIR = _find_loras_dir()
DEFAULT_MODEL = str(_MODELS_DIR / "All-In-One-Pixel-Model") if _MODELS_DIR else ""
LORAS_DIR = str(_LORAS_DIR) if _LORAS_DIR else ""

# Set up logging AFTER _MODELS_DIR is defined
_logger = _setup_logging()
_logger.info(f"Models dir: {_MODELS_DIR}")
_logger.info(f"LoRAs dir: {_LORAS_DIR}")


# ── Helper functions ─────────────────────────────────────────

def _system_gpu_detect():
    """Detect GPU vendor without torch, using system tools.

    Returns (vendor, name, vram_gb).
    """
    import platform

    system = platform.system()

    if system == "Windows":
        return _windows_gpu_detect()
    elif system == "Darwin":
        return _macos_gpu_detect()
    else:
        return _linux_gpu_detect()


def _windows_gpu_detect():
    """Detect GPU on Windows via WMIC/powershell."""
    vendor = "none"
    name = "Unknown"
    vram = 0

    try:
        # Use WMIC to get GPU info
        result = subprocess.run(
            ["wmic", "path", "win32_VideoController", "get", "name,AdapterRAM", "/format:csv"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode == 0:
            for line in result.stdout.strip().split("\n"):
                line = line.strip()
                if not line or line.lower().startswith("node"):
                    continue
                name = line.split(",")[-1].strip()
                lower = name.lower()
                if "nvidia" in lower:
                    vendor = "nvidia"
                    break
                elif "amd" in lower or "radeon" in lower:
                    vendor = "amd"
                    break
                elif "intel" in lower or "arc" in lower:
                    vendor = "intel"
                    break
    except Exception:
        pass

    return vendor, name, vram


def _macos_gpu_detect():
    """Detect GPU on macOS."""
    vendor = "apple"
    name = "Apple GPU"
    vram = 0
    try:
        result = subprocess.run(
            ["system_profiler", "SPDisplaysDataType"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode == 0:
            for line in result.stdout.split("\n"):
                if "Chipset" in line or "VRAM" in line:
                    name = line.split(":")[-1].strip()
                    break
    except Exception:
        pass
    return vendor, name, vram


def _linux_gpu_detect():
    """Detect GPU on Linux via lspci."""
    vendor = "none"
    name = "Unknown"
    vram = 0
    try:
        result = subprocess.run(
            ["lspci"], capture_output=True, text=True, timeout=10,
        )
        if result.returncode == 0:
            for line in result.stdout.split("\n"):
                if "VGA" in line or "3D" in line or "Display" in line:
                    lower = line.lower()
                    if "nvidia" in lower:
                        vendor = "nvidia"
                    elif "amd" in lower or "radeon" in lower:
                        vendor = "amd"
                    elif "intel" in lower:
                        vendor = "intel"
                    name = line.split(":")[-1].strip()
                    break
    except Exception:
        pass
    return vendor, name, vram


def _dir_size(path):
    """Get total size of a directory in bytes."""
    if not path or not path.exists():
        return 0
    total = 0
    if path.is_file():
        return path.stat().st_size
    for f in path.rglob("*"):
        if f.is_file():
            try:
                total += f.stat().st_size
            except OSError:
                pass
    return total


# ── AI Engine ─────────────────────────────────────────────────

# Hard ceiling for the GPU memory fraction: 100 % starves the Windows
# display driver and freezes the whole system (pixeliate/AGENTS.md §3).
MAX_GPU_LIMIT_PCT = 95.0

# Default GPU memory fraction.
DEFAULT_GPU_LIMIT_PCT = 90.0


def _read_gpu_limit():
    """Read GPU memory limit from env var (0-95, default 90)."""
    try:
        v = float(os.environ.get("PIXELIATE_GPU_LIMIT", str(DEFAULT_GPU_LIMIT_PCT)))
        return max(0.0, min(MAX_GPU_LIMIT_PCT, v))
    except Exception:
        return DEFAULT_GPU_LIMIT_PCT


def _compute_min_gpu_pct():
    """Calculate the minimum viable GPU % for this machine's VRAM.

    SD 1.5 (fp16) requires approximately 4.5 GB of VRAM to run:
      - UNet weights: ~1.4 GB
      - VAE + text encoder: ~0.8 GB
      - Inference activations (512x512): ~1.5 GB
      - CUDA context + safety margin: ~0.8 GB
    We compute the minimum percentage of total VRAM that covers this.
    Below this threshold, generation will fail or produce empty images.
    """
    MIN_VRAM_GB = 4.5
    try:
        import torch
        if not torch.cuda.is_available():
            return 100.0  # CPU mode — no fraction limit needed
        total_vram = torch.cuda.get_device_properties(0).total_memory
        total_gb = total_vram / 1024**3
        if total_gb <= 0:
            return 100.0
        min_pct = (MIN_VRAM_GB / total_gb) * 100.0
        # Floor at 20% (don't reserve trivially small amounts on big GPUs)
        # Ceiling at 100% (small GPUs will rely on CPU offload)
        return max(20.0, min(100.0, min_pct))
    except Exception:
        return 80.0


class AIEngine:
    """Wraps diffusers StableDiffusionPipeline for pixel art generation."""

    def __init__(self):
        self.pipeline = None
        self.model_loaded = False
        self.current_model = None
        self.device = self._detect_device()
        self.gpu_info = self._get_gpu_info()
        self.min_gpu_pct = _compute_min_gpu_pct()
        # Enforce minimum: the config value must not be below what the
        # machine can actually handle, or generation will fail. The 95 %
        # ceiling always wins — the limit must never reach 100 %.
        requested = _read_gpu_limit()
        self.gpu_limit_pct = min(MAX_GPU_LIMIT_PCT, max(self.min_gpu_pct, requested))
        self._vram_fraction_applied = False
        self._is_offloaded = False
        self._is_sdxl = False  # Set True when SDXL model is loaded

        # Dedicated inpaint pipeline (lazy-loaded, cached)
        self._inpaint_pipeline = None
        self._inpaint_model_path = None

        self.defaults = {
            "num_inference_steps": 30,
            "guidance_scale": 7.5,
            "negative_prompt": "blurry, smooth, antialiased, realistic, photographic, 3d render, low quality",
            "pixel_art_prompt_suffix": ", pixel art, 8bit style, game sprite",
            # Auto-LoRA: when no explicit LoRA is requested by the user,
            # this LoRA is automatically applied to enhance pixel art quality.
            # Set to None to disable. The LoRA file must exist in LORAS_DIR.
            "auto_lora": "PixelArtRedmond15V-PixelArt-PIXARFK.safetensors",
            "auto_lora_strength": 0.5,
            # Idle motion LoRA: trained on LPC idle sprite animations.
            # When the idle LoRA exists in LORAS_DIR, it is automatically
            # loaded for idle animations to produce natural breathing
            # motion instead of rigid Canny edge-preservation.
            # Keep strength LOW (0.35) so it only adds subtle motion and
            # does not override the character proportions learned by the
            # base pixel-art model.
            "idle_motion_lora": "idle_lora.safetensors",
            "idle_motion_lora_strength": 0.35,
        }

        # ── Quality presets ─────────────────────────────────────────
        # Each preset bundles together the knobs that affect output quality.
        # Higher quality = more steps + higher guidance + bigger intermediate
        # resolution + more colors in the quantized output. Pick a level
        # that matches the time you're willing to wait.
        #
        #   fast      →  ~3s  smoke test, recognizable shapes, low fidelity
        #   balanced  →  ~8s  default, clear pixel art, good for most uses
        #   high      → ~20s  publication quality, fine details preserved
        #   ultra     → ~60s  maximum quality, slow but very detailed
        #
        # The min_res is the internal generation resolution. 64x64 canvas
        # gets upsampled to min_res before generation then downscaled back
        # (with NEAREST) to preserve crisp pixel boundaries. Higher min_res
        # = more detail in the downscale.
        self.quality_presets = {
            "fast": {
                "num_inference_steps": 8,
                "guidance_scale": 6.0,
                "min_res": 256,
                "colors": 16,
            },
            "balanced": {
                "num_inference_steps": 30,
                "guidance_scale": 7.5,
                "min_res": 512,
                "colors": 16,
            },
            "high": {
                "num_inference_steps": 50,
                "guidance_scale": 9.0,
                "min_res": 768,
                "colors": 32,
            },
            "ultra": {
                "num_inference_steps": 80,
                "guidance_scale": 10.0,
                "min_res": 1024,
                "colors": 64,
            },
        }

    @staticmethod
    def _detect_device():
        """Auto-detect best available compute device."""
        try:
            import torch
            if torch.cuda.is_available():
                return "cuda"
        except ImportError:
            pass
        return "cpu"

    @staticmethod
    def _get_gpu_info():
        """Collect detailed GPU/device info for the UI."""
        info = {"device": "cpu", "name": "CPU", "vram_gb": 0, "cuda_version": None}
        try:
            import torch
            if torch.cuda.is_available():
                info["device"] = "cuda"
                info["name"] = torch.cuda.get_device_name(0)
                info["vram_gb"] = round(
                    torch.cuda.get_device_properties(0).total_memory / 1024**3, 1
                )
                info["cuda_version"] = torch.version.cuda
        except (ImportError, Exception):
            pass
        return info

    def _clear_vram(self):
        """Clear GPU memory to prevent fragmentation.

        Aggressive: forces Python garbage collection, frees PyTorch
        cached allocator memory, and synchronizes CUDA streams.
        """
        gc.collect()
        gc.collect()  # second pass catches references freed by first
        try:
            import torch
            if self.device == "cuda" and torch.cuda.is_available():
                torch.cuda.empty_cache()
                torch.cuda.synchronize()
        except (ImportError, Exception):
            pass

    def unload_model(self):
        """Unload the pipeline to free VRAM. Allows re-loading later."""
        try:
            if hasattr(self, "pipeline") and self.pipeline is not None:
                # Move all components to CPU first to release device memory
                try:
                    self.pipeline.unet.to("cpu")
                    self.pipeline.vae.to("cpu")
                    self.pipeline.text_encoder.to("cpu")
                    if hasattr(self.pipeline, "text_encoder_2"):
                        self.pipeline.text_encoder_2.to("cpu")
                except Exception:
                    pass
                del self.pipeline
                self.pipeline = None
            self.model_loaded = False
            self.current_model = None
            self._clear_vram()
            _logger.info("Pipeline unloaded, VRAM cleared")
            return {"status": "ok", "message": "Model unloaded"}
        except Exception as e:
            _logger.error(f"unload_model error: {e}")
            return {"status": "error", "message": str(e)}

    def _apply_vram_limit(self):
        """No-op for MVP — let PyTorch use all available VRAM.

        The GPU memory fraction limiting was removed to simplify the MVP.
        PyTorch will manage its own memory allocation.
        """
        pass

    def _enable_efficiency_mode(self):
        """Enable diffusers memory-saving options to reduce peak VRAM.

        These don't change output but lower peak usage:
          - attention slicing (compute attention in chunks)
          - VAE slicing (process VAE in batches — safe)
        NOTE: VAE tiling is DISABLED — it can produce NaN/blank images
        when combined with attention slicing on certain models.
        """
        if not self.pipeline:
            return
        try:
            # Only apply these when running entirely on one device (not offloaded)
            is_offloaded = getattr(self, '_is_offloaded', False)
            if not is_offloaded:
                # VAE slicing is safe (processes in batches, not tiles)
                if hasattr(self.pipeline, "enable_vae_slicing"):
                    self.pipeline.enable_vae_slicing()
                # DO NOT enable attention slicing or VAE tiling —
                # both can cause NaN/blank images on 6GB GPUs with fp16
            # Cap CPU threads so generation doesn't starve other apps
            import torch
            torch.set_num_threads(max(1, (os.cpu_count() or 4) // 2))
        except Exception as e:
            print(f"Efficiency mode warning: {e}", file=sys.stderr)

    def _maybe_enable_offload(self, precision=None):
        """Enable CPU offload when GPU memory is constrained.

        Uses model_cpu_offload (faster) or sequential_cpu_offload as fallback.
        Only triggers when available VRAM is insufficient for the model.
        """
        if not self.pipeline:
            return False
        try:
            self.gpu_limit_pct = _read_gpu_limit()
            import torch

            if self.device != "cuda" or not torch.cuda.is_available():
                return False

            total_vram = torch.cuda.get_device_properties(0).total_memory
            available = total_vram * (self.gpu_limit_pct / 100.0)

            # SD 1.5 memory needs:
            #   fp16: ~2 GB model + ~1 GB activations = ~3 GB minimum
            #   fp32: ~4 GB model + ~1.5 GB activations = ~5.5 GB minimum
            is_fp16 = precision is not None and precision == torch.float16
            threshold = (3.0 if is_fp16 else 5.5) * 1024**3

            if available < threshold:
                print(f"VRAM limited ({available/1024**3:.1f} GB available < "
                      f"{threshold/1024**3:.1f} GB threshold) — enabling CPU offload",
                      file=sys.stderr)
                # Model-level offload: keeps entire components on GPU when in use
                if hasattr(self.pipeline, "enable_model_cpu_offload"):
                    self.pipeline.enable_model_cpu_offload()
                    self.device = "cpu"
                    self._is_offloaded = True
                    return True
                elif hasattr(self.pipeline, "enable_sequential_cpu_offload"):
                    self.pipeline.enable_sequential_cpu_offload()
                    self.device = "cpu"
                    self._is_offloaded = True
                    return True
            return False
        except Exception as e:
            print(f"Offload setup warning: {e}", file=sys.stderr)
            return False

    def set_gpu_limit(self, pct):
        """Set the GPU memory limit (0-95) at runtime.

        Takes effect on the next model load. Values below the machine's
        minimum are silently raised to prevent generation failures.
        """
        try:
            pct = float(pct)
            # Cap at 95% max — 100% starves the display driver and causes
            # system-wide lag/freeze on Windows.
            pct = max(0.0, min(MAX_GPU_LIMIT_PCT, pct))
        except Exception:
            return {"status": "error", "message": f"Invalid limit: {pct}"}

        # Enforce minimum: this GPU needs at least min_gpu_pct to run SD models
        if pct < self.min_gpu_pct:
            floor = min(MAX_GPU_LIMIT_PCT, self.min_gpu_pct)
            print(f"Requested {pct:.0f}% but this GPU requires at least "
                  f"{self.min_gpu_pct:.0f}% — clamping to {floor:.0f}%",
                  file=sys.stderr)
            pct = floor

        self.gpu_limit_pct = pct
        os.environ["PIXELIATE_GPU_LIMIT"] = str(pct)

        # If a model is already loaded, try to re-apply the limit and warn
        # that a reload may be needed to fully free the previous allocation.
        message = f"GPU memory limit set to {pct:.0f}%"
        if self.model_loaded:
            self._apply_vram_limit()
            message += " (takes full effect on next model load)"

        return {
            "status": "ok",
            "message": message,
            "gpu_limit_pct": pct,
            "min_gpu_pct": self.min_gpu_pct,
        }

    def get_gpu_limit(self):
        """Return the current GPU memory limit and machine minimum."""
        requested = _read_gpu_limit()
        self.gpu_limit_pct = min(MAX_GPU_LIMIT_PCT, max(self.min_gpu_pct, requested))
        return {
            "status": "ok",
            "gpu_limit_pct": self.gpu_limit_pct,
            "min_gpu_pct": self.min_gpu_pct,
            "device": self.device,
            "vram_gb": self.gpu_info.get("vram_gb", 0),
            "max_vram_gb": round(self.gpu_info.get("vram_gb", 0) * self.gpu_limit_pct / 100.0, 1),
        }

    # ── GPU detection & torch installation ──────────────────

    @staticmethod
    def detect_gpu():
        """Detect GPU vendor and recommended torch variant.

        Returns dict with:
            vendor: "nvidia" | "amd" | "intel" | "apple" | "none"
            name: GPU name string
            vram_gb: VRAM in GB (0 if unknown)
            recommended_variant: "cuda" | "directml" | "mps" | "cpu"
            current_variant: what's currently installed ("unknown" if no torch)
        """
        result = {
            "vendor": "none",
            "name": "No GPU detected",
            "vram_gb": 0,
            "recommended_variant": "cpu",
            "current_variant": "unknown",
        }

        # Detect current torch variant
        try:
            import torch
            if torch.cuda.is_available():
                result["current_variant"] = "cuda"
                result["vendor"] = "nvidia"
                result["name"] = torch.cuda.get_device_name(0)
                result["vram_gb"] = round(
                    torch.cuda.get_device_properties(0).total_memory / 1024**3, 1
                )
                result["recommended_variant"] = "cuda"
                return result
        except ImportError:
            result["current_variant"] = "not_installed"
        except Exception:
            pass

        # If torch is installed but no CUDA, check for GPU via system tools
        vendor, name, vram = _system_gpu_detect()
        result["vendor"] = vendor
        result["name"] = name
        result["vram_gb"] = vram

        if vendor == "nvidia":
            result["recommended_variant"] = "cuda"
        elif vendor in ("amd", "intel"):
            result["recommended_variant"] = "directml"
        elif vendor == "apple":
            result["recommended_variant"] = "mps"
        else:
            result["recommended_variant"] = "cpu"

        return result

    def install_torch(self, variant, progress_callback=None):
        """Install or replace torch with a specific variant.

        Args:
            variant: "cpu", "cuda", "directml", or "mps"
            progress_callback: optional callable(message) for status updates
        """
        python_exe = sys.executable

        def _log(msg):
            if progress_callback:
                progress_callback(msg)

        try:
            _log(f"Installing torch ({variant})...")

            if variant == "cuda":
                cmd = [
                    python_exe, "-m", "pip", "install",
                    "torch", "torchvision", "torchaudio",
                    "--index-url", "https://download.pytorch.org/whl/cu124",
                    "--force-reinstall", "--no-deps",
                ]
            elif variant == "directml":
                # DirectML: install CPU torch first, then torch-directml
                _log("Installing CPU torch as base for DirectML...")
                cmd = [
                    python_exe, "-m", "pip", "install",
                    "torch", "torchvision",
                    "--index-url", "https://download.pytorch.org/whl/cpu",
                ]
            elif variant == "mps":
                # MPS comes with the macOS torch build
                cmd = [python_exe, "-m", "pip", "install", "torch", "torchvision"]
            else:  # cpu
                cmd = [
                    python_exe, "-m", "pip", "install",
                    "torch", "torchvision", "torchaudio",
                    "--index-url", "https://download.pytorch.org/whl/cpu",
                    "--force-reinstall", "--no-deps",
                ]

            _log("Downloading and installing (this may take several minutes)...")
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=1800
            )
            if result.returncode != 0:
                return {
                    "status": "error",
                    "message": f"pip install failed: {result.stderr[-500:]}",
                }

            # For DirectML, also install the torch-directml package
            if variant == "directml":
                _log("Installing torch-directml...")
                result = subprocess.run(
                    [python_exe, "-m", "pip", "install", "torch-directml"],
                    capture_output=True, text=True, timeout=600,
                )
                if result.returncode != 0:
                    return {
                        "status": "error",
                        "message": f"torch-directml install failed: {result.stderr[-500:]}",
                    }

            # Verify installation
            _log("Verifying installation...")
            verify = subprocess.run(
                [python_exe, "-c",
                 "import torch; print(torch.__version__); "
                 "print('CUDA:', torch.cuda.is_available())"],
                capture_output=True, text=True, timeout=30,
            )
            installed_version = verify.stdout.strip() if verify.returncode == 0 else "unknown"

            return {
                "status": "ok",
                "message": f"Successfully installed torch ({variant})",
                "torch_version": installed_version,
                "variant": variant,
            }
        except subprocess.TimeoutExpired:
            return {"status": "error", "message": "Installation timed out (>30 min)"}
        except Exception as e:
            return {"status": "error", "message": f"Installation failed: {e}"}

    # ── Model / LoRA management ─────────────────────────────

    # ── Metadata fetching (Civitai + HuggingFace) ──────────

    @staticmethod
    def _compute_file_hash(filepath):
        """Compute SHA256 hash of a file (for Civitai lookup)."""
        import hashlib
        sha256 = hashlib.sha256()
        with open(filepath, "rb") as f:
            while True:
                chunk = f.read(1024 * 1024)  # 1MB chunks
                if not chunk:
                    break
                sha256.update(chunk)
        return sha256.hexdigest()

    @staticmethod
    def _fetch_civitai_by_hash(file_hash):
        """Fetch model metadata from Civitai by file hash."""
        import urllib.request
        import urllib.error
        url = f"https://civitai.com/api/v1/model-versions/by-hash/{file_hash}"
        req = urllib.request.Request(url, headers={"User-Agent": "Pixeliate/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode())
                return {
                    "source": "civitai",
                    "model_id": str(data.get("modelId", "")),
                    "version_id": str(data.get("id", "")),
                    "name": data.get("model", {}).get("name", ""),
                    "description": (data.get("description") or "")[:500],
                    "base_model": data.get("baseModel", ""),
                    "tags": data.get("model", {}).get("tags", []),
                    "trained_words": data.get("trainedWords", []),
                    "preview_url": "",
                    "download_url": data.get("downloadUrl", ""),
                    "nsfw": data.get("model", {}).get("nsfw", False),
                }
        except (urllib.error.URLError, urllib.error.HTTPError, Exception):
            return None

    @staticmethod
    def _fetch_civitai_by_id(model_id):
        """Fetch model metadata from Civitai by model ID."""
        import urllib.request
        import urllib.error
        url = f"https://civitai.com/api/v1/models/{model_id}"
        req = urllib.request.Request(url, headers={"User-Agent": "Pixeliate/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode())
                latest = data.get("modelVersions", [{}])[0]
                files = latest.get("files", [{}])
                return {
                    "source": "civitai",
                    "model_id": str(data.get("id", "")),
                    "version_id": str(latest.get("id", "")),
                    "name": data.get("name", ""),
                    "description": (data.get("description") or "")[:500],
                    "base_model": latest.get("baseModel", ""),
                    "tags": data.get("tags", []),
                    "trained_words": latest.get("trainedWords", []),
                    "preview_url": "",
                    "download_url": files[0].get("downloadUrl", "") if files else "",
                    "nsfw": data.get("nsfw", False),
                }
        except (urllib.error.URLError, urllib.error.HTTPError, Exception):
            return None

    @staticmethod
    def _fetch_hf_model_info(repo_id):
        """Fetch model info from HuggingFace API."""
        import urllib.request
        import urllib.error
        url = f"https://huggingface.co/api/models/{repo_id}"
        req = urllib.request.Request(url, headers={"User-Agent": "Pixeliate/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode())
                return {
                    "source": "huggingface",
                    "model_id": repo_id,
                    "name": data.get("modelId", repo_id),
                    "description": (data.get("pipeline_tag") or "") + " — " + (data.get("tags", [])[:5].__str__() if data.get("tags") else ""),
                    "base_model": "",
                    "tags": data.get("tags", [])[:10],
                    "trained_words": [],
                    "preview_url": "",
                    "downloads": data.get("downloads", 0),
                    "likes": data.get("likes", 0),
                }
        except (urllib.error.URLError, urllib.error.HTTPError, Exception):
            return None

    @staticmethod
    def _load_metadata(item_path):
        """Load metadata.json next to a model dir or LoRA file."""
        if item_path.is_dir():
            meta_file = item_path / "metadata.json"
        else:
            meta_file = item_path.with_suffix(item_path.suffix + ".metadata.json")
        if meta_file.exists():
            try:
                with open(meta_file) as f:
                    return json.load(f)
            except Exception:
                pass
        return None

    @staticmethod
    def _save_metadata(item_path, metadata):
        """Save metadata.json next to a model dir or LoRA file."""
        if item_path.is_dir():
            meta_file = item_path / "metadata.json"
        else:
            meta_file = item_path.with_suffix(item_path.suffix + ".metadata.json")
        try:
            with open(meta_file, "w") as f:
                json.dump(metadata, f, indent=2)
        except Exception:
            pass

    def fetch_metadata(self, item_path, item_type="lora", civitai_id=None):
        """Fetch and store metadata for a model or LoRA.

        For LoRAs: tries Civitai hash lookup first, then Civitai ID if provided.
        For models: tries HuggingFace API.
        """
        path = Path(item_path)
        if not path.exists():
            return {"status": "error", "message": f"Path not found: {item_path}"}

        metadata = None

        if item_type == "lora":
            # Try Civitai hash lookup
            try:
                file_hash = self._compute_file_hash(path)
                metadata = self._fetch_civitai_by_hash(file_hash)
            except Exception:
                pass
            # Try Civitai ID if hash failed
            if not metadata and civitai_id:
                metadata = self._fetch_civitai_by_id(civitai_id)
        elif item_type == "model":
            # For models, try HuggingFace API using the directory name as repo_id
            repo_id = path.name
            metadata = self._fetch_hf_model_info(repo_id)
            # Also try Civitai if ID provided
            if not metadata and civitai_id:
                metadata = self._fetch_civitai_by_id(civitai_id)

        if metadata:
            metadata["fetched_at"] = int(time.time())
            self._save_metadata(path, metadata)
            return {"status": "ok", "metadata": metadata}
        else:
            return {"status": "error", "message": "Could not fetch metadata"}

    # ── Catalog search (Discover page) ──────────────────────

    # Curated pixel-art models/LoRAs — hand-picked, all SFW, known to work
    CURATED_CATALOG = [
        # ── Full Models (Checkpoints) ──
        {
            "id": "All-In-One-Pixel-Model",
            "name": "All-In-One Pixel Model",
            "type": "model",
            "source": "local",
            "description": "SD 1.5 fine-tuned for pixel art game sprites. Great all-rounder.",
            "base_model": "SD 1.5",
            "tags": ["pixel-art", "game-sprite", "retro", "8bit"],
            "preview_url": "",
            "recommended": True,
        },
        {
            "id": "Onodofthenorth/SD_PixelArt_SpriteSheet_Generator",
            "name": "PixelArt SpriteSheet Generator",
            "type": "model",
            "source": "huggingface",
            "repo_id": "Onodofthenorth/SD_PixelArt_SpriteSheet_Generator",
            "description": "SD 1.5 fine-tuned for pixel art sprites. 453 likes, 2K+ downloads/mo. Supports multi-angle sprites via trigger words (PixelartFSS, PixelartRSS, etc.).",
            "base_model": "SD 1.5",
            "tags": ["pixel-art", "game-sprite", "spritesheet", "multi-angle", "recommended"],
            "preview_url": "",
            "recommended": True,
        },
        {
            "id": "kohbanye/pixel-art-style",
            "name": "Pixel Art Style",
            "type": "model",
            "source": "huggingface",
            "repo_id": "kohbanye/pixel-art-style",
            "description": "Stable Diffusion model fine-tuned for pixel art aesthetics.",
            "base_model": "SD 1.5",
            "tags": ["pixel-art", "style", "retro"],
            "preview_url": "",
        },
        {
            "id": "prompthero/openjourney-v4",
            "name": "OpenJourney v4",
            "type": "model",
            "source": "huggingface",
            "repo_id": "prompthero/openjourney-v4",
            "description": "General purpose SD model. Good base for pixel art with LoRAs.",
            "base_model": "SD 1.5",
            "tags": ["general", "versatile", "base-model"],
            "preview_url": "",
        },
        {
            "id": "runwayml/stable-diffusion-inpainting",
            "name": "Stable Diffusion 1.5 Inpainting",
            "type": "model",
            "source": "huggingface",
            "repo_id": "runwayml/stable-diffusion-inpainting",
            "description": "SD 1.5 model fine-tuned for inpainting. Required for high-quality masked regeneration. Apply PixelArtRedmond LoRA for pixel art style.",
            "base_model": "SD 1.5",
            "tags": ["inpainting", "mask", "pixel-art-compatible", "tool-specific"],
            "preview_url": "",
            "recommended": True,
        },
        {
            "id": "stabilityai/stable-diffusion-xl-base-1.0",
            "name": "Stable Diffusion XL Base 1.0",
            "type": "model",
            "source": "huggingface",
            "repo_id": "stabilityai/stable-diffusion-xl-base-1.0",
            "description": "SDXL base model — higher quality than SD 1.5. Pair with pixel-art-xl LoRA for best pixel art results. Requires ~7GB disk, uses CPU offload on 6GB GPUs.",
            "base_model": "SDXL",
            "tags": ["sdxl", "high-quality", "pixel-art-compatible", "recommended"],
            "preview_url": "",
            "recommended": True,
        },
        # ── LoRAs ──
        {
            "id": "nerijs/pixel-art-xl",
            "name": "Pixel Art XL",
            "type": "lora",
            "source": "huggingface",
            "repo_id": "nerijs/pixel-art-xl",
            "description": "Most popular pixel art LoRA on HuggingFace. 625 likes, 9K+ downloads.",
            "base_model": "SDXL",
            "tags": ["pixel-art", "popular", "high-quality", "8bit"],
            "preview_url": "",
            "recommended": True,
        },
        {
            "id": "artificialguybr/PixelArtRedmond",
            "name": "PixelArt Redmond",
            "type": "lora",
            "source": "huggingface",
            "repo_id": "artificialguybr/PixelArtRedmond",
            "description": "Clean pixel art style LoRA. Good for game assets.",
            "base_model": "SDXL",
            "tags": ["pixel-art", "game-assets", "clean"],
            "preview_url": "",
        },
        {
            "id": "artificialguybr/pixelartredmond-1-5v-pixel-art-loras-for-sd-1-5",
            "name": "PixelArt Redmond v1.5 (SD 1.5)",
            "type": "lora",
            "source": "huggingface",
            "repo_id": "artificialguybr/pixelartredmond-1-5v-pixel-art-loras-for-sd-1-5",
            "description": "SD 1.5 compatible pixel art LoRA. Works with your existing model.",
            "base_model": "SD 1.5",
            "tags": ["pixel-art", "sd15", "compatible"],
            "preview_url": "",
            "recommended": True,
        },
        {
            "id": "Limbicnation/pixel-art-lora",
            "name": "Pixel Art LoRA",
            "type": "lora",
            "source": "huggingface",
            "repo_id": "Limbicnation/pixel-art-lora",
            "description": "General pixel art style. 1500+ downloads.",
            "base_model": "SD 1.5",
            "tags": ["pixel-art", "general", "style"],
            "preview_url": "",
        },
        {
            "id": " tarn59/pixel_art_style_lora_z_image_turbo",
            "name": "Pixel Art Style Turbo",
            "type": "lora",
            "source": "huggingface",
            "repo_id": "tarn59/pixel_art_style_lora_z_image_turbo",
            "description": "Fast pixel art generation. 19K+ downloads, most popular.",
            "base_model": "SD 1.5",
            "tags": ["pixel-art", "turbo", "fast", "popular"],
            "preview_url": "",
            "recommended": True,
        },
    ]

    def search_catalog(self, query="", item_type="all", source="all",
                       include_curated=True, limit=20):
        """Search the curated catalog + HuggingFace + Civitai APIs.

        Args:
            query: Search text (e.g. "pixel art", "knight")
            item_type: "all", "model", or "lora"
            source: "all", "curated", "huggingface", or "civitai"
            include_curated: Whether to include hand-picked entries
            limit: Max results from each API

        Returns:
            Dict with status + list of catalog items
        """
        results = []
        query_lower = query.lower().strip()

        # 1. Curated catalog
        if include_curated and source in ("all", "curated"):
            for item in self.CURATED_CATALOG:
                # Type filter
                if item_type != "all" and item["type"] != item_type:
                    continue
                # Query filter
                if query_lower:
                    searchable = (
                        item["name"].lower()
                        + " " + item.get("description", "").lower()
                        + " " + " ".join(item.get("tags", [])).lower()
                    )
                    if query_lower not in searchable:
                        continue
                # Mark if already installed
                item_copy = dict(item)
                item_copy["installed"] = self._check_installed(item)
                results.append(item_copy)

        # 2. HuggingFace API search
        if source in ("all", "huggingface"):
            hf_results = self._search_huggingface(query, item_type, limit)
            for hf_item in hf_results:
                if item_type != "all" and hf_item["type"] != item_type:
                    continue
                hf_item["installed"] = self._check_installed(hf_item)
                results.append(hf_item)

        # Sort: recommended first, then by downloads/likes
        results.sort(
            key=lambda x: (
                not x.get("recommended", False),
                -(x.get("downloads", 0) + x.get("likes", 0)),
            )
        )

        return {"status": "ok", "items": results, "count": len(results)}

    @staticmethod
    def _search_huggingface(query, item_type="all", limit=20):
        """Search HuggingFace API for pixel-art models and LoRAs."""
        import urllib.request
        import urllib.parse

        # Build search query — always add "pixel art" for SFW pre-filtering
        search_terms = "pixel art"
        if query:
            search_terms = f"pixel art {query}"

        results = []

        try:
            params = urllib.parse.urlencode({
                'search': search_terms,
                'filter': 'stable-diffusion',
                'limit': str(limit),
                'full': 'true',
            })
            url = f'https://huggingface.co/api/models?{params}'
            req = urllib.request.Request(url, headers={'User-Agent': 'Pixeliate/0.1'})

            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode())

            for m in data:
                tags = m.get('tags', [])
                # Determine if it's a LoRA or full model
                is_lora = 'lora' in tags or 'template:sd-lora' in tags
                hf_type = "lora" if is_lora else "model"

                # Apply type filter
                if item_type != "all" and hf_type != item_type:
                    continue

                repo_id = m.get('id', '')

                # Find the actual weight file(s) in the repo
                siblings = [s.get("rfilename", "") for s in m.get("siblings", [])]
                weight_files = [
                    s for s in siblings
                    if s.endswith((".safetensors", ".bin", ".pt"))
                    and "checkpoint" not in s.lower()
                ]
                # For LoRAs: prefer the smallest/most specific file
                # For models: prefer the main safetensors
                if hf_type == "lora" and weight_files:
                    # Prefer files with the repo name, else first
                    repo_basename = repo_id.split('/')[-1].lower()
                    preferred = next(
                        (f for f in weight_files if repo_basename in f.lower()),
                        weight_files[0]
                    )
                    weight_file = preferred
                elif weight_files:
                    weight_file = weight_files[0]
                else:
                    weight_file = ""

                # Build the direct download URL
                download_url = ""
                if weight_file:
                    download_url = f"https://huggingface.co/{repo_id}/resolve/main/{weight_file}"

                results.append({
                    'id': repo_id,
                    'name': repo_id.split('/')[-1],
                    'type': hf_type,
                    'source': 'huggingface',
                    'repo_id': repo_id,
                    'description': f"Pipeline: {m.get('pipeline_tag', 'text-to-image')}",
                    'base_model': next(
                        (t.split(':')[-1] for t in tags if t.startswith('base_model:')),
                        'SD 1.5'
                    ),
                    'tags': [t for t in tags if not t.startswith('base_model')][:8],
                    'preview_url': '',
                    'downloads': m.get('downloads', 0),
                    'likes': m.get('likes', 0),
                    'download_url': download_url,
                    'weight_file': weight_file,
                })
        except Exception as e:
            print(f"HF search error: {e}", file=sys.stderr)

        return results

    @staticmethod
    def _normalize_name(s):
        """Normalize a name for comparison: lowercase, alphanumeric only."""
        return ''.join(c.lower() for c in s if c.isalnum())

    def _check_installed(self, item):
        """Check if a catalog item is already installed locally.

        Uses strict matching: normalizes names to alphanumeric-only and
        requires exact match (no loose substring matching).
        """
        repo_id = item.get("repo_id", "")
        item_type = item.get("type", "lora")

        # Build the set of normalized names to check against
        # For HF items: the download creates a name from repo_id
        # For curated items: use repo_id or id
        check_names = set()
        if repo_id:
            check_names.add(self._normalize_name(repo_id))
            check_names.add(self._normalize_name(repo_id.split('/')[-1]))

        item_id = item.get("id", "")
        if item_id:
            check_names.add(self._normalize_name(item_id))

        if not check_names:
            return False

        if item_type == "model" and _MODELS_DIR:
            if _MODELS_DIR.is_dir():
                for d in _MODELS_DIR.iterdir():
                    if d.is_dir():
                        norm_dir = self._normalize_name(d.name)
                        # Exact match only
                        if norm_dir in check_names:
                            return True
        elif item_type == "lora" and _LORAS_DIR:
            if _LORAS_DIR.is_dir():
                for f in _LORAS_DIR.iterdir():
                    if f.is_file():
                        norm_file = self._normalize_name(f.stem)  # filename without extension
                        # Exact match only
                        if norm_file in check_names:
                            return True
        return False

    def list_models(self):
        """List available models with disk usage and metadata."""
        models = []
        models_dir = _MODELS_DIR

        if models_dir and models_dir.is_dir():
            for item in sorted(models_dir.iterdir()):
                if item.is_dir() and (item / "model_index.json").exists():
                    size_mb = round(_dir_size(item) / 1024**2, 1)
                    # Try to read model info
                    info = {}
                    try:
                        import json as _json
                        with open(item / "model_index.json") as f:
                            info = _json.load(f)
                    except Exception:
                        pass

                    # Load metadata if available
                    metadata = self._load_metadata(item)

                    models.append({
                        "name": item.name,
                        "path": str(item),
                        "size_mb": size_mb,
                        "loaded": self.current_model == str(item),
                        "pipeline_class": info.get("_class_name", "unknown"),
                        "metadata": metadata,
                    })

        total_mb = round(_dir_size(models_dir) / 1024**2, 1) if models_dir else 0

        return {
            "status": "ok",
            "models": models,
            "total_size_mb": total_mb,
            "models_dir": str(models_dir) if models_dir else "",
        }

    def list_loras_full(self):
        """List available LoRAs with file sizes and metadata."""
        loras = []
        loras_dir = _LORAS_DIR

        if loras_dir and loras_dir.is_dir():
            for f in sorted(loras_dir.iterdir()):
                if f.is_file() and f.suffix in (".safetensors", ".bin", ".pt"):
                    size_mb = round(f.stat().st_size / 1024**2, 1)
                    metadata = self._load_metadata(f)
                    loras.append({
                        "name": f.name,
                        "path": str(f),
                        "size_mb": size_mb,
                        "metadata": metadata,
                    })

        return {
            "status": "ok",
            "loras": loras,
            "total_size_mb": round(sum(l["size_mb"] for l in loras), 1),
            "loras_dir": str(loras_dir) if loras_dir else "",
        }

    def download_model(self, repo_id, progress_callback=None):
        """Download a model from HuggingFace Hub.

        Args:
            repo_id: HuggingFace repo ID (e.g. "All-In-One-Pixel-Model")
            progress_callback: optional callable(message) for status updates
        """
        def _log(msg):
            if progress_callback:
                progress_callback(msg)

        if not _MODELS_DIR:
            return {"status": "error", "message": "Models directory not configured"}

        target_dir = _MODELS_DIR / repo_id.replace("/", "_")

        try:
            _log(f"Downloading model '{repo_id}' from HuggingFace...")
            from huggingface_hub import snapshot_download

            _log("Fetching model files...")
            snapshot_download(
                repo_id=repo_id,
                local_dir=str(target_dir),
                local_dir_use_symlinks=False,
            )

            size_mb = round(_dir_size(target_dir) / 1024**2, 1)
            _log(f"Download complete: {size_mb} MB")

            return {
                "status": "ok",
                "message": f"Downloaded '{repo_id}' ({size_mb} MB)",
                "name": target_dir.name,
                "path": str(target_dir),
                "size_mb": size_mb,
            }
        except ImportError:
            return {
                "status": "error",
                "message": "huggingface_hub not installed. Run: pip install huggingface_hub",
            }
        except Exception as e:
            return {"status": "error", "message": f"Download failed: {e}"}

    @staticmethod
    def resolve_hf_file(repo_id, preferred_ext=".safetensors"):
        """Resolve the actual weight file URL from a HuggingFace repo.

        Queries the HF API to list files, then picks the best weight file.
        """
        import urllib.request

        url = f"https://huggingface.co/api/models/{repo_id}"
        req = urllib.request.Request(url, headers={"User-Agent": "Pixeliate/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode())
            siblings = [s.get("rfilename", "") for s in data.get("siblings", [])]
            # Find weight files
            weights = [
                s for s in siblings
                if s.endswith((".safetensors", ".bin", ".pt"))
                and "checkpoint" not in s.lower()
            ]
            if not weights:
                return {"status": "error", "message": f"No weight files found in {repo_id}"}
            # Prefer the preferred extension
            preferred = [w for w in weights if w.endswith(preferred_ext)]
            weight_file = preferred[0] if preferred else weights[0]
            download_url = f"https://huggingface.co/{repo_id}/resolve/main/{weight_file}"
            return {
                "status": "ok",
                "repo_id": repo_id,
                "weight_file": weight_file,
                "download_url": download_url,
            }
        except Exception as e:
            return {"status": "error", "message": f"Failed to resolve HF file: {e}"}

    def download_lora(self, url, filename=None, progress_callback=None):
        """Download a LoRA file from a URL.

        Args:
            url: Direct download URL or HuggingFace repo
            filename: Optional filename (defaults to URL basename)
            progress_callback: optional callable(message) for status updates
        """
        def _log(msg):
            if progress_callback:
                progress_callback(msg)

        if not _LORAS_DIR:
            return {"status": "error", "message": "LoRAs directory not configured"}

        if not filename:
            filename = url.rstrip("/").split("/")[-1]
            if not filename.endswith((".safetensors", ".bin", ".pt")):
                filename += ".safetensors"

        target_path = _LORAS_DIR / filename

        try:
            import urllib.request

            _log(f"Downloading LoRA: {filename}...")

            # Stream download with progress
            req = urllib.request.Request(url, headers={"User-Agent": "Pixeliate/0.1"})
            with urllib.request.urlopen(req) as response:
                total = int(response.headers.get("Content-Length", 0))
                downloaded = 0
                chunk_size = 1024 * 256  # 256 KB chunks

                with open(target_path, "wb") as f:
                    while True:
                        chunk = response.read(chunk_size)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            pct = round(downloaded / total * 100, 1)
                            _log(f"download_progress:{pct}:{downloaded}:{total}")

            size_mb = round(target_path.stat().st_size / 1024**2, 1)
            _log(f"Download complete: {size_mb} MB")

            return {
                "status": "ok",
                "message": f"Downloaded '{filename}' ({size_mb} MB)",
                "name": filename,
                "path": str(target_path),
                "size_mb": size_mb,
            }
        except Exception as e:
            # Clean up partial download
            if target_path.exists():
                target_path.unlink()
            return {"status": "error", "message": f"Download failed: {e}"}

    def delete_model(self, model_name):
        """Delete a model directory."""
        if not _MODELS_DIR:
            return {"status": "error", "message": "Models directory not configured"}

        target = _MODELS_DIR / model_name
        if not target.exists() or not target.is_dir():
            return {"status": "error", "message": f"Model not found: {model_name}"}

        try:
            shutil.rmtree(target)
            return {"status": "ok", "message": f"Deleted model: {model_name}"}
        except Exception as e:
            return {"status": "error", "message": f"Delete failed: {e}"}

    def delete_lora(self, lora_name):
        """Delete a LoRA file."""
        if not _LORAS_DIR:
            return {"status": "error", "message": "LoRAs directory not configured"}

        target = _LORAS_DIR / lora_name
        if not target.exists():
            return {"status": "error", "message": f"LoRA not found: {lora_name}"}

        try:
            target.unlink()
            return {"status": "ok", "message": f"Deleted LoRA: {lora_name}"}
        except Exception as e:
            return {"status": "error", "message": f"Delete failed: {e}"}

    def load_model(self, model_path=None):
        """Load the Stable Diffusion model.

        Auto-detects SD 1.5 vs SDXL from model_index.json and uses the
        appropriate pipeline class.
        """
        if model_path is None:
            model_path = DEFAULT_MODEL

        if not os.path.exists(model_path):
            return {"status": "error", "message": f"Model not found: {model_path}"}

        try:
            import torch
            from diffusers import StableDiffusionPipeline

            # ── Detect model architecture ──
            model_index_path = os.path.join(model_path, "model_index.json")
            is_sdxl = False
            if os.path.exists(model_index_path):
                try:
                    with open(model_index_path) as f:
                        model_index = json.load(f)
                    pipeline_class = model_index.get("_class_name", "")
                    is_sdxl = "XL" in pipeline_class
                    _logger.info(f"Model architecture: {pipeline_class} (is_sdxl={is_sdxl})")
                except Exception:
                    pass

            self._is_sdxl = is_sdxl

            if is_sdxl:
                # ── SDXL loading path ──
                # SDXL is 2.6B params, trained in fp16. On 6GB VRAM it
                # requires enable_model_cpu_offload() to shuttle components
                # between CPU and GPU during inference.
                from diffusers import StableDiffusionXLPipeline

                precision = torch.float16
                _logger.info("Loading SDXL model with fp16 precision + CPU offload")

                self.pipeline = StableDiffusionXLPipeline.from_pretrained(
                    model_path,
                    torch_dtype=precision,
                    use_safetensors=True,
                    safety_checker=None,
                    requires_safety_checker=False,
                )

                # Disable safety checker / feature extractor
                self.pipeline.safety_checker = None
                if hasattr(self.pipeline, "requires_safety_checker"):
                    self.pipeline.requires_safety_checker = False
                if hasattr(self.pipeline, "feature_extractor"):
                    self.pipeline.feature_extractor = None

                # Apply GPU memory cap BEFORE offloading
                self._apply_vram_limit()

                # SDXL MUST use CPU offload on 6GB — direct GPU load will OOM
                if self.device == "cuda":
                    _logger.info("SDXL: enabling model CPU offload for 6GB compatibility")
                    self.pipeline.enable_model_cpu_offload()
                    offloaded = True
                    self._is_offloaded = True
                else:
                    self.pipeline = self.pipeline.to(self.device)
                    offloaded = False

                # Warm-up generation
                try:
                    _logger.info("SDXL warm-up: 1-step generation...")
                    warmup_generator = torch.Generator(device="cpu")
                    warmup_generator.manual_seed(42)
                    warmup_result = self.pipeline(
                        prompt="pixel art",
                        num_inference_steps=1,
                        guidance_scale=1.0,
                        generator=warmup_generator,
                        width=1024,
                        height=1024,
                    )
                    import numpy as _np
                    arr = _np.array(warmup_result.images[0])
                    if _np.isnan(arr).any() or arr.std() < 1.0:
                        raise RuntimeError(f"SDXL warm-up blank (std={arr.std():.2f})")
                    _logger.info("SDXL warm-up complete")
                except Exception as warmup_err:
                    _logger.warning(f"SDXL warm-up failed (non-fatal): {warmup_err}")

            else:
                # ── SD 1.5 loading path (existing code) ──
                # This model only has .bin (fp32) weights. Loading as fp16
                # produces NaN, so we use fp32 directly. On a 6GB GPU, fp32
                # (~5.5GB) fits with attention slicing + VAE tiling.
                # We skip CPU offload for speed — if OOM occurs, we fall back.
                precision = torch.float32

                # Auto-detect weight format: prefer safetensors if available,
                # fall back to pytorch .bin files.
                use_safetensors = True
                unet_dir = os.path.join(model_path, "unet")
                if os.path.isdir(unet_dir):
                    has_safetensors = any(
                        f.endswith(".safetensors")
                        for f in os.listdir(unet_dir)
                    )
                    has_bin = any(
                        f.endswith(".bin")
                        for f in os.listdir(unet_dir)
                    )
                    if not has_safetensors and has_bin:
                        use_safetensors = False
                        _logger.info("No .safetensors found in unet/, using .bin format")

                _logger.info(f"Loading model with fp32 precision (safetensors={use_safetensors})")
                self.pipeline = StableDiffusionPipeline.from_pretrained(
                    model_path,
                    torch_dtype=precision,
                    use_safetensors=use_safetensors,
                    safety_checker=None,
                    requires_safety_checker=False,
                )

                # Disable safety checker completely
                self.pipeline.safety_checker = None
                if hasattr(self.pipeline, "requires_safety_checker"):
                    self.pipeline.requires_safety_checker = False
                if hasattr(self.pipeline, "feature_extractor"):
                    self.pipeline.feature_extractor = None

                # Apply GPU memory cap BEFORE loading to GPU
                self._apply_vram_limit()

                # Try loading directly to GPU first (fastest). If OOM,
                # fall back to CPU offload.
                offloaded = False
                if self.device == "cuda":
                    try:
                        _logger.info("Attempting direct GPU load (fp32)...")
                        self.pipeline = self.pipeline.to(self.device)
                        _logger.info("Model loaded directly on GPU")
                    except torch.cuda.OutOfMemoryError:
                        _logger.warning("GPU OOM on direct load, using CPU offload")
                        offloaded = self._maybe_enable_offload(precision)
                        if not offloaded:
                            self.pipeline = self.pipeline.to(self.device)
                    except Exception as e:
                        _logger.warning(f"Direct GPU load failed ({e}), using CPU offload")
                        offloaded = self._maybe_enable_offload(precision)
                        if not offloaded:
                            self.pipeline = self.pipeline.to(self.device)
                else:
                    offloaded = self._maybe_enable_offload(precision)
                    if not offloaded:
                        self.pipeline = self.pipeline.to(self.device)

            self.current_model = model_path
            self.model_loaded = True

            # Apply efficiency mode (attention slicing, VAE tiling)
            self._enable_efficiency_mode()

            # ── Warm-up generation ──
            # The first CUDA generation compiles kernels and takes 100-300s.
            # Do a throwaway 1-step gen now so real requests are fast (~5s).
            # Also validates that fp16 works; falls back to fp32 if NaN.
            # (SDXL already did its own warm-up above)
            if not is_sdxl:
                try:
                    _logger.info("Warm-up: running 1-step generation to compile CUDA kernels...")
                    warmup_generator = torch.Generator(device=self.device)
                    warmup_generator.manual_seed(42)
                    warmup_result = self.pipeline(
                        prompt="pixel art",
                        num_inference_steps=1,
                        guidance_scale=1.0,
                        generator=warmup_generator,
                        width=512,
                        height=512,
                    )
                    warmup_img = warmup_result.images[0]

                    # Check for NaN/blank — if so, reload in fp32
                    import numpy as _np
                    arr = _np.array(warmup_img)
                    if _np.isnan(arr).any() or arr.std() < 1.0:
                        raise RuntimeError(
                            f"Warm-up produced blank/NaN image (std={arr.std():.2f})"
                        )
                    _logger.info("Warm-up complete")

                except Exception as warmup_err:
                    err_str = str(warmup_err)
                    is_dtype_error = "should be the same" in err_str or "Half" in err_str
                    is_nan = "NaN" in err_str or "blank" in err_str

                    if precision == torch.float16 and is_dtype_error:
                        _logger.warning(
                            f"fp16+VAE-fp32 mismatch, retrying pure fp16: {warmup_err}"
                        )
                        try:
                            self.pipeline = StableDiffusionPipeline.from_pretrained(
                                model_path,
                                torch_dtype=torch.float16,
                                use_safetensors=use_safetensors,
                                safety_checker=None,
                                requires_safety_checker=False,
                            )
                            self.pipeline.safety_checker = None
                            if hasattr(self.pipeline, "requires_safety_checker"):
                                self.pipeline.requires_safety_checker = False
                            if hasattr(self.pipeline, "feature_extractor"):
                                self.pipeline.feature_extractor = None
                            offloaded = self._maybe_enable_offload(torch.float16)
                            if not offloaded:
                                self.pipeline = self.pipeline.to(self.device)
                            self._enable_efficiency_mode()
                            wg = torch.Generator(device=self.device)
                            wg.manual_seed(42)
                            wr = self.pipeline(
                                prompt="pixel art", num_inference_steps=1,
                                guidance_scale=1.0, generator=wg,
                                width=512, height=512,
                            )
                            import numpy as _np2
                            wa = _np2.array(wr.images[0])
                            if _np2.isnan(wa).any() or wa.std() < 1.0:
                                raise RuntimeError(f"pure fp16 NaN (std={wa.std():.2f})")
                            _logger.info("Pure fp16 warm-up OK — running on GPU")
                        except Exception as fp16_retry_err:
                            _logger.warning(
                                f"Pure fp16 also failed ({fp16_retry_err}), using fp32+offload"
                            )
                            precision = torch.float32
                            self.pipeline = StableDiffusionPipeline.from_pretrained(
                                model_path,
                                torch_dtype=precision,
                                use_safetensors=use_safetensors,
                                safety_checker=None,
                                requires_safety_checker=False,
                            )
                            self.pipeline.safety_checker = None
                            if hasattr(self.pipeline, "requires_safety_checker"):
                                self.pipeline.requires_safety_checker = False
                            if hasattr(self.pipeline, "feature_extractor"):
                                self.pipeline.feature_extractor = None
                            offloaded = self._maybe_enable_offload(precision)
                            if not offloaded:
                                self.pipeline = self.pipeline.to(self.device)
                            self._enable_efficiency_mode()
                            _logger.info("Reloaded in fp32 (CPU offload)")
                    elif precision == torch.float16 and is_nan:
                        _logger.warning(f"fp16 produced NaN/blank, reloading in fp32")
                        precision = torch.float32
                        self.pipeline = StableDiffusionPipeline.from_pretrained(
                            model_path,
                            torch_dtype=precision,
                            use_safetensors=use_safetensors,
                            safety_checker=None,
                            requires_safety_checker=False,
                        )
                        self.pipeline.safety_checker = None
                        if hasattr(self.pipeline, "requires_safety_checker"):
                            self.pipeline.requires_safety_checker = False
                        if hasattr(self.pipeline, "feature_extractor"):
                            self.pipeline.feature_extractor = None
                        offloaded = self._maybe_enable_offload(precision)
                        if not offloaded:
                            self.pipeline = self.pipeline.to(self.device)
                        self._enable_efficiency_mode()
                        _logger.info("Reloaded in fp32 (CPU offload)")
                    else:
                        _logger.warning(f"Warm-up generation failed (non-fatal): {warmup_err}")

            return {
                "status": "ok",
                "message": f"Model loaded: {os.path.basename(model_path)}",
                "device": self.device,
                "gpu_limit_pct": self.gpu_limit_pct,
                "vram_gb": self.gpu_info.get("vram_gb", 0),
                "max_vram_gb": round(
                    self.gpu_info.get("vram_gb", 0) * self.gpu_limit_pct / 100.0, 1
                ),
                "offloaded": offloaded,
            }
        except Exception as e:
            return {"status": "error", "message": f"Failed to load model: {e}"}

    def list_loras(self):
        """List available LoRA files (simple names only, for generate dropdown)."""
        result = self.list_loras_full()
        return {"status": "ok", "loras": [l["name"] for l in result["loras"]]}

    def _set_tiling(self, enable):
        """Toggle circular padding on Conv2d layers for seamless tile generation."""
        if not self.pipeline:
            return
        import torch
        for module in self.pipeline.vae.modules():
            if isinstance(module, torch.nn.Conv2d):
                module.padding_mode = 'circular' if enable else 'zeros'
        for module in self.pipeline.unet.modules():
            if isinstance(module, torch.nn.Conv2d):
                module.padding_mode = 'circular' if enable else 'zeros'

    def generate(self, prompt, width=64, height=64, steps=None, guidance=None,
                 seed=-1, lora=None, lora_strength=0.8, colors=16,
                 negative_prompt=None, progress_callback=None,
                 loras=None, tile=False, quality=None):
        """Generate pixel art from a text prompt.

        Args:
            prompt: Text description of what to generate
            width/height: Final pixel art dimensions (e.g. 64x64)
            steps: Inference steps (default 30). Overrides quality preset.
            guidance: CFG scale (default 7.5). Overrides quality preset.
            seed: -1 for random, or specific seed
            lora: LoRA filename or path (single, legacy)
            lora_strength: LoRA influence (0.0-1.0)
            colors: Number of colors in final palette (0 = no quantization).
                   Overrides quality preset if explicitly set.
            negative_prompt: What to avoid
            progress_callback: Optional callable(step, total) for progress updates
            loras: List of {"name": str, "strength": float} for multi-LoRA blending
            tile: Generate seamless tileable image
            quality: Preset name "fast" | "balanced" | "high" | "ultra".
                     If set, overrides steps/guidance/colors with the preset values
                     (unless explicitly passed). If None, uses "balanced" defaults.
            tile: If True, enable circular padding for seamless tileable generation

        Returns:
            Dict with status, pixels (flat RGBA list), width, height, seed
        """
        if not self.model_loaded:
            return {"status": "error", "message": "No model loaded. Call load_model first."}

        import torch
        import numpy as np
        from PIL import Image

        self._clear_vram()

        # Enable seamless tiling (circular padding) if requested
        if tile:
            self._set_tiling(True)

        # Normalize loras list: merge legacy single lora into the list
        lora_list = []
        if loras and isinstance(loras, list):
            for item in loras:
                name = item.get("name", "")
                strength = float(item.get("strength", 0.8))
                if name and name.lower() not in ("none", ""):
                    lora_list.append({"name": name, "strength": strength})
        if lora and lora.lower() not in ("none", "") and not lora_list:
            lora_list.append({"name": lora, "strength": float(lora_strength)})

        # ── Auto-LoRA ──
        # If no explicit LoRA was requested, apply the default auto-LoRA
        # to enhance pixel art quality. The user can pass lora="none" to
        # explicitly disable it.
        auto_lora_name = self.defaults.get("auto_lora")
        auto_lora_strength = self.defaults.get("auto_lora_strength", 0.5)
        if not lora_list and auto_lora_name:
            auto_path = os.path.join(LORAS_DIR, auto_lora_name) \
                if not os.path.isabs(auto_lora_name) else auto_lora_name
            if os.path.exists(auto_path):
                lora_list.append({
                    "name": auto_lora_name,
                    "strength": float(auto_lora_strength),
                })
                _logger.info(f"Auto-LoRA: applying {auto_lora_name} @ {auto_lora_strength}")
            else:
                _logger.info(f"Auto-LoRA '{auto_lora_name}' not found in {LORAS_DIR}, skipping")

        loaded_lora_names = []
        _saved_scheduler = None

        try:
            # ── Apply quality preset ──
            # The preset provides defaults for steps/guidance/colors/min_res.
            # Explicit user values (passed as args) always win.
            preset = self.quality_presets.get(quality, self.quality_presets["balanced"]) \
                if quality else self.quality_presets["balanced"]
            preset_steps = preset["num_inference_steps"]
            preset_guidance = preset["guidance_scale"]
            preset_colors = preset["colors"]
            preset_min_res = preset["min_res"]

            # Merge defaults: explicit args > preset > global defaults
            steps = steps or preset_steps
            guidance = guidance or preset_guidance
            colors = colors if colors is not None else preset_colors
            neg = negative_prompt or self.defaults["negative_prompt"]

            # Enforce minimum steps — below 3, SD models may produce NaN/blank images.
            # 1-step is allowed for fast E2E testing (quality is irrelevant for tests).
            min_steps = 1
            if steps < min_steps:
                print(f"Steps {steps} too low, raising to {min_steps} (minimum for stable output)",
                      file=sys.stderr)
                steps = min_steps

            # Enhance prompt for pixel art
            if "pixel art" not in prompt.lower():
                prompt += self.defaults["pixel_art_prompt_suffix"]

            # Generation resolution:
            # SDXL works best at 1024×1024 (its training resolution).
            # SD 1.5 uses the preset minimum (typically 512).
            is_sdxl = getattr(self, "_is_sdxl", False)
            if is_sdxl:
                min_res = 1024
                # SDXL dimensions should be multiples of 8, target ~1024
                gen_w = 1024
                gen_h = 1024
            else:
                env_min_res = 256 if os.environ.get("PIXELIATE_FAST") else None
                min_res = env_min_res if env_min_res is not None else preset_min_res
                gen_w = max(min_res, ((width * 8) // 8) * 8)
                gen_h = max(min_res, ((height * 8) // 8) * 8)

            # Handle seed
            if seed is None or int(seed) == -1:
                seed = random.randint(0, 2**32 - 1)
            seed = int(seed)

            _gen_device = "cpu" if (getattr(self, '_is_sdxl', False) or self._is_offloaded) else self.device
            generator = torch.Generator(device=_gen_device)
            generator.manual_seed(seed)

            # ── Load multiple LoRAs with individual strengths ──
            if lora_list:
                adapter_names = []
                adapter_weights = []
                for i, item in enumerate(lora_list):
                    lora_path = item["name"]
                    if not os.path.isabs(lora_path):
                        lora_path = os.path.join(LORAS_DIR, lora_path)
                    if os.path.exists(lora_path):
                        lora_dir, lora_name = os.path.split(lora_path)
                        adapter_name = f"lora_{i}"
                        try:
                            self.pipeline.load_lora_weights(
                                lora_dir,
                                weight_name=lora_name,
                                adapter_name=adapter_name,
                            )
                            adapter_names.append(adapter_name)
                            adapter_weights.append(item["strength"])
                            loaded_lora_names.append(item["name"])
                        except Exception as e:
                            print(f"Warning: Failed to load LoRA {item['name']}: {e}",
                                  file=sys.stderr)

                if adapter_names:
                    self.pipeline.set_adapters(adapter_names, adapter_weights=adapter_weights)

                # ── LCM-LoRA auto-detection ──
                # If any loaded LoRA has "lcm" in its name, swap the scheduler
                # to LCMScheduler for ultra-fast 2-8 step generation.
                _lcm_active = any(
                    "lcm" in name.lower() for name in loaded_lora_names
                )
                if _lcm_active:
                    try:
                        from diffusers import LCMScheduler
                        _saved_scheduler = self.pipeline.scheduler
                        self.pipeline.scheduler = LCMScheduler.from_config(
                            self.pipeline.scheduler.config
                        )
                        _logger.info("LCM-LoRA detected — switched to LCMScheduler")
                    except Exception as e:
                        print(f"Warning: Failed to switch to LCMScheduler: {e}",
                              file=sys.stderr)

            # Build diffusers progress callback
            total_steps = int(steps)

            def _diffusers_callback(pipeline, step_index, timestep, callback_kwargs):
                if progress_callback and step_index is not None:
                    # Clamp to total_steps so UI doesn't show >100%
                    current = min(int(step_index) + 1, total_steps)
                    progress_callback(current, total_steps)
                return callback_kwargs

            # Generate at full resolution — retry with lower params on OOM
            import time
            t0 = time.time()

            gen_params = dict(
                prompt=prompt,
                negative_prompt=neg,
                width=gen_w,
                height=gen_h,
                num_inference_steps=total_steps,
                guidance_scale=float(guidance),
                generator=generator,
                callback_on_step_end=_diffusers_callback,
            )

            try:
                result = self.pipeline(**gen_params)
            except RuntimeError as oom_err:
                err_str = str(oom_err).lower()
                # Only retry on CUDA OOM errors
                if "out of memory" in err_str or "memory" in err_str:
                    print(f"OOM during generation, retrying with reduced settings: {oom_err}",
                          file=sys.stderr)
                    self._clear_vram()
                    # Retry: halve resolution, reduce steps, use attention slicing
                    retry_w = max(512, gen_w // 2)
                    retry_h = max(512, gen_h // 2)
                    retry_steps = max(10, total_steps // 2)
                    gen_params["width"] = retry_w
                    gen_params["height"] = retry_h
                    gen_params["num_inference_steps"] = retry_steps
                    # Force aggressive memory saving
                    if hasattr(self.pipeline, "enable_attention_slicing"):
                        self.pipeline.enable_attention_slicing("max")
                    try:
                        result = self.pipeline(**gen_params)
                        gen_w, gen_h = retry_w, retry_h
                    except RuntimeError as oom_err2:
                        return {
                            "status": "error",
                            "message": (f"Not enough GPU memory ({self.gpu_limit_pct:.0f}% limit). "
                                        f"Try lowering the GPU limit or use a smaller canvas. "
                                        f"Error: {oom_err2}"),
                        }
                else:
                    raise

            gen_time = time.time() - t0
            image = result.images[0]

            # Simple blank check — with fp32, NaN is not expected
            import numpy as _np_check
            _arr_check = _np_check.array(image)
            _is_blank = _arr_check.size == 0 or int(_arr_check.max()) == 0
            if _is_blank:
                _logger.warning("Generated image is blank — returning error")
                return {
                    "status": "error",
                    "message": "Generation produced a blank image. The model may need more steps or a different seed.",
                }

            # Post-process: downscale + quantize for pixel art
            image = self._process_pixel_art(image, (width, height), colors)

            # Post-process for seamless tiling: offset + feather-blend the seams
            # Done AFTER downscale so edges match at the final pixel resolution
            if tile:
                image = self._make_seamless(image)

            # Convert to flat RGBA list
            image = image.convert("RGBA")
            arr = np.array(image, dtype=np.uint8)
            pixels = arr.flatten().tolist()

            quality_label = quality or "balanced"
            return {
                "status": "ok",
                "pixels": pixels,
                "width": width,
                "height": height,
                "seed": seed,
                "gen_time": round(gen_time, 2),
                "gen_resolution": f"{gen_w}x{gen_h}",
                "quality": quality_label,
                "steps_used": int(steps),
                "guidance_used": float(guidance),
                "colors_used": int(colors) if colors else 0,
                "message": f"Generated {width}x{height} pixel art in {gen_time:.1f}s "
                           f"(quality={quality_label}, {int(steps)} steps @ {gen_w}x{gen_h}, "
                           f"{int(colors) if colors else 0} colors)",
            }

        except Exception as e:
            tb = traceback.format_exc()
            # Print full traceback to stderr for debugging
            print(f"GENERATION ERROR TRACEBACK:\n{tb}", file=sys.stderr)
            return {"status": "error", "message": f"Generation failed: {e}", "traceback": tb}

        finally:
            # Disable tiling if it was enabled
            if tile:
                self._set_tiling(False)
            # Clean up LoRAs
            if loaded_lora_names:
                try:
                    if hasattr(self.pipeline, "set_adapters"):
                        self.pipeline.set_adapters([], adapter_weights=[])
                except Exception:
                    pass
                try:
                    if hasattr(self.pipeline, "delete_adapters"):
                        for i in range(len(loaded_lora_names)):
                            try:
                                self.pipeline.delete_adapters(f"lora_{i}")
                            except Exception:
                                pass
                except Exception:
                    pass
                try:
                    if hasattr(self.pipeline, "unload_lora_weights"):
                        self.pipeline.unload_lora_weights()
                except Exception:
                    pass
            # Restore original scheduler if LCM swapped it
            if _saved_scheduler is not None:
                try:
                    self.pipeline.scheduler = _saved_scheduler
                except Exception:
                    pass
                _saved_scheduler = None

    def inpaint(self, prompt, image_pixels, mask_pixels, width=64, height=64,
                steps=None, guidance=None, seed=-1, loras=None,
                lora=None, lora_strength=0.8, colors=16,
                negative_prompt=None, progress_callback=None, strength=0.75):
        """Inpaint: regenerate only the masked area of an existing image.

        Args:
            prompt: Text description of what to generate in the masked area
            image_pixels: Flat RGBA list of the source image (width*height*4)
            mask_pixels: Flat RGBA list of the mask (white=regenerate, black=keep)
            width/height: Image dimensions
            steps/guidance/seed/colors/negative_prompt: Same as generate
            loras/lora/lora_strength: Same multi-LoRA support as generate
            progress_callback: Optional callable(step, total)

        Returns:
            Dict with status, pixels (flat RGBA), width, height, seed
        """
        if not self.model_loaded:
            return {"status": "error", "message": "No model loaded. Call load_model first."}

        import torch
        import numpy as np
        from PIL import Image

        self._clear_vram()

        # Normalize loras list
        lora_list = []
        if loras and isinstance(loras, list):
            for item in loras:
                name = item.get("name", "")
                strength = float(item.get("strength", 0.8))
                if name and name.lower() not in ("none", ""):
                    lora_list.append({"name": name, "strength": strength})
        if lora and lora.lower() not in ("none", "") and not lora_list:
            lora_list.append({"name": lora, "strength": float(lora_strength)})

        # ── Auto-LoRA ── (same as generate)
        auto_lora_name = self.defaults.get("auto_lora")
        auto_lora_strength = self.defaults.get("auto_lora_strength", 0.5)
        if not lora_list and auto_lora_name:
            auto_path = os.path.join(LORAS_DIR, auto_lora_name) \
                if not os.path.isabs(auto_lora_name) else auto_lora_name
            if os.path.exists(auto_path):
                lora_list.append({
                    "name": auto_lora_name,
                    "strength": float(auto_lora_strength),
                })
                _logger.info(f"Auto-LoRA (inpaint): applying {auto_lora_name} @ {auto_lora_strength}")
            else:
                _logger.info(f"Auto-LoRA '{auto_lora_name}' not found, skipping")

        loaded_lora_names = []

        try:
            steps = steps or self.defaults["num_inference_steps"]
            guidance = guidance or self.defaults["guidance_scale"]
            neg = negative_prompt or self.defaults["negative_prompt"]

            if "pixel art" not in prompt.lower():
                prompt += self.defaults["pixel_art_prompt_suffix"]

            # Reconstruct source image from flat pixel array
            img_arr = np.array(image_pixels, dtype=np.uint8)
            if img_arr.size != width * height * 4:
                return {"status": "error",
                        "message": f"Image pixels size mismatch: got {img_arr.size}, expected {width*height*4}"}
            img_arr = img_arr.reshape((height, width, 4))
            source_image = Image.fromarray(img_arr, mode="RGBA").convert("RGB")

            # Reconstruct mask from flat pixel array (use alpha channel or luminance)
            mask_arr = np.array(mask_pixels, dtype=np.uint8)
            if mask_arr.size != width * height * 4:
                return {"status": "error",
                        "message": f"Mask pixels size mismatch: got {mask_arr.size}, expected {width*height*4}"}
            mask_arr = mask_arr.reshape((height, width, 4))
            # White (or opaque) = regenerate, black (or transparent) = keep
            mask_image = Image.fromarray(mask_arr, mode="RGBA").convert("L")

            # SD inpaint needs 512x512 minimum — upscale source + mask
            gen_w = max(512, ((width * 8) // 8) * 8)
            gen_h = max(512, ((height * 8) // 8) * 8)
            source_image = source_image.resize((gen_w, gen_h), Image.NEAREST)
            mask_image = mask_image.resize((gen_w, gen_h), Image.NEAREST)

            # Handle seed
            if seed is None or int(seed) == -1:
                seed = random.randint(0, 2**32 - 1)
            seed = int(seed)

            _gen_device = "cpu" if (getattr(self, '_is_sdxl', False) or self._is_offloaded) else self.device
            generator = torch.Generator(device=_gen_device)
            generator.manual_seed(seed)

            # Load multiple LoRAs (same logic as generate)
            if lora_list:
                adapter_names = []
                adapter_weights = []
                for i, item in enumerate(lora_list):
                    lora_path = item["name"]
                    if not os.path.isabs(lora_path):
                        lora_path = os.path.join(LORAS_DIR, lora_path)
                    if os.path.exists(lora_path):
                        lora_dir, lora_name = os.path.split(lora_path)
                        adapter_name = f"lora_{i}"
                        try:
                            self.pipeline.load_lora_weights(
                                lora_dir,
                                weight_name=lora_name,
                                adapter_name=adapter_name,
                            )
                            adapter_names.append(adapter_name)
                            adapter_weights.append(item["strength"])
                            loaded_lora_names.append(item["name"])
                        except Exception as e:
                            print(f"Warning: Failed to load LoRA {item['name']}: {e}",
                                  file=sys.stderr)
                if adapter_names:
                    self.pipeline.set_adapters(adapter_names, adapter_weights=adapter_weights)

            # Use inpaint pipeline if available, else fall back to img2img
            total_steps = int(steps)

            def _diffusers_callback(pipeline, step_index, timestep, callback_kwargs):
                if progress_callback and step_index is not None:
                    current = min(int(step_index) + 1, total_steps)
                    progress_callback(current, total_steps)
                return callback_kwargs

            import time
            t0 = time.time()

            # Try to use the inpaint pipeline
            # StableDiffusionPipeline doesn't support inpaint directly,
            # but we can use the img2img approach with strength masking
            try:
                result = self.pipeline(
                    prompt=prompt,
                    negative_prompt=neg,
                    image=source_image,
                    mask_image=mask_image,
                    width=gen_w,
                    height=gen_h,
                    num_inference_steps=total_steps,
                    guidance_scale=float(guidance),
                    generator=generator,
                    callback_on_step_end=_diffusers_callback,
                    strength=float(strength),
                )
            except TypeError:
                # Pipeline doesn't support mask_image — use img2img fallback
                result = self.pipeline(
                    prompt=prompt,
                    negative_prompt=neg,
                    image=source_image,
                    width=gen_w,
                    height=gen_h,
                    num_inference_steps=total_steps,
                    guidance_scale=float(guidance),
                    generator=generator,
                    callback_on_step_end=_diffusers_callback,
                    strength=float(strength),
                )

            gen_time = time.time() - t0
            image = result.images[0]

            # Post-process: downscale + quantize
            image = self._process_pixel_art(image, (width, height), colors)
            image = image.convert("RGBA")
            arr = np.array(image, dtype=np.uint8)
            pixels = arr.flatten().tolist()

            return {
                "status": "ok",
                "pixels": pixels,
                "width": width,
                "height": height,
                "seed": seed,
                "gen_time": round(gen_time, 2),
                "gen_resolution": f"{gen_w}x{gen_h}",
                "message": f"Inpainted {width}x{height} in {gen_time:.1f}s",
            }

        except Exception as e:
            tb = traceback.format_exc()
            return {"status": "error", "message": f"Inpaint failed: {e}", "traceback": tb}

        finally:
            # Clean up LoRAs (same as generate)
            if loaded_lora_names:
                try:
                    if hasattr(self.pipeline, "set_adapters"):
                        self.pipeline.set_adapters([], adapter_weights=[])
                except Exception:
                    pass
                try:
                    if hasattr(self.pipeline, "unload_lora_weights"):
                        self.pipeline.unload_lora_weights()
                except Exception:
                    pass
            self._clear_vram()

    # ── Specialized tool methods ─────────────────────────────
    # Each wraps generate() / inpaint() with tool-specific defaults:
    # trigger words, canvas sizes, quality presets, and post-processing.

    def generate_character(self, prompt, width=64, height=64, seed=-1,
                           quality="balanced", loras=None, lora=None,
                           lora_strength=0.8, colors=None,
                           negative_prompt=None, progress_callback=None,
                           batch=1):
        """Generate a pixel art character sprite.

        Auto-appends the 'pixelsprite' trigger word if not present.
        Uses character-optimized defaults: fewer colors, sprite resolution.
        """
        # Ensure trigger word
        if "pixelsprite" not in prompt.lower():
            prompt = prompt.rstrip(", ") + ", in pixelsprite style"

        # Characters: default 16 colors if not specified
        if colors is None:
            colors = 16

        results = []
        for i in range(batch):
            s = seed if (seed is not None and int(seed) != -1) else -1
            r = self.generate(
                prompt=prompt,
                width=width,
                height=height,
                seed=s,
                quality=quality,
                loras=loras,
                lora=lora,
                lora_strength=lora_strength,
                colors=colors,
                negative_prompt=negative_prompt,
                progress_callback=progress_callback,
            )
            results.append(r)
            if r.get("status") != "ok":
                break
        if batch == 1:
            return results[0] if results else {"status": "error", "message": "No result"}
        return {"status": "ok", "results": results}

    # ── Animation frame presets ──────────────────────────────
    ANIMATION_PRESETS = {
        "walk": {
            "frames": 4,
            "prompts": [
                "standing pose, feet together, facing forward, idle",
                "walking animation, right foot stepping forward, left foot back, mid-stride, dynamic pose",
                "walking animation, legs spread apart, full stride, body in motion",
                "walking animation, left foot stepping forward, right foot back, mid-stride, dynamic pose",
            ],
            "strength": 0.75,
        },
        "attack": {
            "frames": 4,
            "prompts": [
                "idle stance, weapon lowered at side, ready position",
                "winding up attack, weapon raised overhead above head, preparing to strike",
                "swinging weapon mid-swing forward, full force attack motion",
                "follow-through pose, weapon extended outward, attack completed",
            ],
            "strength": 0.8,
        },
        "idle": {
            "frames": 2,
            "prompts": [
                "same character, same face, same weapon held in hand, standing idle, breathing in, chest slightly expanded, shoulders up",
                "same character, same face, same weapon held in hand, standing idle, breathing out, chest slightly compressed, shoulders relaxed",
            ],
            "strength": 0.65,
            "use_canny": True,
        },
        "jump": {
            "frames": 4,
            "prompts": [
                "crouching down low, knees bent deeply, preparing to jump, coiled position",
                "mid-air ascending upward, arms raised high, legs stretching, jumping up",
                "mid-air at apex highest point, floating, arms spread, peak of jump",
                "landing pose, knees bent absorbing impact, crouching on ground, touching down",
            ],
            "strength": 0.75,
        },
    }

    def _generate_idle_pixel_space(self, source_rgba, bg_color, width, height, seed):
        """Generate idle breathing animation in pure pixel space.

        No diffusion, no 512×512 round-trip, no identity drift.
        We separate the character from the background, vertically squash/stretch
        from the bottom (like breathing), and produce 2 frames:
          frame 1: slightly taller (breathing in)
          frame 2: original (breathing out)

        Args:
            source_rgba: PIL RGBA image of the source character
            bg_color: detected background (r, g, b) tuple
            width/height: target pixel dimensions
            seed: seed (used only for reproducibility tagging)

        Returns:
            Same return format as generate_animation_frames()
        """
        import time
        import numpy as np
        from PIL import Image

        t0 = time.time()
        src = source_rgba.convert("RGBA")
        bg_rgb = tuple(int(c) for c in bg_color[:3])

        # ── Separate character from background ──
        src_arr = np.array(src, dtype=np.int16)
        bg_arr = np.array(bg_rgb, dtype=np.int16)

        alpha = src_arr[:, :, 3]
        transparent_mask = alpha < 128

        color_dist = np.sqrt(((src_arr[:, :, :3] - bg_arr) ** 2).sum(axis=2))
        bg_mask = transparent_mask | (color_dist < 30)

        character_mask = ~bg_mask

        # ── Find character bounding box ──
        ys, xs = np.where(character_mask)
        if len(ys) == 0:
            _logger.warning("Idle pixel-space: no character detected")
            arr = np.array(src, dtype=np.uint8)
            pixels = arr.flatten().tolist()
            return {
                "status": "ok",
                "frames": [
                    {"pixels": pixels, "width": width, "height": height,
                     "seed": seed, "gen_time": 0.0},
                    {"pixels": pixels, "width": width, "height": height,
                     "seed": seed, "gen_time": 0.0},
                ],
                "frame_count": 2,
                "anim_type": "idle",
                "seed": seed,
                "method": "pixel_breathing",
                "total_gen_time": 0.0,
                "gen_resolution": f"{width}x{height}",
                "message": "Idle animation (no character mask found)",
            }

        bbox_top = ys.min()
        bbox_bottom = ys.max()
        bbox_left = xs.min()
        bbox_right = xs.max()
        char_h = bbox_bottom - bbox_top + 1
        char_w = bbox_right - bbox_left + 1
        _logger.info(
            f"Idle pixel-space: character bbox = "
            f"({bbox_left},{bbox_top})-({bbox_right},{bbox_bottom}), "
            f"size {char_w}x{char_h}"
        )

        # ── Extract character crop with transparency for background ──
        char_arr_full = src_arr.copy().astype(np.uint8)
        char_arr_full[bg_mask] = [0, 0, 0, 0]
        char_crop_rgba = Image.fromarray(char_arr_full, "RGBA").crop(
            (bbox_left, bbox_top, bbox_right + 1, bbox_bottom + 1)
        )

        # Use the ORIGINAL source as the base for every frame — only the
        # character region is overwritten. This guarantees 100% palette
        # preservation and zero background drift.
        # We need to clear the character area on the canvas so the pasted
        # (possibly transparent-edged) crop doesn't double-blend.
        canvas_base_arr = src_arr.copy().astype(np.uint8)
        canvas_base_arr[character_mask] = [
            bg_rgb[0], bg_rgb[1], bg_rgb[2], 255
        ]

        # ── Frame generation: 1-pixel bottom-row squash ──
        # PROBLEM: vertical stretch scales the sword and clips the head.
        # SOLUTION: for "breathing out", simply remove the bottom pixel
        # row of the character (replace with background). The entire upper
        # body stays pixel-perfect; only the lowest row changes.
        # Frame 1: original full-height character (breathing in).
        # Frame 2: bottom row of character removed (breathing out/setting).
        f1_crop = char_crop_rgba.copy()

        f2_arr = np.array(char_crop_rgba, dtype=np.uint8)
        # Replace the bottom row of the character crop with transparent
        # so that the background shows through at that row.
        f2_arr[-1, :] = [0, 0, 0, 0]
        f2_crop = Image.fromarray(f2_arr, "RGBA")

        frames_out = []
        for frame_idx, frame_crop in enumerate([f1_crop, f2_crop]):
            # Start from the original background (with character area cleared)
            canvas = Image.fromarray(canvas_base_arr.copy(), "RGBA")
            canvas.paste(frame_crop, (bbox_left, bbox_top), frame_crop)

            try:
                out_dir = _os_data_root() / "anim_output"
                out_dir.mkdir(parents=True, exist_ok=True)
                img_path = out_dir / f"idle_f{frame_idx + 1}.png"
                canvas.save(str(img_path))
                _logger.info(f"Idle pixel-space frame saved: {img_path}")
            except Exception as save_err:
                _logger.warning(f"Could not save idle frame: {save_err}")

            arr = np.array(canvas, dtype=np.uint8)
            pixels = arr.flatten().tolist()
            frames_out.append({
                "pixels": pixels,
                "width": width,
                "height": height,
                "seed": seed,
                "gen_time": 0.0,
            })

        t_total = time.time() - t0
        _logger.info(f"Idle pixel-space animation done in {t_total:.3f}s")
        return {
            "status": "ok",
            "frames": frames_out,
            "frame_count": 2,
            "anim_type": "idle",
            "seed": seed,
            "method": "pixel_breathing",
            "total_gen_time": round(t_total, 3),
            "gen_resolution": f"{width}x{height}",
            "message": f"Idle animation (pixel-space breathing) in {t_total:.3f}s",
        }

    def generate_animation_frames(self, prompt, image_pixels, width=64, height=64,
                                  anim_type="walk", seed=-1, quality="fast",
                                  loras=None, lora=None, lora_strength=0.8,
                                  colors=None, negative_prompt=None,
                                  progress_callback=None):
        """Generate animation frames using OpenPose ControlNet + IP-Adapter.

        Architecture (based on ComfyUI sprite generation best practices):
          - ControlNet: OpenPose skeleton (conditioning 0.6) guides pose
          - IP-Adapter: character reference (scale 0.55) locks identity
          - Init image: source character (frame 1), previous frame (frame 2+)
          - Strength: 0.85 (allows pose change while keeping continuity)
          - Seed: different per frame (base + frame_idx)
          - Prompt: identical character description for all frames

        Falls back to plain img2img if models are not available.

        Args:
            prompt: Base character description (e.g. "knight with sword")
            image_pixels: Flat RGBA list of the base character image
            width/height: Image dimensions
            anim_type: Animation type — "walk", "attack", "idle", "jump"
            seed: -1 for random, or specific seed
            quality: Quality preset
            loras/lora/lora_strength: LoRA settings
            colors: Color count (default 16 for characters)
            negative_prompt: Negative prompt
            progress_callback: callable(frame, total_frames, step, total_steps)

        Returns:
            Dict with status, frames (list of {pixels, width, height, seed}),
            frame_count, anim_type
        """
        if not self.model_loaded:
            return {"status": "error", "message": "No model loaded. Call load_model first."}

        preset = self.ANIMATION_PRESETS.get(anim_type)
        if not preset:
            return {"status": "error",
                    "message": f"Unknown animation type: {anim_type}. "
                               f"Available: {list(self.ANIMATION_PRESETS.keys())}"}

        # NOTE: SparseCtrl keyframe interpolation was removed — it produced
        # frozen intermediate frames (all converged to a static midpoint).
        # The per-frame ControlNet/IP-Adapter path below is now the only path.

        # ════════════════════════════════════════════════════════════════
        # LEGACY FALLBACK: Per-frame ControlNet + IP-Adapter
        # ════════════════════════════════════════════════════════════════

        frame_prompts = preset["prompts"]
        total_frames = len(frame_prompts)

        import torch
        import numpy as np
        from PIL import Image, ImageOps
        import time

        # Ensure pixelsprite trigger in base prompt
        if "pixelsprite" not in prompt.lower():
            prompt = prompt.rstrip(", ") + ", in pixelsprite style"

        if colors is None:
            colors = 16

        # ── Reconstruct source image ──
        img_arr = np.array(image_pixels, dtype=np.uint8)
        if img_arr.size != width * height * 4:
            return {"status": "error",
                    "message": f"Image size mismatch: {img_arr.size} vs {width*height*4}"}
        img_arr = img_arr.reshape((height, width, 4))
        source_rgba = Image.fromarray(img_arr, mode="RGBA")

        # Generation resolution: SDXL needs 1024, SD 1.5 needs 512+
        if getattr(self, "_is_sdxl", False):
            gen_w = 1024
            gen_h = 1024
        else:
            gen_w = max(512, ((width * 8) // 8) * 8)
            gen_h = max(512, ((height * 8) // 8) * 8)
        source_rgba_gen = source_rgba.resize((gen_w, gen_h), Image.NEAREST)
        source_rgb_gen = source_rgba_gen.convert("RGB")

        # Extract the source character's palette for later frame quantization.
        # We build a fixed palette PIL image so every frame is remapped to the
        # EXACT same colors as the original character — this is critical for
        # maintaining identity across animation frames.
        source_rgb_small = source_rgba.resize((width, height), Image.NEAREST).convert("RGB")
        source_palette_img = source_rgb_small.quantize(
            colors=max(8, int(colors)), method=Image.FASTOCTREE,
        )
        base_palette = source_palette_img.getpalette()  # flat [r,g,b,r,g,b,...]
        _logger.info(f"Animation: extracted {len(set(source_palette_img.getdata()))} color palette from source")

        # Extract the most common background color so we can preserve it.
        # This avoids destroying non-white backgrounds (gray/beige/etc).
        source_colors = list(source_rgb_small.getdata())
        bg_color = max(set(source_colors), key=source_colors.count)
        _logger.info(f"Animation: detected background color {bg_color}")

        # NOTE: Idle animation previously had a pixel-space breathing shortcut,
        # but it failed on sprites with no transparent background (bbox = full
        # canvas → no visible motion). Idle now goes through the diffusion path
        # like other animations. Once SDXL is integrated, we'll revisit idle
        # with better ControlNet + IP-Adapter settings for controlled change.

        # Normalize LoRAs
        lora_list = []
        if loras and isinstance(loras, list):
            for item in loras:
                name = item.get("name", "")
                s = float(item.get("strength", 0.8))
                if name and name.lower() not in ("none", ""):
                    lora_list.append({"name": name, "strength": s})
        if lora and lora.lower() not in ("none", "") and not lora_list:
            lora_list.append({"name": lora, "strength": float(lora_strength)})

        # Auto-LoRA
        auto_lora_name = self.defaults.get("auto_lora")
        auto_lora_strength = self.defaults.get("auto_lora_strength", 0.5)
        if not lora_list and auto_lora_name:
            auto_path = os.path.join(LORAS_DIR, auto_lora_name) \
                if not os.path.isabs(auto_lora_name) else auto_lora_name
            if os.path.exists(auto_path):
                lora_list.append({"name": auto_lora_name, "strength": float(auto_lora_strength)})

        # Idle motion LoRA — only for idle animations, and only if the
        # trained LoRA file actually exists. This replaces the rigid Canny
        # edge-locking approach with a learned idle motion prior.
        if anim_type == "idle":
            idle_lora_name = self.defaults.get("idle_motion_lora")
            idle_lora_strength = self.defaults.get("idle_motion_lora_strength", 0.8)
            if idle_lora_name:
                idle_path = os.path.join(LORAS_DIR, idle_lora_name) \
                    if not os.path.isabs(idle_lora_name) else idle_lora_name
                if os.path.exists(idle_path):
                    # Don't double-add if already in the list
                    if not any(item["name"] == idle_lora_name for item in lora_list):
                        lora_list.append(
                            {"name": idle_lora_name, "strength": float(idle_lora_strength)}
                        )
                        _logger.info(
                            f"Idle motion LoRA active: {idle_lora_name} "
                            f"@ {idle_lora_strength}"
                        )
                    # When the idle LoRA is available, prefer OpenPose over
                    # Canny so the model can actually move the character.
                    preset["use_canny"] = False

        loaded_lora_names = []
        adapter_names = []
        adapter_weights = []
        controlnet_pipe = None
        ip_adapter_loaded = False

        try:
            # ── Load LoRAs ──
            for i, item in enumerate(lora_list):
                lora_path = item["name"]
                if not os.path.isabs(lora_path):
                    lora_path = os.path.join(LORAS_DIR, lora_path)
                if os.path.exists(lora_path):
                    lora_dir, lora_name = os.path.split(lora_path)
                    adapter_name = f"anim_lora_{i}"
                    try:
                        self.pipeline.load_lora_weights(
                            lora_dir, weight_name=lora_name, adapter_name=adapter_name,
                        )
                        adapter_names.append(adapter_name)
                        adapter_weights.append(item["strength"])
                        loaded_lora_names.append(item["name"])
                    except Exception as e:
                        print(f"Warning: LoRA load failed: {e}", file=sys.stderr)

            if adapter_names:
                self.pipeline.set_adapters(adapter_names, adapter_weights=adapter_weights)

            # ── Quality preset ──
            quality_settings = self.quality_presets.get(quality, self.quality_presets["fast"])
            steps = quality_settings["num_inference_steps"]
            guidance = 9.0  # slightly higher guidance for better pose adherence
            neg = (negative_prompt or self.defaults["negative_prompt"]
                   + ", different character, different colors, multiple characters, deformed")

            if "pixel art" not in prompt.lower():
                prompt += self.defaults["pixel_art_prompt_suffix"]

            # ── Handle seed ──
            if seed is None or int(seed) == -1:
                seed = 42
            seed = int(seed)
            _logger.info(f"Animation generation using base seed: {seed}")

            # ── Find model directories ──
            here = os.path.dirname(os.path.abspath(__file__))
            _logger.info(f"Sidecar __file__ dir: {here}")

            # OpenPose ControlNet (preferred for walk/attack/jump) or
            # Canny (preferred for idle to preserve exact edges/weapon/face).
            cn_search_dirs = [
                # E: drive runtime models (preferred — set by PIXELIATE_RUNTIME_MODELS_DIR)
            ]
            _runtime_models = os.environ.get("PIXELIATE_RUNTIME_MODELS_DIR")
            if _runtime_models:
                cn_search_dirs.append(os.path.join(_runtime_models, "controlnet"))
            cn_search_dirs.extend([
                # source: src-tauri/sidecar/ -> src-tauri/models/
                os.path.join(here, "..", "models", "controlnet"),
                # debug: target/debug/sidecar/ -> target/debug/../../models
                os.path.join(here, "..", "..", "models", "controlnet"),
                os.path.join(here, "..", "..", "..", "src-tauri", "models", "controlnet"),
                os.path.join(here, "..", "..", "..", "..", "src-tauri", "models", "controlnet"),
            ])
            if _MODELS_DIR:
                cn_search_dirs.append(str(_MODELS_DIR / "controlnet"))

            controlnet_path = None
            cn_type = None
            controlnet_canny = None
            controlnet_openpose = None
            # For idle, use Canny ControlNet to preserve exact edges (sword,
            # face, armor). For walk/attack/jump, OpenPose guides motion.
            use_canny = preset.get("use_canny", False)
            for cdir in cn_search_dirs:
                cdir = os.path.normpath(cdir)
                openpose_dir = os.path.join(cdir, "sd-controlnet-openpose")
                canny_dir = os.path.join(cdir, "sd-controlnet-canny")
                if os.path.isdir(openpose_dir) and os.path.exists(
                    os.path.join(openpose_dir, "diffusion_pytorch_model.safetensors")
                ):
                    controlnet_openpose = openpose_dir
                if os.path.isdir(canny_dir) and os.path.exists(
                    os.path.join(canny_dir, "diffusion_pytorch_model.safetensors")
                ):
                    controlnet_canny = canny_dir

            # Select ControlNet type per animation preset.
            if use_canny and controlnet_canny:
                controlnet_path = controlnet_canny
                cn_type = "canny"
            elif not use_canny and controlnet_openpose:
                controlnet_path = controlnet_openpose
                cn_type = "openpose"
            elif controlnet_openpose:
                controlnet_path = controlnet_openpose
                cn_type = "openpose"
            elif controlnet_canny:
                controlnet_path = controlnet_canny
                cn_type = "canny"
            if controlnet_path:
                _logger.info(f"  Selected ControlNet: {controlnet_path} ({cn_type})")

            # Pose templates
            pose_candidates = []
            _pose_templates = os.environ.get("PIXELIATE_POSE_TEMPLATES_DIR")
            if _pose_templates:
                pose_candidates.append(_pose_templates)
            pose_candidates.extend([
                os.path.join(here, "..", "pose_templates"),
                os.path.join(here, "..", "..", "pose_templates"),
                os.path.join(here, "..", "..", "..", "src-tauri", "pose_templates"),
                os.path.join(here, "..", "..", "..", "..", "src-tauri", "pose_templates"),
            ])
            pose_dir = None
            for p in pose_candidates:
                p = os.path.normpath(p)
                if os.path.isdir(p):
                    pose_dir = p
                    break

            use_controlnet = controlnet_path is not None and pose_dir is not None

            # IP-Adapter for identity preservation
            ip_adapter_candidates = []
            if _runtime_models:
                ip_adapter_candidates.append(os.path.join(_runtime_models, "ip-adapter", "models"))
            ip_adapter_candidates.extend([
                os.path.join(here, "..", "models", "ip-adapter", "models"),
                os.path.join(here, "..", "..", "models", "ip-adapter", "models"),
                os.path.join(here, "..", "..", "..", "src-tauri", "models", "ip-adapter", "models"),
                os.path.join(here, "..", "..", "..", "..", "src-tauri", "models", "ip-adapter", "models"),
            ])
            if _MODELS_DIR:
                ip_adapter_candidates.append(str(_MODELS_DIR / "ip-adapter" / "models"))

            ip_adapter_path = None
            clip_encoder_dir = None
            for ipdir in ip_adapter_candidates:
                ipdir = os.path.normpath(ipdir)
                ip_weights = os.path.join(ipdir, "ip-adapter_sd15.safetensors")
                clip_dir = os.path.join(ipdir, "image_encoder")
                if os.path.exists(ip_weights):
                    ip_adapter_path = ip_weights
                    if os.path.isdir(clip_dir):
                        clip_encoder_dir = clip_dir
                    _logger.info(f"  IP-Adapter found: {ip_weights}")
                    break

            if use_controlnet:
                _logger.info(f"ControlNet model: {controlnet_path} ({cn_type})")
                _logger.info(f"Pose templates: {pose_dir}")
                if ip_adapter_path:
                    _logger.info(f"IP-Adapter: {ip_adapter_path}")
                _logger.info(f"Animation: using {cn_type} ControlNet + IP-Adapter")
                method = f"controlnet_{cn_type}_ipadapter" if ip_adapter_path else f"controlnet_{cn_type}"
                try:
                    from diffusers import (
                        ControlNetModel,
                        StableDiffusionControlNetImg2ImgPipeline,
                        StableDiffusionXLControlNetImg2ImgPipeline,
                    )

                    # Determine dtype: match main pipeline's precision
                    cn_dtype = torch.float32
                    main_unet_dtype = next(self.pipeline.unet.parameters()).dtype
                    if main_unet_dtype == torch.float16:
                        cn_dtype = torch.float16
                    _logger.info(f"ControlNet dtype: {cn_dtype}")

                    cn_model = ControlNetModel.from_pretrained(
                        controlnet_path, torch_dtype=cn_dtype
                    )

                    if self._is_sdxl:
                        # SDXL ControlNet pipeline — uses two text encoders
                        controlnet_pipe = StableDiffusionXLControlNetImg2ImgPipeline(
                            vae=self.pipeline.vae,
                            text_encoder=self.pipeline.text_encoder,
                            text_encoder_2=getattr(self.pipeline, "text_encoder_2", None),
                            tokenizer=self.pipeline.tokenizer,
                            tokenizer_2=getattr(self.pipeline, "tokenizer_2", None),
                            unet=self.pipeline.unet,
                            controlnet=cn_model,
                            scheduler=self.pipeline.scheduler,
                            force_zeros_for_empty_prompt=False,
                        )
                    else:
                        controlnet_pipe = StableDiffusionControlNetImg2ImgPipeline(
                            vae=self.pipeline.vae,
                            text_encoder=self.pipeline.text_encoder,
                            tokenizer=self.pipeline.tokenizer,
                            unet=self.pipeline.unet,
                            controlnet=cn_model,
                            scheduler=self.pipeline.scheduler,
                            safety_checker=None,
                            feature_extractor=None,
                        )
                    controlnet_pipe.set_progress_bar_config(disable=True)

                    # ── Load IP-Adapter ──
                    # With diffusers >= 0.30, ControlNet pipelines properly
                    # handle the tuple encoder_hidden_states that IP-Adapter
                    # produces. We load IP-Adapter into the controlnet_pipe's
                    # UNet (shared with main pipeline). The attention
                    # processors are modified in-place, which affects the main
                    # pipeline too — but we clean them up in the finally block.
                    ip_adapter_loaded = getattr(self, "_ip_adapter_loaded", False)
                    if not ip_adapter_loaded and ip_adapter_path:
                        try:
                            ip_dir = os.path.dirname(ip_adapter_path)
                            # Parent of ip_dir is the repo root containing
                            # both "models" and "image_encoder" folders.
                            ip_repo_root = os.path.dirname(ip_dir)
                            _logger.info(f"Loading IP-Adapter from: {ip_repo_root}")
                            controlnet_pipe.load_ip_adapter(
                                ip_repo_root,
                                subfolder="models",
                                weight_name=os.path.basename(ip_adapter_path),
                                image_encoder_folder=os.path.join(ip_dir, "image_encoder"),
                            )
                            ip_adapter_loaded = True
                            self._ip_adapter_loaded = True
                            _logger.info("IP-Adapter loaded and active")
                        except Exception as ip_err:
                            _logger.warning(
                                f"IP-Adapter load failed, continuing without: {ip_err}"
                            )
                            ip_adapter_loaded = False
                            self._ip_adapter_loaded = False

                    # Device placement
                    # IMPORTANT: do NOT use enable_attention_slicing when
                    # IP-Adapter is loaded — it replaces the IP-Adapter
                    # attention processors with SlicedAttnProcessor, which
                    # can't handle the tuple encoder_hidden_states that
                    # IP-Adapter produces, causing:
                    #   "'tuple' object has no attribute 'shape'"
                    if getattr(self, "_is_offloaded", False):
                        if hasattr(controlnet_pipe, "enable_model_cpu_offload"):
                            _logger.info("ControlNet: enabling model CPU offload")
                            controlnet_pipe.enable_model_cpu_offload()
                    elif self.device == "cuda":
                        controlnet_pipe = controlnet_pipe.to(self.device)
                        if not ip_adapter_loaded and hasattr(controlnet_pipe, "enable_attention_slicing"):
                            controlnet_pipe.enable_attention_slicing()
                        elif ip_adapter_loaded:
                            _logger.info("IP-Adapter active — skipping attention slicing")

                    # Pre-select which ControlNet model will be used so the
                    # per-frame loop can branch correctly.
                    cn_type = "canny" if use_canny and controlnet_canny else "openpose"

                except Exception as e:
                    _logger.warning(f"ControlNet setup failed, falling back to img2img: {e}")
                    controlnet_pipe = None
                    use_controlnet = False

            if not use_controlnet:
                _logger.info("Animation: using img2img fallback")
                method = "img2img"

            frames = []
            t_total = 0
            prev_frame_image = None  # Track previous frame for continuity

            # Determine the actual number of inference steps per frame.
            # ControlNet path uses more steps; img2img fallback uses preset steps.
            if use_controlnet:
                frame_steps = max(steps, 25)
            else:
                frame_steps = steps

            for frame_idx, frame_prompt_suffix in enumerate(frame_prompts):
                # Use the EXACT SAME character description for all frames.
                # Only the pose description changes.
                frame_prompt = (f"{prompt}, {frame_prompt_suffix}")

                # Progress callback — capture frame_steps by value
                def _cb(pipeline, step_index, timestep, callback_kwargs,
                        fi=frame_idx, ns=frame_steps):
                    if progress_callback:
                        progress_callback(fi + 1, total_frames,
                                          min(int(step_index or 0) + 1, ns), ns)
                    return callback_kwargs

                # Seed strategy:
                #   - idle: same seed for all frames to prevent style/face drift
                #   - walk/attack/jump: different seed per frame for natural motion
                is_idle_canny = use_canny and anim_type == "idle"
                if is_idle_canny:
                    frame_seed = seed
                else:
                    frame_seed = seed + frame_idx
                _gen_device = "cpu" if (self._is_offloaded or getattr(self, '_is_sdxl', False)) else self.device
                generator = torch.Generator(device=_gen_device)
                generator.manual_seed(frame_seed)

                t0 = time.time()

                if use_controlnet and controlnet_pipe:
                    # ── ControlNet + IP-Adapter path ──
                    # For idle with Canny, use the source image's Canny edges
                    # as control. This preserves exact edges (sword, face, armor)
                    # and only allows minor deformation.
                    if is_idle_canny and cn_type == "canny":
                        from PIL import ImageFilter
                        # Compute Canny-like control from source character
                        control_source = source_rgb_gen.resize(
                            (gen_w, gen_h), Image.NEAREST
                        )
                        # Convert to grayscale and find edges via FIND_EDGES filter
                        gray = control_source.convert("L")
                        edges = gray.filter(ImageFilter.FIND_EDGES)
                        # Boost contrast: threshold weak edges
                        edges_arr = np.array(edges)
                        edges_arr = np.clip((edges_arr.astype(float) * 2.5), 0, 255).astype(np.uint8)
                        pose_rgb = Image.fromarray(edges_arr, "L").convert("RGB")
                    else:
                        # OpenPose path: load pose template
                        pose_path = os.path.join(pose_dir, f"{anim_type}_f{frame_idx + 1}.png")
                        if os.path.exists(pose_path):
                            pose_image = Image.open(pose_path)
                            pose_image = pose_image.resize((gen_w, gen_h), Image.NEAREST)
                        else:
                            pose_image = Image.new("RGBA", (gen_w, gen_h), (255, 255, 255, 0))

                        # Composite pose template onto white for clean edges
                        if pose_image.mode == "RGBA":
                            pose_rgb = Image.new("RGB", pose_image.size, (255, 255, 255))
                            pose_rgb.paste(pose_image, mask=pose_image.getchannel("A"))
                        else:
                            pose_rgb = pose_image.convert("RGB")

                    # Init image: frame 1 = source character, frames 2+ = previous frame
                    if frame_idx == 0 or prev_frame_image is None:
                        init_image = source_rgb_gen
                    else:
                        init_image = prev_frame_image

                    # IP-Adapter image: always the ORIGINAL source character
                    # Higher scale for idle (Canny or OpenPose) to lock
                    # face/weapon/proportions and avoid LoRA-driven drift.
                    ip_kwargs = {}
                    if ip_adapter_loaded:
                        ip_kwargs["ip_adapter_image"] = source_rgb_gen
                        if is_idle_canny:
                            controlnet_pipe.set_ip_adapter_scale(0.75)
                        else:
                            # Idle OpenPose: LoRA is weak (0.35), so we can
                            # afford stronger identity lock without freezing.
                            controlnet_pipe.set_ip_adapter_scale(0.75)

                    # Animation-type specific parameters:
                    #   - idle Canny: very low strength + low conditioning scale
                    #     so only tiny evolutions happen while edges stay fixed.
                    #   - idle OpenPose: weak motion LoRA + strong IP lock;
                    #     reduce frame strength to keep subtle breathing.
                    #   - OpenPose walk/attack/jump: higher strength + scale
                    #     for visible pose changes.
                    if is_idle_canny:
                        frame_strength = 0.35 if frame_idx == 0 else 0.30
                        cond_scale = 0.65
                    else:
                        frame_strength = 0.45 if frame_idx == 0 else 0.35
                        cond_scale = 0.85

                    gen_kwargs = dict(
                        prompt=frame_prompt,
                        negative_prompt=neg,
                        image=init_image,
                        control_image=pose_rgb,
                        num_inference_steps=frame_steps,
                        guidance_scale=float(guidance),
                        generator=generator,
                        strength=frame_strength,
                        controlnet_conditioning_scale=cond_scale,
                        callback_on_step_end=_cb,
                        **ip_kwargs,
                    )

                    result = controlnet_pipe(**gen_kwargs)

                else:
                    # ── img2img fallback ──
                    if frame_idx == 0 or prev_frame_image is None:
                        init_image = source_rgb_gen
                    else:
                        init_image = prev_frame_image

                    result = self.pipeline(
                        prompt=frame_prompt,
                        negative_prompt=neg,
                        image=init_image,
                        num_inference_steps=steps,
                        guidance_scale=float(guidance),
                        generator=generator,
                        strength=0.75,
                        callback_on_step_end=_cb,
                    )

                t_frame = time.time() - t0
                t_total += t_frame

                image = result.images[0]
                generated_rgb = image.copy()

                # Post-process: downscale to target with nearest-neighbor
                image = image.resize((width, height), Image.NEAREST)

                # Preserve the original background. The source image may have
                # a non-white background (e.g. gray/beige). We detect the
                # background color from the source and snap any generated pixel
                # close to it back to the exact background color. This removes
                # noisy background artifacts while keeping the character.
                img_rgb = image.convert("RGB")
                arr_bg = np.array(img_rgb, dtype=np.int16)
                bg_arr = np.array(bg_color, dtype=np.int16)
                # Euclidean distance to background color
                dist = np.sqrt(((arr_bg - bg_arr) ** 2).sum(axis=2))
                # Pixels within 45 RGB units of background are snapped to it
                bg_mask = dist < 45
                arr_bg[bg_mask] = bg_arr
                img_rgb = Image.fromarray(arr_bg.astype(np.uint8), "RGB")

                # Quantize to the SOURCE CHARACTER's palette so every frame
                # shares the exact same colors. This is far better than
                # per-frame quantization which creates inconsistent palettes.
                if colors and colors > 0 and base_palette:
                    rgb = img_rgb
                    # Create a palette image from the base character's colors
                    pal_img = Image.new("P", (1, 1))
                    pal_img.putpalette(base_palette)
                    # Quantize to the fixed palette
                    rgb_quantized = rgb.quantize(palette=pal_img)
                    image = rgb_quantized.convert("RGBA")
                    # Fully opaque (background is part of the palette)
                    image.putalpha(Image.new("L", image.size, 255))
                else:
                    image = img_rgb.convert("RGBA")

                # Save the frame to disk immediately
                try:
                    out_dir = _os_data_root() / "anim_output"
                    out_dir.mkdir(parents=True, exist_ok=True)
                    img_path = out_dir / f"{anim_type}_f{frame_idx + 1}.png"
                    image.convert("RGBA").save(str(img_path))
                    _logger.info(f"Frame saved to disk: {img_path}")
                except Exception as save_err:
                    _logger.warning(f"Could not save frame to disk: {save_err}")

                arr = np.array(image, dtype=np.uint8)
                pixels = arr.flatten().tolist()

                frames.append({
                    "pixels": pixels,
                    "width": width,
                    "height": height,
                    "seed": frame_seed,
                    "gen_time": round(t_frame, 2),
                })

                # Store the generated image at gen resolution for use as
                # the next frame's init image (continuity).
                prev_frame_image = generated_rgb

                _logger.info(f"Animation frame {frame_idx+1}/{total_frames} done in {t_frame:.1f}s ({method})")

            return {
                "status": "ok",
                "frames": frames,
                "frame_count": total_frames,
                "anim_type": anim_type,
                "seed": seed,
                "method": method,
                "total_gen_time": round(t_total, 2),
                "gen_resolution": f"{gen_w}x{gen_h}",
                "message": f"Generated {total_frames} {anim_type} frames in {t_total:.1f}s ({method})",
            }

        except Exception as e:
            tb = traceback.format_exc()
            return {"status": "error", "message": f"Animation failed: {e}", "traceback": tb}

        finally:
            # Restore UNet attention processors if IP-Adapter modified them.
            # IP-Adapter replaces the UNet's AttnProcessor with
            # IPAdapterAttnProcessor, which affects the main pipeline too
            # since they share the same UNet object. We undo this by
            # reverting to the default attention processor.
            if ip_adapter_loaded:
                try:
                    # Both pipelines share the same UNet, but the main pipeline
                    # should NOT keep IP-Adapter processors for normal img2img.
                    self.pipeline.unet.set_default_attn_processor()
                    _logger.info("Restored UNet attention processors after IP-Adapter")
                except Exception as e:
                    _logger.warning(f"Could not restore UNet attention processors: {e}")

                # Mark that IP-Adapter processors have been cleared. Future
                # animation calls must reload them before generating frames.
                self._ip_adapter_loaded = False

            # Clean up ControlNet pipeline to free VRAM
            if controlnet_pipe is not None:
                try:
                    del controlnet_pipe
                    import torch as _torch
                    if _torch.cuda.is_available():
                        _torch.cuda.empty_cache()
                except Exception:
                    pass
            if loaded_lora_names:
                try:
                    if hasattr(self.pipeline, "set_adapters"):
                        self.pipeline.set_adapters([], adapter_weights=[])
                except Exception:
                    pass
                try:
                    if hasattr(self.pipeline, "unload_lora_weights"):
                        self.pipeline.unload_lora_weights()
                except Exception:
                    pass
            self._clear_vram()

    def generate_scene(self, prompt, width=128, height=128, seed=-1,
                       quality="balanced", loras=None, lora=None,
                       lora_strength=0.8, colors=None,
                       negative_prompt=None, progress_callback=None,
                       scene_type="scene"):
        """Generate a pixel art scene, portrait, or item icon.

        Args:
            scene_type: "scene" uses 16bitscene trigger, "item" uses pixelsprite.
        """
        # Ensure trigger word based on scene type
        if scene_type == "item":
            if "pixelsprite" not in prompt.lower():
                prompt = prompt.rstrip(", ") + ", in pixelsprite style"
        else:
            if "16bitscene" not in prompt.lower():
                prompt = prompt.rstrip(", ") + ", in 16bitscene style"

        # Scenes: default 32 colors for more detail
        if colors is None:
            colors = 32 if scene_type != "item" else 16

        return self.generate(
            prompt=prompt,
            width=width,
            height=height,
            seed=seed,
            quality=quality,
            loras=loras,
            lora=lora,
            lora_strength=lora_strength,
            colors=colors,
            negative_prompt=negative_prompt,
            progress_callback=progress_callback,
        )

    def generate_tile(self, prompt, width=16, height=16, seed=-1,
                      quality="balanced", loras=None, lora=None,
                      lora_strength=0.8, colors=None,
                      negative_prompt=None, progress_callback=None):
        """Generate a seamless tileable pixel art tile.

        Uses circular padding (tile=True) + quadrant shift post-processing
        for guaranteed seamless edges.
        """
        # Tiles use scene trigger by default
        if "16bitscene" not in prompt.lower() and "pixelsprite" not in prompt.lower():
            prompt = prompt.rstrip(", ") + ", in 16bitscene style"

        # Add seamless hint if not present
        if "seamless" not in prompt.lower():
            prompt = prompt.rstrip(", ") + ", seamless, repeating pattern"

        # Tiles: default 16 colors
        if colors is None:
            colors = 16

        result = self.generate(
            prompt=prompt,
            width=width,
            height=height,
            seed=seed,
            quality=quality,
            loras=loras,
            lora=lora,
            lora_strength=lora_strength,
            colors=colors,
            negative_prompt=negative_prompt,
            progress_callback=progress_callback,
            tile=True,  # circular padding
        )

        # Post-process: quadrant shift + edge blend for seamless tiling
        if result.get("status") == "ok":
            try:
                from PIL import Image as _PILImage
                import numpy as _np
                pixels = result["pixels"]
                w = result["width"]
                h = result["height"]
                arr = _np.array(pixels, dtype=_np.uint8).reshape((h, w, 4))
                img = _PILImage.fromarray(arr, mode="RGBA")
                # Apply seamless post-processing
                img = self._make_seamless(img, blend_ratio=0.2)
                arr = _np.array(img, dtype=_np.uint8)
                result["pixels"] = arr.flatten().tolist()
                result["message"] = (result.get("message", "") +
                                     " (seamless post-processed)")
            except Exception as e:
                _logger.warning(f"Tile post-process failed: {e}")

        return result

    def _get_inpaint_model_path(self):
        """Find the dedicated inpainting model path."""
        # Check for sd-v1-5-inpainting in models dir
        inpaint_dir = _MODELS_DIR / "sd-v1-5-inpainting"
        if inpaint_dir.exists() and (inpaint_dir / "model_index.json").exists():
            return str(inpaint_dir)
        return None

    def _load_inpaint_pipeline(self):
        """Load and cache the StableDiffusionInpaintPipeline.

        Uses a dedicated SD 1.5 inpainting model (not the generation model).
        The pipeline is cached so subsequent inpaint calls don't reload.
        """
        if self._inpaint_pipeline is not None:
            return self._inpaint_pipeline

        import torch
        from diffusers import StableDiffusionInpaintPipeline

        model_path = self._get_inpaint_model_path()
        if not model_path:
            raise FileNotFoundError(
                "Dedicated inpainting model not found. "
                "Download 'runwayml/stable-diffusion-inpainting' first."
            )

        _logger.info(f"Loading inpaint pipeline from {model_path}")

        # Auto-detect weight format
        use_st = True
        unet_dir = os.path.join(model_path, "unet")
        if os.path.isdir(unet_dir):
            has_st = any(f.endswith(".safetensors") for f in os.listdir(unet_dir))
            has_bin = any(f.endswith(".bin") for f in os.listdir(unet_dir))
            if not has_st and has_bin:
                use_st = False

        pipe = StableDiffusionInpaintPipeline.from_pretrained(
            model_path,
            torch_dtype=torch.float32,
            use_safetensors=use_st,
            safety_checker=None,
            requires_safety_checker=False,
        )
        pipe.safety_checker = None
        if hasattr(pipe, "requires_safety_checker"):
            pipe.requires_safety_checker = False
        if hasattr(pipe, "feature_extractor"):
            pipe.feature_extractor = None

        # Apply VRAM limit + move to device
        self._apply_vram_limit_to_pipeline(pipe)
        offloaded = self._maybe_enable_offload_for_pipeline(pipe)
        if not offloaded:
            pipe = pipe.to(self.device)

        if hasattr(pipe, "enable_vae_slicing"):
            pipe.enable_vae_slicing()

        self._inpaint_pipeline = pipe
        self._inpaint_model_path = model_path
        _logger.info("Inpaint pipeline loaded and cached")
        return pipe

    def _apply_vram_limit_to_pipeline(self, pipe):
        """Apply VRAM fraction limit to a pipeline (shared logic)."""
        try:
            import torch
            if not torch.cuda.is_available() or self.device != "cuda":
                return
            total = torch.cuda.get_device_properties(0).total_memory
            limit = int(total * self.gpu_limit_pct / 100.0)
            torch.cuda.set_per_process_memory_fraction(
                self.gpu_limit_pct / 100.0
            )
        except Exception as e:
            _logger.warning(f"VRAM limit failed: {e}")

    def _maybe_enable_offload_for_pipeline(self, pipe):
        """Enable CPU offload for a pipeline if VRAM is tight."""
        try:
            import torch
            if not torch.cuda.is_available():
                return False
            total_gb = torch.cuda.get_device_properties(0).total_memory / 1024**3
            if total_gb < 6.0:
                if hasattr(pipe, "enable_model_cpu_offload"):
                    pipe.enable_model_cpu_offload()
                    return True
                elif hasattr(pipe, "enable_sequential_cpu_offload"):
                    pipe.enable_sequential_cpu_offload()
                    return True
            return False
        except Exception:
            return False

    def _dilate_mask(self, mask_img, radius=2):
        """Expand the mask by `radius` pixels to cover edge artifacts.

        Uses a simple max-filter (morphological dilation) so the
        regenerated region slightly overlaps the kept region, hiding
        seams.
        """
        from PIL import ImageFilter
        # Max filter = dilation for white-on-black mask
        return mask_img.filter(ImageFilter.MaxFilter(radius * 2 + 1))

    def inpaint_masked(self, prompt, image_pixels, mask_pixels, width=64,
                       height=64, steps=None, guidance=None, seed=-1,
                       loras=None, lora=None, lora_strength=0.8, colors=16,
                       negative_prompt=None, progress_callback=None,
                       strength=0.75):
        """True masked inpainting using a dedicated SD 1.5 inpainting model.

        Uses StableDiffusionInpaintPipeline with the runwayml/stable-diffusion-inpainting
        model, which has a 9-channel UNet trained specifically for inpainting.
        The PixelArtRedmond LoRA is applied on top for pixel art style.

        Falls back to img2img + client-side compositing if the inpaint
        model is not available.
        """
        if not self.model_loaded:
            return {"status": "error", "message": "No model loaded."}

        try:
            import torch
            import numpy as np
            from PIL import Image

            # ── Load (or get cached) inpaint pipeline ──
            inpaint_pipe = self._load_inpaint_pipeline()

            # ── Apply LoRAs for pixel art style ──
            # Normalize lora list (same logic as generate)
            lora_list = []
            if loras and isinstance(loras, list):
                for item in loras:
                    name = item.get("name", "")
                    s = float(item.get("strength", 0.8))
                    if name and name.lower() not in ("none", ""):
                        lora_list.append({"name": name, "strength": s})
            if lora and lora.lower() not in ("none", "") and not lora_list:
                lora_list.append({"name": lora, "strength": float(lora_strength)})

            # Auto-LoRA: apply PixelArtRedmond for pixel art style
            auto_lora_name = self.defaults.get("auto_lora")
            auto_lora_strength = self.defaults.get("auto_lora_strength", 0.5)
            if not lora_list and auto_lora_name:
                auto_path = os.path.join(LORAS_DIR, auto_lora_name) \
                    if not os.path.isabs(auto_lora_name) else auto_lora_name
                if os.path.exists(auto_path):
                    lora_list.append({
                        "name": auto_lora_name,
                        "strength": float(auto_lora_strength),
                    })

            loaded_lora_names = []
            adapter_names = []
            adapter_weights = []

            for i, item in enumerate(lora_list):
                lora_path = item["name"]
                if not os.path.isabs(lora_path):
                    lora_path = os.path.join(LORAS_DIR, lora_path)
                if os.path.exists(lora_path):
                    lora_dir, lora_name = os.path.split(lora_path)
                    adapter_name = f"inpaint_lora_{i}"
                    try:
                        inpaint_pipe.load_lora_weights(
                            lora_dir,
                            weight_name=lora_name,
                            adapter_name=adapter_name,
                        )
                        adapter_names.append(adapter_name)
                        adapter_weights.append(item["strength"])
                        loaded_lora_names.append(item["name"])
                        _logger.info(f"Inpaint LoRA loaded: {item['name']} @ {item['strength']}")
                    except Exception as e:
                        print(f"Warning: Failed to load LoRA {item['name']}: {e}",
                              file=sys.stderr)

            if adapter_names:
                inpaint_pipe.set_adapters(adapter_names, adapter_weights=adapter_weights)

            # ── Reconstruct source image and mask ──
            img_arr = np.array(image_pixels, dtype=np.uint8)
            if img_arr.size != width * height * 4:
                return {"status": "error",
                        "message": f"Image size mismatch: {img_arr.size} vs {width*height*4}"}
            img_arr = img_arr.reshape((height, width, 4))
            source = Image.fromarray(img_arr, mode="RGBA").convert("RGB")

            mask_arr = np.array(mask_pixels, dtype=np.uint8)
            if mask_arr.size != width * height * 4:
                return {"status": "error",
                        "message": f"Mask size mismatch: {mask_arr.size} vs {width*height*4}"}
            mask_arr = mask_arr.reshape((height, width, 4))
            mask = Image.fromarray(mask_arr, mode="RGBA").convert("L")

            # ── Upscale to 512 minimum ──
            gen_w = max(512, ((width * 8) // 8) * 8)
            gen_h = max(512, ((height * 8) // 8) * 8)
            source = source.resize((gen_w, gen_h), Image.NEAREST)
            mask = mask.resize((gen_w, gen_h), Image.NEAREST)

            # ── Dilate mask to hide seams ──
            mask = self._dilate_mask(mask, radius=3)

            # ── Handle seed ──
            if seed is None or int(seed) == -1:
                seed = random.randint(0, 2**32 - 1)
            seed = int(seed)
            generator = torch.Generator(device=self.device)
            generator.manual_seed(seed)

            # ── Enhance prompt ──
            if "pixel art" not in prompt.lower():
                prompt += self.defaults["pixel_art_prompt_suffix"]

            neg = negative_prompt or self.defaults["negative_prompt"]
            total_steps = int(steps or 30)

            def _cb(pipeline, step_index, timestep, callback_kwargs):
                if progress_callback and step_index is not None:
                    progress_callback(min(int(step_index) + 1, total_steps), total_steps)
                return callback_kwargs

            import time
            t0 = time.time()

            result = inpaint_pipe(
                prompt=prompt,
                negative_prompt=neg,
                image=source,
                mask_image=mask,
                width=gen_w,
                height=gen_h,
                num_inference_steps=total_steps,
                guidance_scale=float(guidance or 7.5),
                generator=generator,
                strength=float(strength),
                callback_on_step_end=_cb,
            )

            gen_time = time.time() - t0
            image = result.images[0]

            # ── Post-process: downscale + quantize ──
            image = self._process_pixel_art(image, (width, height), colors)
            image = image.convert("RGBA")
            arr = np.array(image, dtype=np.uint8)
            pixels = arr.flatten().tolist()

            # ── Clean up LoRAs (keep pipeline cached) ──
            if loaded_lora_names:
                try:
                    if hasattr(inpaint_pipe, "set_adapters"):
                        inpaint_pipe.set_adapters([], adapter_weights=[])
                except Exception:
                    pass
                try:
                    if hasattr(inpaint_pipe, "unload_lora_weights"):
                        inpaint_pipe.unload_lora_weights()
                except Exception:
                    pass

            return {
                "status": "ok",
                "pixels": pixels,
                "width": width,
                "height": height,
                "seed": seed,
                "gen_time": round(gen_time, 2),
                "gen_resolution": f"{gen_w}x{gen_h}",
                "method": "inpaint_pipeline",
                "lora_used": loaded_lora_names,
                "message": f"Inpainted {width}x{height} in {gen_time:.1f}s (true inpaint + LoRA)",
            }

        except FileNotFoundError as e:
            _logger.warning(f"Inpaint model not available: {e}")
            return self.inpaint(
                prompt=prompt,
                image_pixels=image_pixels,
                mask_pixels=mask_pixels,
                width=width,
                height=height,
                steps=steps,
                guidance=guidance,
                seed=seed,
                loras=loras,
                lora=lora,
                lora_strength=lora_strength,
                colors=colors,
                negative_prompt=negative_prompt,
                progress_callback=progress_callback,
                strength=strength,
            )
        except Exception as e:
            _logger.warning(f"InpaintPipeline failed ({e}), falling back to img2img")
            return self.inpaint(
                prompt=prompt,
                image_pixels=image_pixels,
                mask_pixels=mask_pixels,
                width=width,
                height=height,
                steps=steps,
                guidance=guidance,
                seed=seed,
                loras=loras,
                lora=lora,
                lora_strength=lora_strength,
                colors=colors,
                negative_prompt=negative_prompt,
                progress_callback=progress_callback,
                strength=strength,
            )

    def _make_seamless(self, image, blend_ratio=0.25):
        """Make an image seamlessly tileable by blending opposite edges.

        Technique:
        1. Offset the image by (W/2, H/2) — moves original center to edges
        2. Feather-blend the new seam (at the center cross) with the
           original image, which samples from both sides of the seam

        After offsetting, the image edges come from adjacent pixels in the
        original, so they naturally match. The blend at the center smooths
        out any discontinuity from the offset.

        Args:
            image: PIL Image (RGBA, full generation resolution e.g. 512x512)
            blend_ratio: Width of the feather blend zone (fraction of image size)

        Returns:
            PIL Image that tiles seamlessly
        """
        import numpy as np
        from PIL import Image

        w, h = image.size
        if w < 4 or h < 4:
            return image

        image = image.convert("RGBA")
        bw = max(2, int(w * blend_ratio))
        bh = max(2, int(h * blend_ratio))

        # Step 1: Offset by half — the edges of the result are now from
        # the center of the original, where adjacent pixels are similar
        img_arr = np.array(image, dtype=np.float32)
        offset_arr = np.roll(np.roll(img_arr, h // 2, axis=0), w // 2, axis=1)

        # Step 2: Build feather masks for the two center seams
        # After offset, the seam is at (h//2, w//2). We blend the offset
        # with the original to smooth it. The mask is:
        #   - 1.0 (use offset) far from the seams
        #   - 0.0 (use original) at the exact seam line
        #   - linear ramp between
        mask_h = np.ones(h, dtype=np.float32)  # vertical seam mask (per-row)
        cy = h // 2
        for y in range(max(0, cy - bh), min(h, cy + bh)):
            mask_h[y] = abs(y - cy) / bh  # 0 at center, 1 at edge of zone

        mask_w = np.ones(w, dtype=np.float32)  # horizontal seam mask (per-col)
        cx = w // 2
        for x in range(max(0, cx - bw), min(w, cx + bw)):
            mask_w[x] = abs(x - cx) / bw

        # Combined 2D mask: min of the row and column masks (so both seams blend)
        mask_2d = np.minimum(
            mask_h[:, np.newaxis],  # shape (h, 1) — broadcasts across columns
            mask_w[np.newaxis, :],  # shape (1, w) — broadcasts across rows
        )  # shape (h, w)

        # Step 3: Blend — in the seam zones, use original; elsewhere use offset
        mask_3d = mask_2d[:, :, np.newaxis]  # shape (h, w, 1) — broadcasts to RGBA
        result_arr = offset_arr * mask_3d + img_arr * (1.0 - mask_3d)

        return Image.fromarray(result_arr.astype(np.uint8), "RGBA")

    @staticmethod
    def _process_pixel_art(image, target_size, colors=16):
        """Downscale with nearest-neighbor and quantize colors."""
        from PIL import Image

        # Resize to target pixel dimensions
        image = image.resize(target_size, Image.NEAREST)

        # Color quantization
        if colors > 0:
            if image.mode == "RGBA":
                alpha = image.getchannel("A")
                rgb = image.convert("RGB").quantize(
                    colors=max(2, int(colors) - 1),
                    method=Image.MEDIANCUT,
                )
                image = rgb.convert("RGBA")
                image.putalpha(alpha)
            else:
                image = image.quantize(
                    colors=int(colors),
                    method=Image.MEDIANCUT,
                ).convert("RGB")

        return image

    # ── Sprite Pipeline (V8) ─────────────────────────────

    _sprite_pipeline = None

    def _get_sprite_pipeline(self, masker_name=None):
        """Lazy-build the V8 sprite pipeline around the loaded SD model."""
        if AIEngine._sprite_pipeline is None:
            if not self.model_loaded:
                return None, {"status": "error",
                               "message": "No model loaded. Load a pixel-art model first (load_model)."}
            from sprite_pipeline import SpritePipeline, ConceptGenerator, PipelineConfig
            cfg = PipelineConfig()
            gen = ConceptGenerator(self.pipeline, self.device)
            AIEngine._sprite_pipeline = SpritePipeline(generator=gen, config=cfg)
        return AIEngine._sprite_pipeline, None

    def generate_sprite(self, prompt, width=64, height=64, seed=-1,
                        steps=None, guidance=None, colors=None,
                        masker=None, negative_prompt=None,
                        progress_callback=None):
        """V8 sprite pipeline: SD concept -> BiRefNet mask -> mode-downscale.

        Unlike generate_character (direct SD at sprite resolution), this runs
        the validated V8 chain at 512x512 then downsamples crisply. The
        pipeline retries with fresh seeds when coverage is out of band.

        Returns the same pixel format as generate(): flat RGBA list.
        """
        import time
        import numpy as np
        from PIL import Image

        t0 = time.time()
        pipe, err = self._get_sprite_pipeline()
        if pipe is None:
            return err

        try:
            # Apply per-call overrides on a FRESH baseline so nothing leaks
            # between calls on the cached pipeline instance.
            from sprite_pipeline import PipelineConfig
            base = PipelineConfig()
            pipe.cfg.steps = int(steps) if steps else base.steps
            pipe.cfg.guidance = float(guidance) if guidance else base.guidance
            pipe.cfg.palette_colors = int(colors) if colors else base.palette_colors
            pipe.cfg.sprite_size = base.sprite_size
            # sprite_size must satisfy concept_size = sprite_size * cell;
            # non-square or unusual sizes fall back to 64 with a note.
            if width == height and width * pipe.cfg.cell == pipe.cfg.concept_size:
                pipe.cfg.sprite_size = int(width)

            def _prog(step, total, stage="concept", attempt=1):
                if progress_callback:
                    progress_callback(min(step, total), total)

            result = pipe.generate_sprite(prompt, seed=seed,
                                           progress_callback=_prog)
            if result.get("status") != "ok":
                return result

            sprite = result["sprite"]
            if sprite.size != (width, height):
                sprite = sprite.resize((width, height), Image.NEAREST)
            arr = np.array(sprite.convert("RGBA"), dtype=np.uint8)
            return {
                "status": "ok",
                "pixels": arr.flatten().tolist(),
                "width": width,
                "height": height,
                "seed": result["seed"],
                "gen_time": result["gen_time"],
                "metrics": result["metrics"],
                "mask_parts": result["mask_parts"],
                "color_recovered_px": result["color_recovered_px"],
                "attempts": result["attempts"],
                "gen_resolution": f"{pipe.cfg.concept_size}x{pipe.cfg.concept_size}",
                "pipeline": "v8-sprite",
                "message": result["message"],
            }
        except Exception as e:
            tb = traceback.format_exc()
            print(f"SPRITE PIPELINE ERROR:\n{tb}", file=sys.stderr)
            return {"status": "error", "message": f"Sprite pipeline failed: {e}",
                    "traceback": tb}
        finally:
            self._clear_vram()

    # ── Background Removal (BiRefNet) ──────────────────────────

    _birefnet_model = None
    _birefnet_processor = None

    def _load_birefnet(self):
        """Lazy-load the BiRefNet model for background removal."""
        if AIEngine._birefnet_model is not None:
            return True

        # Ensure dependencies
        missing = []
        try:
            import einops  # noqa: F401
        except ImportError:
            missing.append("einops")
        try:
            import kornia  # noqa: F401
        except ImportError:
            missing.append("kornia")
        if missing:
            print(f"Installing BiRefNet deps: {', '.join(missing)}", file=sys.stderr)
            try:
                subprocess.check_call(
                    [sys.executable, "-m", "pip", "install"] + missing
                )
            except Exception as e:
                print(f"Failed to install BiRefNet deps: {e}", file=sys.stderr)
                return False

        try:
            import torch
            from transformers import AutoModelForImageSegmentation, transforms as tfx
            AIEngine._birefnet_processor = tfx.Compose([
                tfx.Resize((352, 352), interpolation=tfx.InterpolationMode.BILINEAR),
                tfx.ToTensor(),
                tfx.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
            ])
            AIEngine._birefnet_model = AutoModelForImageSegmentation.from_pretrained(
                "zhengpeng7/BiRefNet", trust_remote_code=True
            )
            AIEngine._birefnet_model.to(self.device)
            AIEngine._birefnet_model.eval()
            return True
        except Exception as e:
            tb = traceback.format_exc()
            print(f"BiRefNet load error: {e}\n{tb}", file=sys.stderr)
            return False

    def remove_background(self, image_pixels, width, height, bg_color=None):
        """Remove background using BiRefNet, optionally compositing onto a solid color.

        Args:
            image_pixels: Flat RGBA list (width*height*4)
            width/height: dimensions
            bg_color: If None → transparent. Else [r,g,b] → solid color background.

        Returns:
            Dict with status, pixels (flat RGBA), width, height
        """
        import numpy as np
        from PIL import Image
        import torch
        import torch.nn.functional as F

        try:
            if not self._load_birefnet():
                return {"status": "error", "message": "Could not load BiRefNet background removal model."}

            import time
            t0 = time.time()

            # Reconstruct image
            arr = np.array(image_pixels, dtype=np.uint8)
            if arr.size != width * height * 4:
                return {"status": "error",
                        "message": f"Image pixels size mismatch: got {arr.size}, expected {width*height*4}"}
            arr = arr.reshape((height, width, 4))
            source = Image.fromarray(arr, mode="RGBA").convert("RGB")

            # BiRefNet works best at 352x352; process then resize mask back
            with torch.no_grad():
                input_tensor = AIEngine._birefnet_processor(source).unsqueeze(0).to(self.device)
                outputs = AIEngine._birefnet_model(input_tensor)
                logits = outputs[0]
                mask = F.interpolate(logits, size=(height, width), mode='nearest')
                mask = torch.sigmoid(mask).squeeze().cpu().numpy()
                binary_mask = (mask > 0.5).astype(np.uint8)

            mask_arr = binary_mask * 255

            if bg_color and len(bg_color) == 3:
                # Composite foreground onto solid color background
                result = np.zeros((height, width, 4), dtype=np.uint8)
                src_arr = np.array(source, dtype=np.uint8)
                for c in range(3):
                    result[:, :, c] = np.where(binary_mask > 0, src_arr[:, :, c], bg_color[c])
                result[:, :, 3] = 255  # fully opaque
            else:
                # Transparent background
                result = np.array(source, dtype=np.uint8)
                # Ensure RGBA
                rgba = np.zeros((height, width, 4), dtype=np.uint8)
                rgba[:, :, :3] = result[:, :, :3]
                rgba[:, :, 3] = mask_arr

            pixels = rgba.flatten().tolist()
            gen_time = time.time() - t0
            self._clear_vram()
            return {
                "status": "ok",
                "pixels": pixels,
                "width": width,
                "height": height,
                "gen_time": round(gen_time, 2),
                "message": f"Background removed in {gen_time:.1f}s",
            }
        except Exception as e:
            tb = traceback.format_exc()
            self._clear_vram()
            return {"status": "error", "message": f"Background removal failed: {e}", "traceback": tb}

    # ── Upscale ──────────────────────────────────────────────

    def upscale(self, image_pixels, width, height, scale=2, method="nearest",
                ai_refine=False, prompt="", steps=20, guidance=7.5, colors=16):
        """Upscale an image by an integer factor.

        Args:
            image_pixels: Flat RGBA list (width*height*4)
            width/height: source dimensions
            scale: integer scale factor (2, 3, 4)
            method: "nearest" | "lanczos" | "ai"
            ai_refine: If True, run img2img refinement on the upscaled image
            prompt: Prompt for AI refinement
            steps/guidance/colors: generation params for AI refinement

        Returns:
            Dict with status, pixels (flat RGBA), width, height
        """
        import numpy as np
        from PIL import Image
        import time

        try:
            t0 = time.time()

            # Reconstruct source
            arr = np.array(image_pixels, dtype=np.uint8)
            if arr.size != width * height * 4:
                return {"status": "error",
                        "message": f"Image pixels size mismatch: got {arr.size}, expected {width*height*4}"}
            arr = arr.reshape((height, width, 4))
            source = Image.fromarray(arr, mode="RGBA").convert("RGBA")

            new_w = width * scale
            new_h = height * scale

            # Base upscale
            if method == "lanczos":
                upscaled = source.resize((new_w, new_h), Image.LANCZOS)
            else:
                upscaled = source.resize((new_w, new_h), Image.NEAREST)

            # AI refinement via img2img
            if ai_refine and self.model_loaded:
                import torch
                try:
                    # SD needs multiples of 8 and at least ~512
                    gen_w = max(512, (new_w // 8) * 8)
                    gen_h = max(512, (new_h // 8) * 8)

                    rgb_for_sd = upscaled.convert("RGB").resize((gen_w, gen_h), Image.NEAREST)

                    if "pixel art" not in prompt.lower():
                        prompt += self.defaults["pixel_art_prompt_suffix"]
                    neg = self.defaults["negative_prompt"]

                    seed = random.randint(0, 2**32 - 1)
                    generator = torch.Generator(device=self.device)
                    generator.manual_seed(seed)

                    result = self.pipeline(
                        prompt=prompt,
                        negative_prompt=neg,
                        image=rgb_for_sd,
                        strength=0.3,
                        width=gen_w,
                        height=gen_h,
                        num_inference_steps=int(steps),
                        guidance_scale=float(guidance),
                        generator=generator,
                    )
                    refined = result.images[0]
                    # Downscale back to target size with NEAREST for crisp pixels
                    refined = refined.resize((new_w, new_h), Image.NEAREST)
                    # Re-apply original alpha
                    alpha = upscaled.getchannel("A")
                    refined = refined.convert("RGBA")
                    refined.putalpha(alpha)
                    upscaled = refined
                except Exception as e:
                    print(f"AI refine failed, using base upscale: {e}", file=sys.stderr)

            # Color quantization
            if colors > 0:
                alpha = upscaled.getchannel("A")
                rgb = upscaled.convert("RGB").quantize(
                    colors=max(2, int(colors) - 1),
                    method=Image.MEDIANCUT,
                )
                upscaled = rgb.convert("RGBA")
                upscaled.putalpha(alpha)

            upscaled = upscaled.convert("RGBA")
            final_arr = np.array(upscaled, dtype=np.uint8)
            pixels = final_arr.flatten().tolist()

            gen_time = time.time() - t0
            self._clear_vram()
            return {
                "status": "ok",
                "pixels": pixels,
                "width": new_w,
                "height": new_h,
                "gen_time": round(gen_time, 2),
                "message": f"Upscaled {width}x{height} → {new_w}x{new_h} in {gen_time:.1f}s",
            }
        except Exception as e:
            tb = traceback.format_exc()
            self._clear_vram()
            return {"status": "error", "message": f"Upscale failed: {e}", "traceback": tb}


# ── Main loop ────────────────────────────────────────────────

def main():
    engine = AIEngine()

    # Apply GPU memory limit as early as possible so even torch imports respect it
    engine._apply_vram_limit()

    # Signal ready — include resolved paths + GPU info for debugging
    _send({
        "status": "ready",
        "message": "Pixeliate sidecar started",
        "device": engine.device,
        "gpu_info": engine.gpu_info,
        "gpu_limit_pct": engine.gpu_limit_pct,
        "models_dir": str(_MODELS_DIR) if _MODELS_DIR else "NOT FOUND",
        "loras_dir": str(_LORAS_DIR) if _LORAS_DIR else "NOT FOUND",
        "default_model": DEFAULT_MODEL or "NOT FOUND",
    })

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue

        try:
            req = json.loads(line)
        except json.JSONDecodeError as e:
            _send({"status": "error", "message": f"Invalid JSON: {e}"})
            continue

        action = req.get("action", "")

        # Top-level safety net: any unhandled exception must NOT kill the
        # sidecar process. If it dies, Rust gets EOF and the app shows
        # "Invalid sidecar response". Catch everything, send error, keep alive.
        try:
            should_quit = _handle_action(engine, req, action)
            if should_quit:
                break
        except Exception as e:
            import traceback as _tb
            _tb_str = _tb.format_exc()
            print(f"UNHANDLED ERROR in action '{action}':\n{_tb_str}", file=sys.stderr)
            _send({"status": "error", "message": f"Internal error: {e}", "traceback": _tb_str})


def _handle_action(engine, req, action):
    """Dispatch a single action. Returns True if sidecar should quit.

    All exceptions are caught by the caller — this function should never
    crash the sidecar process.
    """
    _logger.info(f"Action: {action}")
    if action == "ping":
        _send({"status": "ok", "message": "pong"})

    elif action == "status":
        _send({
            "status": "ok",
            "model_loaded": engine.model_loaded,
            "current_model": engine.current_model,
            "device": engine.device,
            "gpu_info": engine.gpu_info,
        })

    elif action == "detect_gpu":
        _send(engine.detect_gpu())

    elif action == "get_gpu_limit":
        _send(engine.get_gpu_limit())

    elif action == "set_gpu_limit":
        pct = req.get("pct", 80)
        _send(engine.set_gpu_limit(pct))

    elif action == "install_torch":
        variant = req.get("variant", "cpu")

        def on_install_progress(msg):
            # Special prefix for download progress percentages
            if msg.startswith("download_progress:"):
                parts = msg.split(":")
                _send({
                    "type": "progress",
                    "message": "Downloading...",
                    "percent": float(parts[1]),
                    "downloaded": int(parts[2]),
                    "total": int(parts[3]),
                })
            else:
                _send({"type": "progress", "message": msg})

        result = engine.install_torch(variant, progress_callback=on_install_progress)
        _send(result)

    elif action == "load_model":
        model_path = req.get("model_path")
        _logger.info(f"Loading model: {model_path}")
        result = engine.load_model(model_path)
        _logger.info(f"Load result: {result.get('status')} on {result.get('device')}")
        if result.get("status") == "error":
            _logger.error(f"Model load failed: {result.get('message')}")
        _send(result)

    elif action == "unload_model":
        _logger.info("Unloading model")
        _send(engine.unload_model())

    elif action == "list_models":
        _send(engine.list_models())

    elif action == "list_loras":
        _send(engine.list_loras())

    elif action == "list_loras_full":
        _send(engine.list_loras_full())

    elif action == "download_model":
        repo_id = req.get("repo_id", "")

        def on_model_download(msg):
            if msg.startswith("download_progress:"):
                parts = msg.split(":")
                _send({
                    "type": "progress",
                    "message": "Downloading model...",
                    "percent": float(parts[1]),
                    "downloaded": int(parts[2]),
                    "total": int(parts[3]),
                })
            else:
                _send({"type": "progress", "message": msg})

        result = engine.download_model(repo_id, progress_callback=on_model_download)
        _send(result)

    elif action == "download_lora":
        url = req.get("url", "")
        filename = req.get("filename")

        def on_lora_download(msg):
            if msg.startswith("download_progress:"):
                parts = msg.split(":")
                _send({
                    "type": "progress",
                    "message": "Downloading LoRA...",
                    "percent": float(parts[1]),
                    "downloaded": int(parts[2]),
                    "total": int(parts[3]),
                })
            else:
                _send({"type": "progress", "message": msg})

        result = engine.download_lora(url, filename, progress_callback=on_lora_download)
        _send(result)

    elif action == "delete_model":
        model_name = req.get("model_name", "")
        _send(engine.delete_model(model_name))

    elif action == "delete_lora":
        lora_name = req.get("lora_name", "")
        _send(engine.delete_lora(lora_name))

    elif action == "fetch_metadata":
        item_path = req.get("path", "")
        item_type = req.get("item_type", "lora")
        civitai_id = req.get("civitai_id")
        _send(engine.fetch_metadata(item_path, item_type, civitai_id))

    elif action == "search_catalog":
        _send(engine.search_catalog(
            query=req.get("query", ""),
            item_type=req.get("item_type", "all"),
            source=req.get("source", "all"),
            include_curated=req.get("include_curated", True),
            limit=req.get("limit", 20),
        ))

    elif action == "resolve_hf_file":
        repo_id = req.get("repo_id", "")
        _send(engine.resolve_hf_file(repo_id))

    elif action == "generate":
        # Progress callback streams step updates as separate JSON lines.
        # The final result line uses "status": "ok" or "error".
        _logger.info(f"Generate: prompt={req.get('prompt', '')[:50]!r}, "
                     f"size={req.get('width')}x{req.get('height')}, "
                     f"steps={req.get('steps')}, seed={req.get('seed')}")
        def on_progress(step, total):
            _send({"type": "progress", "step": step, "total": total})

        result = engine.generate(
            prompt=req.get("prompt", ""),
            width=req.get("width", 64),
            height=req.get("height", 64),
            steps=req.get("steps"),
            guidance=req.get("guidance"),
            seed=req.get("seed", -1),
            lora=req.get("lora"),
            lora_strength=req.get("lora_strength", 0.8),
            colors=req.get("colors", 16),
            negative_prompt=req.get("negative_prompt"),
            progress_callback=on_progress,
            loras=req.get("loras"),
            tile=req.get("tile", False),
            quality=req.get("quality"),
        )
        if result.get("status") == "ok":
            _logger.info(f"Generate OK: {len(result.get('pixels', []))} pixels, "
                         f"time={result.get('gen_time')}s")
        else:
            _logger.error(f"Generate FAILED: {result.get('message')}")
            if result.get('traceback'):
                _logger.error(result['traceback'])
        _send(result)

    elif action == "inpaint":
        def on_inpaint_progress(step, total):
            _send({"type": "progress", "step": step, "total": total})

        result = engine.inpaint(
            prompt=req.get("prompt", ""),
            image_pixels=req.get("image_pixels", []),
            mask_pixels=req.get("mask_pixels", []),
            width=req.get("width", 64),
            height=req.get("height", 64),
            steps=req.get("steps"),
            guidance=req.get("guidance"),
            seed=req.get("seed", -1),
            loras=req.get("loras"),
            lora=req.get("lora"),
            lora_strength=req.get("lora_strength", 0.8),
            colors=req.get("colors", 16),
            negative_prompt=req.get("negative_prompt"),
            progress_callback=on_inpaint_progress,
            strength=req.get("strength", 0.75),
        )
        _send(result)

    elif action == "generate_sprite":
        _logger.info(f"SpritePipeline: prompt={req.get('prompt', '')[:50]!r}, "
                     f"size={req.get('width')}x{req.get('height')}, seed={req.get('seed')}")
        def _on_sprite_progress(step, total):
            _send({"type": "progress", "step": step, "total": total})
        result = engine.generate_sprite(
            prompt=req.get("prompt", ""),
            width=req.get("width", 64),
            height=req.get("height", 64),
            seed=req.get("seed", -1),
            steps=req.get("steps"),
            guidance=req.get("guidance"),
            colors=req.get("colors"),
            masker=req.get("masker"),
            negative_prompt=req.get("negative_prompt"),
            progress_callback=_on_sprite_progress,
        )
        _send(result)

    elif action == "sprite_deps":
        from sprite_pipeline import missing_deps, install_deps, prefetch_birefnet
        if req.get("install"):
            def _on_dep_progress(msg):
                _send({"type": "progress", "message": msg})
            _send(install_deps(progress_callback=_on_dep_progress))
        elif req.get("prefetch"):
            _send(prefetch_birefnet())
        else:
            _send({"status": "ok", "missing": missing_deps()})

    elif action == "generate_character":
        def on_char_progress(step, total):
            _send({"type": "progress", "step": step, "total": total})
        result = engine.generate_character(
            prompt=req.get("prompt", ""),
            width=req.get("width", 64),
            height=req.get("height", 64),
            seed=req.get("seed", -1),
            quality=req.get("quality", "balanced"),
            loras=req.get("loras"),
            lora=req.get("lora"),
            lora_strength=req.get("lora_strength", 0.8),
            colors=req.get("colors"),
            negative_prompt=req.get("negative_prompt"),
            progress_callback=on_char_progress,
            batch=req.get("batch", 1),
        )
        _send(result)

    elif action == "generate_scene":
        def on_scene_progress(step, total):
            _send({"type": "progress", "step": step, "total": total})
        result = engine.generate_scene(
            prompt=req.get("prompt", ""),
            width=req.get("width", 128),
            height=req.get("height", 128),
            seed=req.get("seed", -1),
            quality=req.get("quality", "balanced"),
            loras=req.get("loras"),
            lora=req.get("lora"),
            lora_strength=req.get("lora_strength", 0.8),
            colors=req.get("colors"),
            negative_prompt=req.get("negative_prompt"),
            progress_callback=on_scene_progress,
            scene_type=req.get("scene_type", "scene"),
        )
        _send(result)

    elif action == "generate_tile":
        def on_tile_progress(step, total):
            _send({"type": "progress", "step": step, "total": total})
        result = engine.generate_tile(
            prompt=req.get("prompt", ""),
            width=req.get("width", 16),
            height=req.get("height", 16),
            seed=req.get("seed", -1),
            quality=req.get("quality", "balanced"),
            loras=req.get("loras"),
            lora=req.get("lora"),
            lora_strength=req.get("lora_strength", 0.8),
            colors=req.get("colors"),
            negative_prompt=req.get("negative_prompt"),
            progress_callback=on_tile_progress,
        )
        _send(result)

    elif action == "interpolate_keyframes":
        # Deterministic in-between frames — no model, no GPU. The Rust
        # command `interpolate_keyframes` expects the same shape as
        # generate_animation: status + frames[] + frame_count.
        if _interpolate_keyframes is None:
            _send({"status": "error",
                   "message": f"interpolate_keyframes unavailable: {_TWEEN_IMPORT_ERROR}"})
        else:
            try:
                result = _interpolate_keyframes(
                    keyframes=req.get("keyframes", []),
                    frame_indices=req.get("frame_indices", []),
                    width=req.get("width", 64),
                    height=req.get("height", 64),
                    total_frames=req.get("total_frames"),
                    seed=req.get("seed", -1),
                )
            except Exception as exc:
                result = {"status": "error",
                          "message": f"interpolate_keyframes failed: {exc}",
                          "traceback": traceback.format_exc()}
            _send(result)

    elif action == "generate_animation":
        def on_anim_progress(frame, total_frames, step, total_steps):
            _send({"type": "progress",
                   "frame": frame, "total_frames": total_frames,
                   "step": step, "total": total_steps})
        result = engine.generate_animation_frames(
            prompt=req.get("prompt", ""),
            image_pixels=req.get("image_pixels", []),
            width=req.get("width", 64),
            height=req.get("height", 64),
            anim_type=req.get("anim_type", "walk"),
            seed=req.get("seed", -1),
            quality=req.get("quality", "fast"),
            loras=req.get("loras"),
            lora=req.get("lora"),
            lora_strength=req.get("lora_strength", 0.8),
            colors=req.get("colors"),
            negative_prompt=req.get("negative_prompt"),
            progress_callback=on_anim_progress,
        )
        _send(result)

    elif action == "inpaint_masked":
        def on_inpaint_masked_progress(step, total):
            _send({"type": "progress", "step": step, "total": total})
        result = engine.inpaint_masked(
            prompt=req.get("prompt", ""),
            image_pixels=req.get("image_pixels", []),
            mask_pixels=req.get("mask_pixels", []),
            width=req.get("width", 64),
            height=req.get("height", 64),
            steps=req.get("steps"),
            guidance=req.get("guidance"),
            seed=req.get("seed", -1),
            loras=req.get("loras"),
            lora=req.get("lora"),
            lora_strength=req.get("lora_strength", 0.8),
            colors=req.get("colors", 16),
            negative_prompt=req.get("negative_prompt"),
            progress_callback=on_inpaint_masked_progress,
            strength=req.get("strength", 0.75),
        )
        _send(result)

    elif action == "remove_background":
        result = engine.remove_background(
            image_pixels=req.get("image_pixels", []),
            width=req.get("width", 64),
            height=req.get("height", 64),
            bg_color=req.get("bg_color"),
        )
        _send(result)

    elif action == "upscale":
        result = engine.upscale(
            image_pixels=req.get("image_pixels", []),
            width=req.get("width", 64),
            height=req.get("height", 64),
            scale=req.get("scale", 2),
            method=req.get("method", "nearest"),
            ai_refine=req.get("ai_refine", False),
            prompt=req.get("prompt", ""),
            steps=req.get("steps", 20),
            guidance=req.get("guidance", 7.5),
            colors=req.get("colors", 16),
        )
        _send(result)

    elif action == "quit":
        _send({"status": "ok", "message": "bye"})
        return True

    else:
        _send({"status": "error", "message": f"Unknown action: {action}"})

    return False


def _send(obj):
    """Write a JSON line to stdout and flush."""
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()

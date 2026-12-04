// Pixeliate — Tauri backend
// Manages the Python sidecar process and exposes IPC commands to the frontend.

mod http_api;
mod pipeline;

use std::io::{BufRead, BufReader, Read, Write};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use serde::{Deserialize, Serialize};
use tauri::{Emitter, Manager};
use tauri::State;

/// File logger — writes to <data_root>/logs/rust.log
/// Called from eprintln-style logging points.
fn log_file(msg: &str) {
    use std::io::Write;
    if let Some(appdata) = dirs_next::config_dir() {
        let log_dir = appdata.join("Pixeliate").join("logs");
        let _ = std::fs::create_dir_all(&log_dir);
        let log_path = log_dir.join("rust.log");
        if let Ok(mut f) = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(&log_path)
        {
            let timestamp = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_secs())
                .unwrap_or(0);
            let _ = writeln!(f, "[{timestamp}] {msg}");
        }
    }
    eprintln!("{msg}");
}

/// Macro-like helper for logging with context
macro_rules! rust_log {
    ($($arg:tt)*) => {{
        let msg = format!($($arg)*);
        crate::log_file(&msg);
    }};
}

/// Holds the running Python sidecar process.
/// Uses `std::sync::Mutex` so we can move a guard into a background thread.
struct SidecarState {
    child: std::sync::Mutex<Option<Child>>,
}

/// Shared stderr ring buffer, accessible from Tauri commands.
struct StderrState {
    buf: std::sync::Arc<StderrBuffer>,
}

/// Recent stderr lines from the sidecar, kept in a ring buffer so we can
/// include them in error messages.
struct StderrBuffer {
    lines: Mutex<std::collections::VecDeque<String>>,
}

impl StderrBuffer {
    fn new() -> Self {
        Self {
            lines: Mutex::new(std::collections::VecDeque::with_capacity(50)),
        }
    }

    fn push(&self, line: String) {
        if let Ok(mut guard) = self.lines.lock() {
            if guard.len() >= 50 {
                guard.pop_front();
            }
            guard.push_back(line);
        }
    }

    fn recent(&self, count: usize) -> String {
        if let Ok(guard) = self.lines.lock() {
            guard
                .iter()
                .rev()
                .take(count)
                .collect::<Vec<_>>()
                .into_iter()
                .rev()
                .cloned()
                .collect::<Vec<_>>()
                .join("\n")
        } else {
            String::new()
        }
    }
}

/// Spawn a background thread that continuously reads the sidecar's stderr.
/// Each line is: (1) stored in the StderrBuffer for error messages, and
/// (2) emitted as a Tauri event so the frontend can display it.
/// This prevents the OS pipe buffer (~64KB) from filling up and deadlocking
/// the Python sidecar when it tries to write warnings/errors.
fn spawn_stderr_reader(
    stderr: std::process::ChildStderr,
    app: tauri::AppHandle,
    buf: std::sync::Arc<StderrBuffer>,
) {
    std::thread::spawn(move || {
        let reader = BufReader::new(stderr);
        // Rate-limit stderr events: collect lines and emit at most once per 300ms.
        // This prevents event flooding even if diffusers/torch produce many warnings.
        let mut pending_lines: Vec<String> = Vec::new();
        let mut last_flush = std::time::Instant::now();
        for line in reader.lines() {
            match line {
                Ok(text) => {
                    let trimmed = text.trim();
                    if trimmed.is_empty() {
                        continue;
                    }
                    // Filter out tqdm progress bars and diffusers loading bars.
                    // These produce dozens of lines/second and freeze the UI.
                    // They look like: "20%|##  | 1/10 [00:04<00:36, 4.92s/it]"
                    // or: "Loading pipeline components...: 50%|##### | 3/6"
                    if trimmed.contains("|  ")
                        && (trimmed.contains("/it")
                            || trimmed.contains("it/s")
                            || trimmed.contains("s/it"))
                    {
                        // Store in buffer for debugging but DON'T emit to UI
                        buf.push(trimmed.to_string());
                        continue;
                    }
                    // Also filter bare carriage-return progress
                    if trimmed.starts_with(char::is_numeric)
                        && trimmed.contains('%')
                        && trimmed.contains('|')
                    {
                        buf.push(trimmed.to_string());
                        continue;
                    }
                    // Filter other noisy diffusers/torch lines that aren't useful
                    if trimmed.starts_with("Loading pipeline components")
                        || trimmed.contains("iternorm")
                        || trimmed.contains("Fetching")
                    {
                        buf.push(trimmed.to_string());
                        continue;
                    }

                    buf.push(trimmed.to_string());

                    // Rate-limit: accumulate lines, flush every 300ms max
                    pending_lines.push(trimmed.to_string());
                    let elapsed = last_flush.elapsed();
                    if elapsed.as_millis() >= 300 {
                        // Join all pending lines into a single payload
                        let payload = pending_lines.join("\n");
                        let _ = app.emit("sidecar_stderr", &payload);
                        pending_lines.clear();
                        last_flush = std::time::Instant::now();
                    }
                }
                Err(_) => break, // pipe closed — sidecar exited
            }
        }
        // Final flush of any remaining pending lines
        if !pending_lines.is_empty() {
            let payload = pending_lines.join("\n");
            let _ = app.emit("sidecar_stderr", &payload);
        }
    });
}

/// App configuration persisted to disk.
#[derive(Debug, Serialize, Deserialize, Clone)]
struct AppConfig {
    setup_complete: bool,
    torch_variant: String, // "cuda", "directml", "cpu"
    models_dir: String,
    loras_dir: String,
    /// GPU memory cap as a percentage (0–95). 90 by default to avoid
    /// starving the rest of the system during generation.
    #[serde(default = "default_gpu_limit")]
    gpu_limit_pct: u32,
}

/// Hard ceiling for the GPU memory fraction. 100 % starves the Windows
/// display driver and freezes the whole system during generation
/// (pixeliate/AGENTS.md §3).
const MAX_GPU_LIMIT_PCT: u32 = 95;

/// Default GPU memory fraction.
const DEFAULT_GPU_LIMIT_PCT: u32 = 90;

/// Clamp a GPU memory percentage into the allowed range. The ceiling is
/// never 100 — see MAX_GPU_LIMIT_PCT.
fn clamp_gpu_limit(pct: u32) -> u32 {
    pct.clamp(0, MAX_GPU_LIMIT_PCT)
}

fn default_gpu_limit() -> u32 {
    DEFAULT_GPU_LIMIT_PCT
}

/// Returns the OS-appropriate data root for Pixeliate.
/// Windows: %APPDATA%\Pixeliate\  (e.g. C:\Users\Name\AppData\Roaming\Pixeliate)
/// macOS:   ~/Library/Application Support/Pixeliate/
/// Linux:   ~/.local/share/Pixeliate/ (XDG_DATA_HOME if set)
fn app_data_root() -> std::path::PathBuf {
    #[cfg(target_os = "windows")]
    {
        if let Some(appdata) = dirs_next::config_dir() {
            return appdata.join("Pixeliate");
        }
    }
    #[cfg(target_os = "macos")]
    {
        if let Some(support) = dirs_next::data_dir() {
            return support.join("Pixeliate");
        }
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        if let Some(data) = dirs_next::data_dir() {
            return data.join("Pixeliate");
        }
    }
    // Ultimate fallback
    dirs_next::config_dir()
        .unwrap_or_else(|| std::path::PathBuf::from("."))
        .join("Pixeliate")
}

impl AppConfig {
    fn config_path() -> Option<std::path::PathBuf> {
        Some(app_data_root().join("config.json"))
    }

    /// OS-aware default models directory.
    fn default_models_dir() -> String {
        app_data_root().join("models").to_string_lossy().to_string()
    }

    /// OS-aware default LoRAs directory.
    fn default_loras_dir() -> String {
        app_data_root().join("loras").to_string_lossy().to_string()
    }

    fn load() -> Self {
        match Self::config_path() {
            Some(path) if path.exists() => {
                let data = std::fs::read_to_string(&path).unwrap_or_default();
                // Strip UTF-8 BOM if present (e.g. file edited via PowerShell
                // Out-File) — serde_json cannot parse BOM-prefixed input.
                let data = data.trim_start_matches('\u{feff}').to_string();
                let mut config: AppConfig =
                    serde_json::from_str(&data).unwrap_or_else(|_| AppConfig {
                        setup_complete: false,
                        torch_variant: String::new(),
                        models_dir: Self::default_models_dir(),
                        loras_dir: Self::default_loras_dir(),
                        gpu_limit_pct: default_gpu_limit(),
                    });
                // Fill in defaults if empty (for configs saved before paths existed)
                if config.models_dir.is_empty() {
                    config.models_dir = Self::default_models_dir();
                }
                if config.loras_dir.is_empty() {
                    config.loras_dir = Self::default_loras_dir();
                }
                if config.gpu_limit_pct == 0 {
                    config.gpu_limit_pct = default_gpu_limit();
                }
                // A config written before the 95 % ceiling existed may still
                // hold 100 — clamp it so the limit can never reach the driver.
                config.gpu_limit_pct = clamp_gpu_limit(config.gpu_limit_pct);
                config
            }
            _ => Self {
                setup_complete: false,
                torch_variant: String::new(),
                models_dir: Self::default_models_dir(),
                loras_dir: Self::default_loras_dir(),
                gpu_limit_pct: default_gpu_limit(),
            },
        }
    }

    fn save(&self) {
        if let Some(path) = Self::config_path() {
            if let Some(parent) = path.parent() {
                let _ = std::fs::create_dir_all(parent);
            }
            let _ = std::fs::write(&path, serde_json::to_string_pretty(self).unwrap_or_default());
        }
    }

    /// Ensure the models and loras directories exist.
    fn ensure_directories(&self) {
        let _ = std::fs::create_dir_all(&self.models_dir);
        let _ = std::fs::create_dir_all(&self.loras_dir);
    }
}

struct ConfigState {
    config: Mutex<AppConfig>,
}

/// IPC response from the sidecar.
#[derive(Debug, Serialize, Deserialize, Clone)]
struct SidecarResponse {
    #[serde(default)]
    status: String,
    #[serde(default)]
    #[serde(rename = "type")]
    msg_type: String,
    #[serde(default)]
    pixels: Vec<u8>,
    #[serde(default)]
    width: u32,
    #[serde(default)]
    height: u32,
    #[serde(default)]
    seed: i64,
    #[serde(default)]
    message: String,
    #[serde(default)]
    model_loaded: bool,
    #[serde(default)]
    current_model: String,
    #[serde(default)]
    device: String,
    #[serde(default)]
    loras: Vec<String>,
    #[serde(default)]
    step: u32,
    #[serde(default)]
    total: u32,
    #[serde(default)]
    gen_time: f64,
    #[serde(default)]
    gen_resolution: String,
    #[serde(default)]
    frames: Vec<serde_json::Value>,
    #[serde(default)]
    frame_count: u32,
    #[serde(default)]
    anim_type: String,
    #[serde(default)]
    gpu_info: serde_json::Value,
    // Model/LoRA management fields
    #[serde(default)]
    models: Vec<serde_json::Value>,
    #[serde(default)]
    total_size_mb: f64,
    #[serde(default)]
    models_dir: String,
    #[serde(default)]
    loras_dir: String,
    #[serde(default)]
    percent: f64,
    #[serde(default)]
    downloaded: u64,
    #[serde(default)]
    total_bytes: u64,
    #[serde(default)]
    torch_version: String,
    #[serde(default)]
    variant: String,
    #[serde(default)]
    vendor: String,
    #[serde(default)]
    name: String,
    #[serde(default)]
    vram_gb: f64,
    #[serde(default)]
    recommended_variant: String,
    #[serde(default)]
    current_variant: String,
    #[serde(default)]
    path: String,
    #[serde(default)]
    size_mb: f64,
    #[serde(default)]
    items: Vec<serde_json::Value>,
    #[serde(default)]
    count: u32,
    #[serde(default)]
    gpu_limit_pct: Option<f64>,
    #[serde(default)]
    min_gpu_pct: Option<f64>,
}

/// Find the Python sidecar script and the Python executable to run it.
///
/// In dev mode: uses the venv Python at `.pixial/build312/Scripts/python.exe`
/// and the script at `src-tauri/sidecar/sidecar.py`.
///
/// In production (bundled): the script is shipped as a Tauri resource,
/// and we look for a bundled or system Python.
fn get_sidecar_command(app: &tauri::AppHandle, config: Option<&AppConfig>) -> Option<Command> {
    // Resolve the sidecar.py script path
    let script_path = app
        .path()
        .resolve("sidecar/sidecar.py", tauri::path::BaseDirectory::Resource)
        .ok()
        .or_else(|| {
            // Dev fallback: look relative to the Cargo manifest dir
            std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR"))
                .join("sidecar")
                .join("sidecar.py")
                .exists()
                .then(|| {
                    std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR"))
                        .join("sidecar")
                        .join("sidecar.py")
                })
        });

    let script = script_path?;
    if !script.exists() {
        rust_log!("Sidecar script not found at: {:?}", script);
        return None;
    }

    // Try to find a Python executable:
    // 1. Bundled runtime (resource folder/runtime/python.exe, then next to the app exe)
    // 2. Dev venv (debug builds only: a released installer must use its own runtime)
    // 3. System Python
    // Per OS (2026-12-01): python.exe on Windows, python3 on Linux and macOS (system fallback), the venv's
    // Scripts/python.exe or bin/python.
    let os = pipeline::host_os();
    let system_name = pipeline::system_python_name(os);
    let resource_dir = app.path().resource_dir().ok();
    let mut candidates: Vec<std::path::PathBuf> = Vec::new();
    for base in [resource_dir.as_deref()].into_iter().flatten() {
        candidates.push(base.join(pipeline::runtime_interpreter(os)));
    }
    if let Some(exe) = std::env::current_exe().ok().and_then(|exe| exe.parent().map(|p| p.to_path_buf())) {
        candidates.push(exe.join(pipeline::runtime_interpreter(os)));
        candidates.push(exe.join(system_name));      // older Windows layout: python.exe next to the app
    }
    if cfg!(debug_assertions) {
        candidates.push(
            std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR"))
                .parent()
                .and_then(|p| p.parent())
                .map(|p| p.join(".pixial").join("build312").join(pipeline::venv_python_rel(os)))
                .unwrap_or_default(),
        );
    }
    candidates.push(std::path::PathBuf::from(system_name));

    for python in &candidates {
        if python.exists() || python.to_str() == Some(system_name) {
            let mut cmd = Command::new(python);
            cmd.arg(&script);

            // ── Hide the console window on Windows ──
            #[cfg(windows)]
            {
                use std::os::windows::process::CommandExt;
                const CREATE_NO_WINDOW: u32 = 0x08000000;
                cmd.creation_flags(CREATE_NO_WINDOW);
            }

            // ── Set env vars so the Python sidecar finds models/loras ──
            // The config is the single source of truth for these paths.
            if let Some(config) = config {
                if !config.models_dir.is_empty() {
                    cmd.env("PIXELIATE_MODELS_DIR", &config.models_dir);
                }
                if !config.loras_dir.is_empty() {
                    cmd.env("PIXELIATE_LORAS_DIR", &config.loras_dir);
                }
                // GPU memory cap (0-95). Caps PyTorch's per-process memory
                // fraction so the rest of the system stays responsive.
                let gpu_limit = clamp_gpu_limit(config.gpu_limit_pct);
                cmd.env("PIXELIATE_GPU_LIMIT", gpu_limit.to_string());
            }

            rust_log!("Using Python: {:?} with script: {:?}", python, script);
            return Some(cmd);
        }
    }

    rust_log!("No Python executable found!");
    None
}

/// Start the Python sidecar process.
#[tauri::command]
fn start_sidecar(
    app: tauri::AppHandle,
    state: State<SidecarState>,
    config_state: State<ConfigState>,
) -> Result<String, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;

    if guard.is_some() {
        return Ok("Sidecar already running".to_string());
    }

    let config_lock = config_state.config.lock().map_err(|e| e.to_string())?;
    let config = config_lock.clone();
    drop(config_lock);

    let mut cmd =
        get_sidecar_command(&app, Some(&config)).ok_or("Could not find sidecar executable")?;

    cmd.stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    let mut child = cmd.spawn().map_err(|e| format!("Failed to start sidecar: {e}"))?;

    // Read the initial "ready" message
    if let Some(stdout) = child.stdout.as_mut() {
        let mut reader = BufReader::new(stdout);
        let mut ready_line = String::new();
        use std::io::BufRead;
        let _ = reader.read_line(&mut ready_line);
    }

    // Drain stderr to prevent pipe buffer deadlock
    if let Some(stderr) = child.stderr.take() {
        let stderr_state = app.state::<StderrState>();
        spawn_stderr_reader(stderr, app.clone(), stderr_state.buf.clone());
    }

    *guard = Some(child);
    Ok("Sidecar started".to_string())
}

/// Send a generate request to the sidecar and wait for the response.
/// Generate pixel art. ASYNC — returns immediately with a request_id.
/// Generation runs on a background thread so the UI stays responsive.
/// Progress is emitted as `generate_progress` events; the final result is
/// emitted as `generate_result`. Frontend listens for `generate_result`
/// with the matching request_id to receive the pixels.
#[tauri::command]
fn generate_pixel_art(
    app: tauri::AppHandle,
    state: State<'_, SidecarState>,
    prompt: String,
    width: u32,
    height: u32,
    steps: Option<u32>,
    guidance: Option<f64>,
    seed: Option<i64>,
    lora: Option<String>,
    lora_strength: Option<f64>,
    colors: Option<u32>,
    negative_prompt: Option<String>,
    loras: Option<serde_json::Value>,
    tile: Option<bool>,
    quality: Option<String>,
    action: Option<String>,
    scene_type: Option<String>,
    batch: Option<u32>,
) -> Result<String, String> {
    // Generate a unique request ID
    let request_id = format!("gen-{}", std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis())
        .unwrap_or(0));

    let action_name = action.as_deref().unwrap_or("generate");
    rust_log!("IPC generate_pixel_art [{}]: action={} prompt={:?} {}x{} quality={:?} steps={:?} seed={:?}",
              &request_id, action_name, &prompt[..prompt.len().min(40)], width, height, quality, steps, seed);

    let request = serde_json::json!({
        "action": action_name,
        "prompt": prompt,
        "width": width,
        "height": height,
        "steps": steps,
        "guidance": guidance,
        "seed": seed.unwrap_or(-1),
        "lora": lora,
        "lora_strength": lora_strength.unwrap_or(0.8),
        "colors": colors,
        "negative_prompt": negative_prompt,
        "loras": loras,
        "tile": tile.unwrap_or(false),
        "quality": quality,
        "scene_type": scene_type,
        "batch": batch.unwrap_or(1),
    });

    // Quick check: sidecar running?
    {
        let guard = state.child.lock().map_err(|e| e.to_string())?;
        if guard.is_none() {
            return Err("Sidecar not running".to_string());
        }
    }

    // Spawn the generation on a background thread.
    // This frees the UI thread immediately. The lock is held for the
    // duration of generation, but other commands can wait their turn.
    let app_clone = app.clone();
    let request_id_clone = request_id.clone();
    std::thread::spawn(move || {
        let result: Result<SidecarResponse, String> = (|| {
            // Acquire the lock and run the synchronous generation.
            // This blocks THIS thread, not the UI thread.
            let sidecar_state = app_clone.state::<SidecarState>();
            let mut guard = sidecar_state.child.lock()
                .map_err(|e| format!("Lock poisoned: {e}"))?;
            let child = guard.as_mut().ok_or("Sidecar not running")?;
            send_and_receive_with_progress(child, &request, &app_clone, "generate_progress")
        })();

        match &result {
            Ok(r) => rust_log!("generate_pixel_art [{}] result: status={} pixels={}",
                              request_id_clone, r.status, r.pixels.len()),
            Err(e) => rust_log!("generate_pixel_art [{request_id_clone}] ERROR: {e}"),
        }

        // Emit the result as an event with the request_id
        let is_ok = result.is_ok();
        let result_json = serde_json::to_value(result.as_ref().ok())
            .unwrap_or(serde_json::Value::Null);
        let error_json = serde_json::to_value(result.as_ref().err())
            .unwrap_or(serde_json::Value::Null);
        let payload = serde_json::json!({
            "request_id": request_id_clone,
            "ok": is_ok,
            "result": result_json,
            "error": error_json,
        });
        let _ = app_clone.emit("generate_result", &payload);
    });

    Ok(request_id)
}

/// Inpaint: regenerate only the masked area of the current canvas.
/// ASYNC — returns immediately with a request_id.
/// Result is emitted as an `inpaint_result` event. This keeps the UI responsive.
#[tauri::command]
fn inpaint(
    app: tauri::AppHandle,
    state: State<SidecarState>,
    prompt: String,
    image_pixels: Vec<u8>,
    mask_pixels: Vec<u8>,
    width: u32,
    height: u32,
    steps: Option<u32>,
    guidance: Option<f64>,
    seed: Option<i64>,
    lora: Option<String>,
    lora_strength: Option<f64>,
    colors: Option<u32>,
    negative_prompt: Option<String>,
    loras: Option<serde_json::Value>,
    strength: Option<f64>,
    action: Option<String>,
) -> Result<String, String> {
    let request_id = format!("inpaint-{}", std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis())
        .unwrap_or(0));

    let action_name = action.as_deref().unwrap_or("inpaint");
    rust_log!("IPC inpaint [{}]: action={} prompt={:?} {}x{} steps={:?} seed={:?}",
              &request_id, action_name, &prompt[..prompt.len().min(40)], width, height, steps, seed);

    let request = serde_json::json!({
        "action": action_name,
        "prompt": prompt,
        "image_pixels": image_pixels,
        "mask_pixels": mask_pixels,
        "width": width,
        "height": height,
        "steps": steps,
        "guidance": guidance,
        "seed": seed.unwrap_or(-1),
        "lora": lora,
        "lora_strength": lora_strength.unwrap_or(0.8),
        "colors": colors.unwrap_or(16),
        "negative_prompt": negative_prompt,
        "loras": loras,
        "strength": strength.unwrap_or(0.75),
    });

    // Quick check: sidecar running?
    {
        let guard = state.child.lock().map_err(|e| e.to_string())?;
        if guard.is_none() {
            return Err("Sidecar not running".to_string());
        }
    }

    // Spawn on a background thread — same pattern as generate_pixel_art
    let app_clone = app.clone();
    let request_id_clone = request_id.clone();
    std::thread::spawn(move || {
        let result: Result<SidecarResponse, String> = (|| {
            let sidecar_state = app_clone.state::<SidecarState>();
            let mut guard = sidecar_state.child.lock()
                .map_err(|e| format!("Lock poisoned: {e}"))?;
            let child = guard.as_mut().ok_or("Sidecar not running")?;
            send_and_receive_with_progress(child, &request, &app_clone, "inpaint_progress")
        })();

        match &result {
            Ok(r) => rust_log!("inpaint [{}] result: status={} pixels={}",
                              request_id_clone, r.status, r.pixels.len()),
            Err(e) => rust_log!("inpaint [{request_id_clone}] ERROR: {e}"),
        }

        let is_ok = result.is_ok();
        let result_json = serde_json::to_value(result.as_ref().ok())
            .unwrap_or(serde_json::Value::Null);
        let error_json = serde_json::to_value(result.as_ref().err())
            .unwrap_or(serde_json::Value::Null);
        let payload = serde_json::json!({
            "request_id": request_id_clone,
            "ok": is_ok,
            "result": result_json,
            "error": error_json,
        });
        let _ = app_clone.emit("inpaint_result", &payload);
    });

    Ok(request_id)
}

/// Generate animation frames from a base character image. ASYNC — returns
/// immediately with a request_id. Result is emitted as `animation_result`.
#[tauri::command]
fn generate_animation(
    app: tauri::AppHandle,
    state: State<'_, SidecarState>,
    prompt: String,
    image_pixels: Vec<u8>,
    width: u32,
    height: u32,
    anim_type: Option<String>,
    seed: Option<i64>,
    quality: Option<String>,
    loras: Option<serde_json::Value>,
    negative_prompt: Option<String>,
) -> Result<String, String> {
    let request_id = format!("anim-{}", std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis())
        .unwrap_or(0));

    let anim = anim_type.as_deref().unwrap_or("walk");
    rust_log!("IPC generate_animation [{}]: anim={} prompt={:?} {}x{}",
              &request_id, anim, &prompt[..prompt.len().min(40)], width, height);

    let request = serde_json::json!({
        "action": "generate_animation",
        "prompt": prompt,
        "image_pixels": image_pixels,
        "width": width,
        "height": height,
        "anim_type": anim,
        "seed": seed.unwrap_or(-1),
        "quality": quality,
        "loras": loras,
        "negative_prompt": negative_prompt,
    });

    {
        let guard = state.child.lock().map_err(|e| e.to_string())?;
        if guard.is_none() {
            return Err("Sidecar not running".to_string());
        }
    }

    let app_clone = app.clone();
    let request_id_clone = request_id.clone();
    std::thread::spawn(move || {
        let result: Result<SidecarResponse, String> = (|| {
            let sidecar_state = app_clone.state::<SidecarState>();
            let mut guard = sidecar_state.child.lock()
                .map_err(|e| format!("Lock poisoned: {e}"))?;
            let child = guard.as_mut().ok_or("Sidecar not running")?;
            send_and_receive_with_progress(child, &request, &app_clone, "animation_progress")
        })();

        match &result {
            Ok(r) => rust_log!("animation [{}] result: status={} frames={}",
                              request_id_clone, r.status, r.frames.len()),
            Err(e) => rust_log!("animation [{request_id_clone}] ERROR: {e}"),
        }

        let is_ok = result.is_ok();
        let result_json = serde_json::to_value(result.as_ref().ok())
            .unwrap_or(serde_json::Value::Null);
        let error_json = serde_json::to_value(result.as_ref().err())
            .unwrap_or(serde_json::Value::Null);
        let payload = serde_json::json!({
            "request_id": request_id_clone,
            "ok": is_ok,
            "result": result_json,
            "error": error_json,
        });
        let _ = app_clone.emit("animation_result", &payload);
    });

    Ok(request_id)
}

/// Keyframe-conditioned diffusion: generate in-between frames between
/// two or more explicit keyframes. ASYNC — returns immediately with a
/// request_id. Result is emitted as a `keyframe_result` event, progress
/// as `keyframe_progress`.
#[tauri::command]
fn interpolate_keyframes(
    app: tauri::AppHandle,
    state: State<'_, SidecarState>,
    keyframes: Vec<Vec<u8>>,
    frame_indices: Vec<i64>,
    width: u32,
    height: u32,
    total_frames: Option<u32>,
    prompt: Option<String>,
    negative_prompt: Option<String>,
    seed: Option<i64>,
    steps: Option<u32>,
    guidance: Option<f64>,
    colors: Option<u32>,
    snap_threshold: Option<f64>,
) -> Result<String, String> {
    let request_id = format!("kf-{}", std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis())
        .unwrap_or(0));

    let n_keys = keyframes.len();
    rust_log!("IPC interpolate_keyframes [{}]: {} keyframes, indices={:?}, {}x{}, total={:?}",
              &request_id, n_keys, &frame_indices, width, height, total_frames);

    let request = serde_json::json!({
        "action": "interpolate_keyframes",
        "keyframes": keyframes,
        "frame_indices": frame_indices,
        "width": width,
        "height": height,
        "total_frames": total_frames.unwrap_or(16),
        "prompt": prompt.unwrap_or_else(|| "pixel art character, game sprite".to_string()),
        "negative_prompt": negative_prompt,
        "seed": seed.unwrap_or(-1),
        "steps": steps.unwrap_or(25),
        "guidance": guidance.unwrap_or(7.5),
        "colors": colors.unwrap_or(16),
        "snap_threshold": snap_threshold.unwrap_or(60.0),
    });

    {
        let guard = state.child.lock().map_err(|e| e.to_string())?;
        if guard.is_none() {
            return Err("Sidecar not running".to_string());
        }
    }

    let app_clone = app.clone();
    let request_id_clone = request_id.clone();
    std::thread::spawn(move || {
        let result: Result<SidecarResponse, String> = (|| {
            let sidecar_state = app_clone.state::<SidecarState>();
            let mut guard = sidecar_state.child.lock()
                .map_err(|e| format!("Lock poisoned: {e}"))?;
            let child = guard.as_mut().ok_or("Sidecar not running")?;
            send_and_receive_with_progress(child, &request, &app_clone, "keyframe_progress")
        })();

        match &result {
            Ok(r) => rust_log!("keyframe [{}] result: status={} frames={}",
                              request_id_clone, r.status, r.frames.len()),
            Err(e) => rust_log!("keyframe [{request_id_clone}] ERROR: {e}"),
        }

        let is_ok = result.is_ok();
        let result_json = serde_json::to_value(result.as_ref().ok())
            .unwrap_or(serde_json::Value::Null);
        let error_json = serde_json::to_value(result.as_ref().err())
            .unwrap_or(serde_json::Value::Null);
        let payload = serde_json::json!({
            "request_id": request_id_clone,
            "ok": is_ok,
            "result": result_json,
            "error": error_json,
        });
        let _ = app_clone.emit("keyframe_result", &payload);
    });

    Ok(request_id)
}
#[tauri::command]
fn load_model(
    app: tauri::AppHandle,
    state: State<'_, SidecarState>,
    model_path: Option<String>,
) -> Result<String, String> {
    let request_id = format!("load-{}", std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis())
        .unwrap_or(0));

    rust_log!("IPC load_model [{}]: {:?}", &request_id, model_path);

    // Quick check: sidecar running?
    {
        let guard = state.child.lock().map_err(|e| e.to_string())?;
        if guard.is_none() {
            return Err("Sidecar not running".to_string());
        }
    }

    let app_clone = app.clone();
    let request_id_clone = request_id.clone();
    std::thread::spawn(move || {
        let result: Result<SidecarResponse, String> = (|| {
            let sidecar_state = app_clone.state::<SidecarState>();
            let mut guard = sidecar_state.child.lock()
                .map_err(|e| format!("Lock poisoned: {e}"))?;
            let child = guard.as_mut().ok_or("Sidecar not running")?;
            let request = serde_json::json!({
                "action": "load_model",
                "model_path": model_path,
            });
            send_and_receive(child, &request)
        })();

        match &result {
            Ok(r) => rust_log!("load_model [{}] result: status={}", request_id_clone, r.status),
            Err(e) => rust_log!("load_model [{request_id_clone}] ERROR: {e}"),
        }

        let is_ok = result.is_ok();
        let result_json = serde_json::to_value(result.as_ref().ok())
            .unwrap_or(serde_json::Value::Null);
        let error_json = serde_json::to_value(result.as_ref().err())
            .unwrap_or(serde_json::Value::Null);
        let payload = serde_json::json!({
            "request_id": request_id_clone,
            "ok": is_ok,
            "result": result_json,
            "error": error_json,
        });
        let _ = app_clone.emit("load_model_result", &payload);
    });

    Ok(request_id)
}

/// Remove background using BiRefNet.
#[tauri::command]
fn remove_background(
    state: State<SidecarState>,
    image_pixels: Vec<u8>,
    width: u32,
    height: u32,
    bg_color: Option<serde_json::Value>,
) -> Result<SidecarResponse, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;
    let child = guard.as_mut().ok_or("Sidecar not running")?;

    let request = serde_json::json!({
        "action": "remove_background",
        "image_pixels": image_pixels,
        "width": width,
        "height": height,
        "bg_color": bg_color,
    });

    send_and_receive(child, &request)
}

/// Upscale image by integer factor.
#[tauri::command]
fn upscale(
    state: State<SidecarState>,
    image_pixels: Vec<u8>,
    width: u32,
    height: u32,
    scale: Option<u32>,
    method: Option<String>,
    ai_refine: Option<bool>,
    prompt: Option<String>,
    steps: Option<u32>,
    guidance: Option<f64>,
    colors: Option<u32>,
) -> Result<SidecarResponse, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;
    let child = guard.as_mut().ok_or("Sidecar not running")?;

    let request = serde_json::json!({
        "action": "upscale",
        "image_pixels": image_pixels,
        "width": width,
        "height": height,
        "scale": scale.unwrap_or(2),
        "method": method.unwrap_or("nearest".to_string()),
        "ai_refine": ai_refine.unwrap_or(false),
        "prompt": prompt.unwrap_or("".to_string()),
        "steps": steps.unwrap_or(20),
        "guidance": guidance.unwrap_or(7.5),
        "colors": colors.unwrap_or(16),
    });

    send_and_receive(child, &request)
}

/// List available LoRA files.
#[tauri::command]
fn list_loras(state: State<SidecarState>) -> Result<SidecarResponse, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;
    let child = guard.as_mut().ok_or("Sidecar not running")?;

    let request = serde_json::json!({"action": "list_loras"});
    send_and_receive(child, &request)
}

/// List available models with disk usage.
#[tauri::command]
fn list_models(state: State<SidecarState>) -> Result<SidecarResponse, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;
    let child = guard.as_mut().ok_or("Sidecar not running")?;

    let request = serde_json::json!({"action": "list_models"});
    send_and_receive(child, &request)
}

/// List available LoRAs with file sizes.
#[tauri::command]
fn list_loras_full(state: State<SidecarState>) -> Result<SidecarResponse, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;
    let child = guard.as_mut().ok_or("Sidecar not running")?;

    let request = serde_json::json!({"action": "list_loras_full"});
    send_and_receive(child, &request)
}

/// Detect GPU vendor and recommended torch variant.
#[tauri::command]
fn detect_gpu(state: State<SidecarState>) -> Result<SidecarResponse, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;
    let child = guard.as_mut().ok_or("Sidecar not running")?;

    let request = serde_json::json!({"action": "detect_gpu"});
    send_and_receive(child, &request)
}

/// Install or replace torch with a specific variant.
/// Emits "install_progress" events during installation.
#[tauri::command]
fn install_torch(
    app: tauri::AppHandle,
    state: State<SidecarState>,
    variant: String,
) -> Result<SidecarResponse, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;
    let child = guard.as_mut().ok_or("Sidecar not running")?;

    let request = serde_json::json!({"action": "install_torch", "variant": variant});
    send_and_receive_with_progress(child, &request, &app, "install_progress")
}

/// Install the V8 sprite pipeline deps (pip) + prefetch BiRefNet ONNX.
/// Emits "download_progress" events.
#[tauri::command]
fn install_sprite_deps(
    app: tauri::AppHandle,
    state: State<SidecarState>,
) -> Result<SidecarResponse, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;
    let child = guard.as_mut().ok_or("Sidecar not running")?;

    // 1) pip deps
    let req = serde_json::json!({"action": "sprite_deps", "install": true});
    let _ = send_and_receive_with_progress(child, &req, &app, "download_progress")?;

    // 2) BiRefNet ONNX prefetch (~1GB, cached in ~/.u2net)
    let req2 = serde_json::json!({"action": "sprite_deps", "prefetch": true});
    send_and_receive_with_progress(child, &req2, &app, "download_progress")
}

/// Download a model from HuggingFace. Emits "download_progress" events.
#[tauri::command]
fn download_model(
    app: tauri::AppHandle,
    state: State<SidecarState>,
    repo_id: String,
) -> Result<SidecarResponse, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;
    let child = guard.as_mut().ok_or("Sidecar not running")?;

    let request = serde_json::json!({"action": "download_model", "repo_id": repo_id});
    send_and_receive_with_progress(child, &request, &app, "download_progress")
}

/// Download a LoRA from a URL. Emits "download_progress" events.
#[tauri::command]
fn download_lora(
    app: tauri::AppHandle,
    state: State<SidecarState>,
    url: String,
    filename: Option<String>,
) -> Result<SidecarResponse, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;
    let child = guard.as_mut().ok_or("Sidecar not running")?;

    let request = serde_json::json!({"action": "download_lora", "url": url, "filename": filename});
    send_and_receive_with_progress(child, &request, &app, "download_progress")
}

/// Delete a model.
#[tauri::command]
fn delete_model(state: State<SidecarState>, model_name: String) -> Result<SidecarResponse, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;
    let child = guard.as_mut().ok_or("Sidecar not running")?;

    let request = serde_json::json!({"action": "delete_model", "model_name": model_name});
    send_and_receive(child, &request)
}

/// Delete a LoRA.
#[tauri::command]
fn delete_lora(state: State<SidecarState>, lora_name: String) -> Result<SidecarResponse, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;
    let child = guard.as_mut().ok_or("Sidecar not running")?;

    let request = serde_json::json!({"action": "delete_lora", "lora_name": lora_name});
    send_and_receive(child, &request)
}

/// Check if first-run setup is needed.
#[tauri::command]
fn check_setup(state: State<ConfigState>) -> Result<bool, String> {
    let config = state.config.lock().map_err(|e| e.to_string())?;
    Ok(!config.setup_complete)
}

/// Get the current app config.
#[tauri::command]
fn get_config(state: State<ConfigState>) -> Result<AppConfig, String> {
    let config = state.config.lock().map_err(|e| e.to_string())?;
    Ok(config.clone())
}

/// Mark setup as complete and save the chosen torch variant + optional custom paths.
#[tauri::command]
fn complete_setup(
    state: State<ConfigState>,
    torch_variant: String,
    models_dir: Option<String>,
    loras_dir: Option<String>,
) -> Result<AppConfig, String> {
    let mut config = state.config.lock().map_err(|e| e.to_string())?;
    config.setup_complete = true;
    config.torch_variant = torch_variant;
    if let Some(md) = models_dir {
        if !md.is_empty() {
            config.models_dir = md;
        }
    }
    if let Some(ld) = loras_dir {
        if !ld.is_empty() {
            config.loras_dir = ld;
        }
    }
    config.ensure_directories();
    config.save();
    Ok(config.clone())
}

/// Update models/loras directories at any time (not just setup).
#[tauri::command]
fn set_paths(
    state: State<ConfigState>,
    models_dir: Option<String>,
    loras_dir: Option<String>,
) -> Result<AppConfig, String> {
    let mut config = state.config.lock().map_err(|e| e.to_string())?;
    if let Some(md) = models_dir {
        if !md.is_empty() {
            config.models_dir = md;
        }
    }
    if let Some(ld) = loras_dir {
        if !ld.is_empty() {
            config.loras_dir = ld;
        }
    }
    config.ensure_directories();
    config.save();
    Ok(config.clone())
}

/// Get the OS default data root (where Pixeliate stores everything).
#[tauri::command]
fn get_data_root() -> Result<String, String> {
    Ok(app_data_root().to_string_lossy().to_string())
}

/// Fetch metadata (from Civitai/HuggingFace) for a model or LoRA.
#[tauri::command]
fn fetch_metadata(
    state: State<SidecarState>,
    path: String,
    item_type: Option<String>,
    civitai_id: Option<String>,
) -> Result<SidecarResponse, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;
    let child = guard.as_mut().ok_or("Sidecar not running")?;

    let request = serde_json::json!({
        "action": "fetch_metadata",
        "path": path,
        "item_type": item_type.unwrap_or_else(|| "lora".to_string()),
        "civitai_id": civitai_id,
    });

    send_and_receive(child, &request)
}

/// Search the model/LoRA catalog (curated + HuggingFace).
#[tauri::command]
fn search_catalog(
    state: State<SidecarState>,
    query: Option<String>,
    item_type: Option<String>,
    source: Option<String>,
) -> Result<SidecarResponse, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;
    let child = guard.as_mut().ok_or("Sidecar not running")?;

    let request = serde_json::json!({
        "action": "search_catalog",
        "query": query.unwrap_or_default(),
        "item_type": item_type.unwrap_or_else(|| "all".to_string()),
        "source": source.unwrap_or_else(|| "all".to_string()),
    });

    send_and_receive(child, &request)
}

/// Resolve the actual weight file URL from a HuggingFace repo.
#[tauri::command]
fn resolve_hf_file(
    state: State<SidecarState>,
    repo_id: String,
) -> Result<SidecarResponse, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;
    let child = guard.as_mut().ok_or("Sidecar not running")?;

    let request = serde_json::json!({
        "action": "resolve_hf_file",
        "repo_id": repo_id,
    });

    send_and_receive(child, &request)
}

/// Get sidecar status (model loaded, device, etc.)
#[tauri::command]
fn get_sidecar_status(state: State<SidecarState>) -> Result<SidecarResponse, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;
    let child = guard.as_mut().ok_or("Sidecar not running")?;

    let request = serde_json::json!({"action": "status"});
    send_and_receive(child, &request)
}

/// Helper: send a JSON request to the sidecar and read the response.
fn send_and_receive(child: &mut Child, request: &serde_json::Value) -> Result<SidecarResponse, String> {
    // Write to stdin
    if let Some(stdin) = child.stdin.as_mut() {
        let line = serde_json::to_string(request).map_err(|e| e.to_string())?;
        stdin
            .write_all(format!("{line}\n").as_bytes())
            .map_err(|e| format!("Failed to write to sidecar: {e}"))?;
        stdin.flush().map_err(|e| format!("Failed to flush: {e}"))?;
    } else {
        return Err("Sidecar stdin not available".to_string());
    }

    // Read one response line from stdout
    if let Some(stdout) = child.stdout.as_mut() {
        let mut reader = BufReader::new(&mut *stdout);
        let mut line = String::new();
        reader
            .read_line(&mut line)
            .map_err(|e| format!("Failed to read from sidecar: {e}"))?;

        let response: SidecarResponse =
            serde_json::from_str(line.trim())
                .map_err(|e| format!("Invalid sidecar response: {e} — got: {line}"))?;

        Ok(response)
    } else {
        Err("Sidecar stdout not available".to_string())
    }
}

/// Helper: send a request and read lines until the final result.
/// Progress lines (with "type": "progress") are emitted as Tauri events.
fn send_and_receive_with_progress(
    child: &mut Child,
    request: &serde_json::Value,
    app: &tauri::AppHandle,
    event_name: &str,
) -> Result<SidecarResponse, String> {
    // Write to stdin
    if let Some(stdin) = child.stdin.as_mut() {
        let line = serde_json::to_string(request).map_err(|e| e.to_string())?;
        stdin
            .write_all(format!("{line}\n").as_bytes())
            .map_err(|e| format!("Failed to write to sidecar: {e}"))?;
        stdin.flush().map_err(|e| format!("Failed to flush: {e}"))?;
    } else {
        return Err("Sidecar stdin not available".to_string());
    }

    // Read lines until we get the final result (no "type" field = final)
    if let Some(stdout) = child.stdout.as_mut() {
        let mut reader = BufReader::new(&mut *stdout);
        loop {
            let mut line = String::new();
            reader
                .read_line(&mut line)
                .map_err(|e| format!("Failed to read from sidecar: {e}"))?;

            let response: SidecarResponse =
                serde_json::from_str(line.trim())
                    .map_err(|e| format!("Invalid sidecar response: {e} — got: {line}"))?;

            // If this is a progress update, emit an event and keep reading
            if response.msg_type == "progress" {
                let _ = app.emit(event_name, &response);
                continue;
            }

            // This is the final result
            return Ok(response);
        }
    } else {
        Err("Sidecar stdout not available".to_string())
    }
}

/// Stop the sidecar process.
#[tauri::command]
fn stop_sidecar(state: State<SidecarState>) -> Result<String, String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;

    if let Some(mut child) = guard.take() {
        // Try graceful shutdown first
        if let Some(stdin) = child.stdin.as_mut() {
            let _ = writeln!(stdin, r#"{{"action":"quit"}}"#);
            let _ = stdin.flush();
        }
        // Kill if still running
        let _ = child.kill();
        let _ = child.wait();
        Ok("Sidecar stopped".to_string())
    } else {
        Ok("Sidecar not running".to_string())
    }
}

// ════════════════════════════════════════════════════════════
// NATIVE MODEL / LORA MANAGEMENT (no sidecar dependency)
// ════════════════════════════════════════════════════════════

/// Helper: recursively compute directory size in bytes.
fn dir_size_bytes(path: &std::path::Path) -> u64 {
    let mut total = 0u64;
    if path.is_dir() {
        if let Ok(entries) = std::fs::read_dir(path) {
            for entry in entries.flatten() {
                let p = entry.path();
                if p.is_dir() {
                    total += dir_size_bytes(&p);
                } else {
                    total += entry.metadata().map(|m| m.len()).unwrap_or(0);
                }
            }
        }
    }
    total
}

/// Native list_models — scans the models directory directly in Rust.
/// No sidecar required.
#[tauri::command]
fn native_list_models(config_state: State<ConfigState>) -> Result<serde_json::Value, String> {
    let config = config_state.config.lock().map_err(|e| e.to_string())?;
    let models_dir = std::path::PathBuf::from(&config.models_dir);

    let mut models = Vec::new();
    let mut total_bytes = 0u64;

    if models_dir.is_dir() {
        if let Ok(entries) = std::fs::read_dir(&models_dir) {
            let mut dirs: Vec<_> = entries
                .flatten()
                .filter(|e| {
                    e.file_type().map(|ft| ft.is_dir()).unwrap_or(false)
                        && e.path().join("model_index.json").exists()
                })
                .collect();
            dirs.sort_by_key(|e| e.file_name());

            for entry in dirs {
                let path = entry.path();
                let size_bytes = dir_size_bytes(&path);
                total_bytes += size_bytes;
                let size_mb = (size_bytes as f64) / (1024.0 * 1024.0);

                // Read model_index.json for pipeline class
                let pipeline_class = std::fs::read_to_string(path.join("model_index.json"))
                    .ok()
                    .and_then(|s| serde_json::from_str::<serde_json::Value>(&s).ok())
                    .and_then(|v| {
                        v.get("_class_name")
                            .and_then(|c| c.as_str())
                            .map(String::from)
                    })
                    .unwrap_or_else(|| "unknown".to_string());

                models.push(serde_json::json!({
                    "name": entry.file_name().to_string_lossy(),
                    "path": path.to_string_lossy(),
                    "size_mb": (size_mb * 10.0).round() / 10.0,
                    "pipeline_class": pipeline_class,
                    "metadata": null,
                }));
            }
        }
    }

    let total_mb = (total_bytes as f64) / (1024.0 * 1024.0);

    Ok(serde_json::json!({
        "status": "ok",
        "models": models,
        "total_size_mb": (total_mb * 10.0).round() / 10.0,
        "models_dir": models_dir.to_string_lossy(),
    }))
}

/// Native list_loras_full — scans the loras directory directly in Rust.
#[tauri::command]
fn native_list_loras(config_state: State<ConfigState>) -> Result<serde_json::Value, String> {
    let config = config_state.config.lock().map_err(|e| e.to_string())?;
    let loras_dir = std::path::PathBuf::from(&config.loras_dir);

    let mut loras = Vec::new();
    let mut total_bytes = 0u64;

    if loras_dir.is_dir() {
        if let Ok(entries) = std::fs::read_dir(&loras_dir) {
            let mut files: Vec<_> = entries
                .flatten()
                .filter(|e| {
                    if !e.file_type().map(|ft| ft.is_file()).unwrap_or(false) {
                        return false;
                    }
                    let path = e.path();
                    let ext = path.extension().and_then(|x| x.to_str()).unwrap_or("");
                    matches!(ext, "safetensors" | "bin" | "pt")
                })
                .collect();
            files.sort_by_key(|e| e.file_name());

            for entry in files {
                let path = entry.path();
                let size_bytes = entry.metadata().map(|m| m.len()).unwrap_or(0);
                total_bytes += size_bytes;
                let size_mb = (size_bytes as f64) / (1024.0 * 1024.0);

                loras.push(serde_json::json!({
                    "name": entry.file_name().to_string_lossy(),
                    "path": path.to_string_lossy(),
                    "size_mb": (size_mb * 10.0).round() / 10.0,
                    "metadata": null,
                }));
            }
        }
    }

    let total_mb = (total_bytes as f64) / (1024.0 * 1024.0);

    Ok(serde_json::json!({
        "status": "ok",
        "loras": loras,
        "total_size_mb": (total_mb * 10.0).round() / 10.0,
        "loras_dir": loras_dir.to_string_lossy(),
    }))
}

/// Native delete_model — removes a model directory in Rust.
#[tauri::command]
fn native_delete_model(
    config_state: State<ConfigState>,
    model_name: String,
) -> Result<serde_json::Value, String> {
    let config = config_state.config.lock().map_err(|e| e.to_string())?;
    let target = std::path::PathBuf::from(&config.models_dir).join(&model_name);

    if !target.exists() || !target.is_dir() {
        return Ok(serde_json::json!({
            "status": "error",
            "message": format!("Model not found: {}", model_name)
        }));
    }

    // Safety: ensure the target is inside the models directory
    let canonical_models = config.models_dir.clone();
    let canonical_target = target.to_string_lossy().to_string();
    if !canonical_target.starts_with(&canonical_models) {
        return Ok(serde_json::json!({
            "status": "error",
            "message": "Path traversal detected"
        }));
    }

    std::fs::remove_dir_all(&target)
        .map_err(|e| format!("Delete failed: {e}"))?;

    Ok(serde_json::json!({
        "status": "ok",
        "message": format!("Deleted model: {}", model_name)
    }))
}

/// Native delete_lora — removes a LoRA file in Rust.
#[tauri::command]
fn native_delete_lora(
    config_state: State<ConfigState>,
    lora_name: String,
) -> Result<serde_json::Value, String> {
    let config = config_state.config.lock().map_err(|e| e.to_string())?;
    let target = std::path::PathBuf::from(&config.loras_dir).join(&lora_name);

    if !target.exists() {
        return Ok(serde_json::json!({
            "status": "error",
            "message": format!("LoRA not found: {}", lora_name)
        }));
    }

    // Safety: ensure the target is inside the loras directory
    let canonical_loras = config.loras_dir.clone();
    let canonical_target = target.to_string_lossy().to_string();
    if !canonical_target.starts_with(&canonical_loras) {
        return Ok(serde_json::json!({
            "status": "error",
            "message": "Path traversal detected"
        }));
    }

    std::fs::remove_file(&target)
        .map_err(|e| format!("Delete failed: {e}"))?;

    Ok(serde_json::json!({
        "status": "ok",
        "message": format!("Deleted LoRA: {}", lora_name)
    }))
}

/// Set the GPU memory limit (0-95). Persisted to config and forwarded to
/// the Python sidecar (if running) so the change takes effect immediately.
/// The sidecar will enforce its own minimum, so the clamped value may differ.
#[tauri::command]
fn set_gpu_limit(
    state: State<ConfigState>,
    sidecar: State<SidecarState>,
    pct: u32,
) -> Result<serde_json::Value, String> {
    let mut config = state.config.lock().map_err(|e| e.to_string())?;
    let clamped = clamp_gpu_limit(pct);
    config.gpu_limit_pct = clamped;
    config.save();
    // Persist for next launch
    std::env::set_var("PIXELIATE_GPU_LIMIT", clamped.to_string());
    drop(config); // release lock before touching sidecar

    // Forward to running sidecar using the proper request-response pattern.
    // Must read the response to avoid corrupting the stdin/stdout protocol.
    let mut guard = sidecar.child.lock().map_err(|e| e.to_string())?;
    let mut effective_pct: f64 = clamped as f64;
    let mut min_pct: f64 = 20.0;
    let mut sidecar_message = String::new();
    if let Some(child) = guard.as_mut() {
        let request = serde_json::json!({
            "action": "set_gpu_limit",
            "pct": clamped,
        });
        match send_and_receive(child, &request) {
            Ok(resp) => {
                // The sidecar may have clamped pct up to the minimum
                if let Some(p) = resp.gpu_limit_pct {
                    effective_pct = p;
                }
                if let Some(m) = resp.min_gpu_pct {
                    min_pct = m;
                }
                sidecar_message = " (applied to running sidecar)".to_string();
            }
            Err(e) => {
                // Sidecar might be busy — that's OK, it'll read config on next load
                sidecar_message = format!(" (sidecar busy: {})", e);
            }
        }
    }

    Ok(serde_json::json!({
        "status": "ok",
        "gpu_limit_pct": effective_pct,
        "min_gpu_pct": min_pct,
        "message": format!("GPU memory limit set to {:.0}%{}", effective_pct, sidecar_message),
    }))
}

/// Read the current GPU memory limit from config.
/// NON-BLOCKING: does NOT query the sidecar (that would lock the child Mutex
/// and contend with generation). The Python sidecar enforces the real
/// VRAM-based minimum (75% for 6GB) at model load time.
#[tauri::command]
fn get_gpu_limit(state: State<ConfigState>) -> Result<serde_json::Value, String> {
    let config = state.config.lock().map_err(|e| e.to_string())?;
    let pct = clamp_gpu_limit(config.gpu_limit_pct);

    Ok(serde_json::json!({
        "status": "ok",
        "gpu_limit_pct": pct,
        "min_gpu_pct": 20,  // conservative floor; sidecar enforces real minimum
    }))
}

/// Return recent sidecar stderr lines (for debugging error messages).
#[tauri::command]
fn get_sidecar_stderr(state: State<StderrState>) -> Result<String, String> {
    Ok(state.buf.recent(20))
}

/// Native resolve_hf_file — queries the HuggingFace API to find the actual weight file.
/// No Python sidecar required.
#[tauri::command]
fn native_resolve_hf_file(repo_id: String) -> Result<serde_json::Value, String> {
    let api_url = format!("https://huggingface.co/api/models/{}", repo_id);

    let response = ureq::get(&api_url)
        .set("User-Agent", "Pixeliate/0.1")
        .call()
        .map_err(|e| format!("HuggingFace API request failed: {e}"))?;

    let data: serde_json::Value = response
        .into_json()
        .map_err(|e| format!("Failed to parse HuggingFace response: {e}"))?;

    let siblings = data
        .get("siblings")
        .and_then(|s| s.as_array())
        .cloned()
        .unwrap_or_default();

    // Collect all weight files
    let weight_exts = ["safetensors", "bin", "pt"];
    let mut weights: Vec<String> = Vec::new();
    for sib in &siblings {
        if let Some(rfname) = sib.get("rfilename").and_then(|v| v.as_str()) {
            let lower = rfname.to_lowercase();
            if weight_exts.iter().any(|ext| lower.ends_with(ext))
                && !lower.contains("checkpoint")
            {
                weights.push(rfname.to_string());
            }
        }
    }

    if weights.is_empty() {
        return Ok(serde_json::json!({
            "status": "error",
            "message": format!("No weight files found in {}", repo_id)
        }));
    }

    // Prefer safetensors, then smallest-named file (usually the LoRA adapter)
    let preferred_ext = "safetensors";
    let preferred: Vec<_> = weights
        .iter()
        .filter(|w| w.ends_with(preferred_ext))
        .cloned()
        .collect();
    let weight_file = if !preferred.is_empty() {
        // Pick the shortest name (usually the main adapter, not an EMA/optimizer)
        preferred
            .into_iter()
            .min_by_key(|w| w.len())
            .unwrap()
    } else {
        weights.into_iter().next().unwrap()
    };

    let download_url = format!(
        "https://huggingface.co/{}/resolve/main/{}",
        repo_id, weight_file
    );

    Ok(serde_json::json!({
        "status": "ok",
        "repo_id": repo_id,
        "weight_file": weight_file,
        "download_url": download_url,
    }))
}

/// Native download_lora — downloads a LoRA file via HTTP in Rust.
/// Emits "download_progress" events.
#[tauri::command]
fn native_download_lora(
    app: tauri::AppHandle,
    config_state: State<ConfigState>,
    url: String,
    filename: Option<String>,
) -> Result<serde_json::Value, String> {
    let config = config_state.config.lock().map_err(|e| e.to_string())?;
    let loras_dir = std::path::PathBuf::from(&config.loras_dir);

    // Ensure loras directory exists
    std::fs::create_dir_all(&loras_dir).map_err(|e| format!("Cannot create loras dir: {e}"))?;

    // Determine filename
    let fname = filename.unwrap_or_else(|| {
        let basename = url.rsplit('/').next().unwrap_or("download.safetensors");
        if basename.contains('.') {
            basename.to_string()
        } else {
            format!("{}.safetensors", basename)
        }
    });

    let target_path = loras_dir.join(&fname);

    // Perform the HTTP download — follow redirects (HF redirects to CDN)
    let response = ureq::get(&url)
        .set("User-Agent", "Pixeliate/0.1")
        .call()
        .map_err(|e| {
            let msg = e.to_string();
            if msg.contains("404") || msg.contains("Not Found") {
                format!("File not found (404): {url}. The LoRA may use a different filename — try the Download tab with a direct URL.")
            } else if msg.contains("401") || msg.contains("Unauthorized") {
                format!("This model requires authentication (401). It may be a gated model.")
            } else {
                format!("HTTP request failed: {e}")
            }
        })?;

    let total = response
        .header("Content-Length")
        .and_then(|s| s.parse::<u64>().ok())
        .unwrap_or(0);

    let mut reader = response.into_reader();
    let mut file = std::fs::File::create(&target_path)
        .map_err(|e| format!("Cannot create file: {e}"))?;

    let mut downloaded: u64 = 0;
    let mut last_pct = 0u64;
    let buffer_size = 1024 * 256; // 256 KB
    let mut buffer = vec![0u8; buffer_size];

    loop {
        let n = reader
            .read(&mut buffer)
            .map_err(|e| format!("Read error: {e}"))?;
        if n == 0 {
            break;
        }
        file.write_all(&buffer[..n])
            .map_err(|e| format!("Write error: {e}"))?;
        downloaded += n as u64;

        if total > 0 {
            let pct = (downloaded * 100) / total;
            if pct >= last_pct + 5 || pct >= 100 {
                last_pct = pct;
                let _ = app.emit(
                    "download_progress",
                    serde_json::json!({
                        "message": format!("Downloading... {}%", pct),
                        "percent": pct as f64,
                        "downloaded": downloaded,
                        "total_bytes": total,
                    }),
                );
            }
        }
    }

    let size_mb = (target_path.metadata().map(|m| m.len()).unwrap_or(0) as f64)
        / (1024.0 * 1024.0);

    let _ = app.emit(
        "download_progress",
        serde_json::json!({
            "message": format!("Download complete: {:.1} MB", size_mb),
            "percent": 100.0,
        }),
    );

    Ok(serde_json::json!({
        "status": "ok",
        "message": format!("Downloaded '{}' ({:.1} MB)", fname, size_mb),
        "name": fname,
        "path": target_path.to_string_lossy(),
        "size_mb": (size_mb * 10.0).round() / 10.0,
    }))
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .manage(SidecarState {
            child: Mutex::new(None),
        })
        .manage(ConfigState {
            config: Mutex::new(AppConfig::load()),
        })
        .manage(StderrState {
            buf: std::sync::Arc::new(StderrBuffer::new()),
        })
        .manage(pipeline::PipelineState::default())
        .setup(|app| {
            // Auto-start the sidecar on launch
            let state = app.state::<SidecarState>();
            let config_state = app.state::<ConfigState>();
            let config_lock = config_state.config.lock().map_err(|e| e.to_string())?;
            let config_clone = config_lock.clone();
            drop(config_lock);
            // Ensure data directories exist on every launch
            config_clone.ensure_directories();

            let mut guard = state.child.lock().map_err(|e| e.to_string())?;

            if let Some(mut cmd) = get_sidecar_command(&app.handle(), Some(&config_clone)) {
                cmd.stdin(Stdio::piped())
                    .stdout(Stdio::piped())
                    .stderr(Stdio::piped());

                match cmd.spawn() {
                    Ok(mut child) => {
                        // Read the initial "ready" message from the sidecar
                        if let Some(stdout) = child.stdout.as_mut() {
                            let mut reader = BufReader::new(stdout);
                            let mut ready_line = String::new();
                            use std::io::BufRead;
                            match reader.read_line(&mut ready_line) {
                                Ok(_) => {
                                    rust_log!("Sidecar ready: {}", ready_line.trim());
                                }
                                Err(e) => {
                                    rust_log!("Failed to read sidecar ready signal: {e}");
                                }
                            }
                        }

                        // ── Take stderr and spawn a background reader ──
                        // This is CRITICAL: without draining stderr, the OS
                        // pipe buffer (~64KB) fills up during generation and
                        // Python's print(..., file=sys.stderr) deadlocks.
                        if let Some(stderr) = child.stderr.take() {
                            let stderr_state = app.state::<StderrState>();
                            spawn_stderr_reader(
                                stderr,
                                app.handle().clone(),
                                stderr_state.buf.clone(),
                            );
                        }

                        *guard = Some(child);
                        rust_log!("Sidecar started automatically");
                    }
                    Err(e) => {
                        rust_log!("Failed to auto-start sidecar: {e}");
                    }
                }
            } else {
                rust_log!("Sidecar executable not found");
            }

            // ── Start the HTTP API server for LLM/external tool access ──
            http_api::start_server(app.handle().clone(), http_api::DEFAULT_PORT);

            Ok(())
        })
        .on_window_event(|window, event| {
            // Kill sidecar when the window closes
            if let tauri::WindowEvent::Destroyed = event {
                let state = window.state::<SidecarState>();
                if let Ok(mut guard) = state.child.lock() {
                    if let Some(mut child) = guard.take() {
                        let _ = child.kill();
                        let _ = child.wait();
                    }
                };
                // Kill the running pipeline jobs too
                pipeline::kill_all(&window.state::<pipeline::PipelineState>());
            }
        })
        .invoke_handler(tauri::generate_handler![
            start_sidecar,
            generate_pixel_art,
            install_sprite_deps,
            inpaint,
            generate_animation,
            interpolate_keyframes,
            load_model,
            list_loras,
            list_loras_full,
            list_models,
            detect_gpu,
            install_torch,
            download_model,
            download_lora,
            delete_model,
            delete_lora,
            fetch_metadata,
            search_catalog,
            resolve_hf_file,
            get_sidecar_status,
            stop_sidecar,
            check_setup,
            get_config,
            complete_setup,
            set_paths,
            get_data_root,
            remove_background,
            upscale,
            http_api::llm_command_response,
            http_api::get_api_port,
            native_list_models,
            native_list_loras,
            native_delete_model,
            native_delete_lora,
            native_download_lora,
            native_resolve_hf_file,
            set_gpu_limit,
            get_gpu_limit,
            get_sidecar_stderr,
            pipeline::pipeline_start,
            pipeline::pipeline_cancel,
            pipeline::pipeline_list,
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_gpu_limit_never_reaches_100_percent() {
        assert_eq!(MAX_GPU_LIMIT_PCT, 95);
        assert_eq!(clamp_gpu_limit(100), 95);
        assert_eq!(clamp_gpu_limit(1000), 95);
        assert_eq!(clamp_gpu_limit(u32::MAX), 95);
    }

    #[test]
    fn the_gpu_limit_keeps_valid_values_untouched() {
        assert_eq!(clamp_gpu_limit(0), 0);
        assert_eq!(clamp_gpu_limit(50), 50);
        assert_eq!(clamp_gpu_limit(95), 95);
    }

    #[test]
    fn the_default_gpu_limit_is_below_the_ceiling() {
        assert_eq!(default_gpu_limit(), DEFAULT_GPU_LIMIT_PCT);
        assert_eq!(default_gpu_limit(), 90);
        assert!(default_gpu_limit() <= MAX_GPU_LIMIT_PCT);
    }
}

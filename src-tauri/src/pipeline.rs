// Pixeliate — long-running generation jobs.
//
// One Python process per job, never inside the sidecar (the sidecar mutex
// would block every other command for the whole run). Contract:
// docs/pixeliate-integration-spec.md → "Process architecture".
//
//   <python> -u <repo>/pixeliate/src-tauri/jobs/run_job.py <job> <params.json> --job-id <id>
//
// stdout carries one JSON object per line; every line is re-emitted to the
// frontend as the Tauri event "pipeline_event" (payload = the parsed JSON
// plus the job_id).

use std::collections::HashMap;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{SystemTime, UNIX_EPOCH};

use serde::Serialize;
use serde_json::{json, Value};
use tauri::{AppHandle, Emitter, Manager, State};

use crate::ConfigState;

/// Event every job line is re-emitted on.
const PIPELINE_EVENT: &str = "pipeline_event";

/// A job that is currently running.
struct RunningJob {
    /// Job name handed to run_job.py.
    job: String,
    /// OS process id — used by taskkill to take the whole tree down.
    pid: u32,
    /// Start time, epoch milliseconds.
    started: u64,
    /// Set as soon as the user cancels: suppresses the "exited without result" error.
    cancelled: Arc<AtomicBool>,
}

/// The running jobs, managed by Tauri.
pub struct PipelineState {
    jobs: Mutex<HashMap<String, RunningJob>>,
}

impl Default for PipelineState {
    fn default() -> Self {
        Self {
            jobs: Mutex::new(HashMap::new()),
        }
    }
}

/// One entry of `pipeline_list`.
#[derive(Serialize)]
pub struct PipelineJobInfo {
    pub job_id: String,
    pub job: String,
    pub started: u64,
}

/// Return value of `pipeline_start`.
#[derive(Serialize)]
pub struct PipelineStart {
    pub job_id: String,
}

/// Start a job. Returns immediately; the job reports through "pipeline_event".
#[tauri::command]
pub fn pipeline_start(
    app: AppHandle,
    state: State<'_, PipelineState>,
    config_state: State<'_, ConfigState>,
    job: String,
    params: Option<Value>,
) -> Result<PipelineStart, String> {
    let params = normalize_params(params.unwrap_or(Value::Null));
    let job_id = state.start(&app, &job, params, &config_state)?;
    Ok(PipelineStart { job_id })
}

/// Kill a running job (whole process tree) and report it as cancelled.
///
/// The job id is read from the raw payload so that both "job_id" and "jobId"
/// are accepted from the frontend.
#[tauri::command]
pub fn pipeline_cancel(
    app: AppHandle,
    state: State<'_, PipelineState>,
    request: tauri::ipc::Request,
) -> Result<(), String> {
    let job_id = job_id_from_request(&request).ok_or("pipeline_cancel: missing job_id")?;

    let pid = {
        let mut jobs = state.jobs.lock().map_err(|e| e.to_string())?;
        match jobs.get_mut(&job_id) {
            Some(job) => {
                job.cancelled.store(true, Ordering::SeqCst);
                Some(job.pid)
            }
            None => None,
        }
    };

    let Some(pid) = pid else {
        // Already finished (or never existed) — nothing to kill, no error.
        crate::log_file(&format!("[pipeline] cancel: unknown or finished job {job_id}"));
        return Ok(());
    };

    kill_tree(pid);
    {
        let mut jobs = state.jobs.lock().map_err(|e| e.to_string())?;
        jobs.remove(&job_id);
    }

    let payload = json!({
        "type": "result",
        "job_id": job_id,
        "status": "cancelled",
    });
    let _ = app.emit(PIPELINE_EVENT, payload);
    crate::log_file(&format!("[pipeline] cancelled job {job_id} (pid {pid})"));
    Ok(())
}

/// The jobs still running.
#[tauri::command]
pub fn pipeline_list(state: State<'_, PipelineState>) -> Vec<PipelineJobInfo> {
    let Ok(jobs) = state.jobs.lock() else {
        return Vec::new();
    };
    let mut list: Vec<PipelineJobInfo> = jobs
        .iter()
        .map(|(job_id, job)| PipelineJobInfo {
            job_id: job_id.clone(),
            job: job.job.clone(),
            started: job.started,
        })
        .collect();
    list.sort_by_key(|entry| entry.started);
    list
}

/// Kill every running job — called when the app closes.
pub fn kill_all(state: &PipelineState) {
    let pids: Vec<u32> = {
        let Ok(mut jobs) = state.jobs.lock() else {
            return;
        };
        let pids = jobs.values().map(|job| job.pid).collect();
        jobs.clear();
        pids
    };
    for pid in &pids {
        kill_tree(*pid);
    }
    if !pids.is_empty() {
        crate::log_file(&format!("[pipeline] killed {} job(s) on exit", pids.len()));
    }
}

impl PipelineState {
    /// Spawn the job process and start the readers.
    fn start(
        &self,
        app: &AppHandle,
        job: &str,
        params: Value,
        config_state: &ConfigState,
    ) -> Result<String, String> {
        if !is_valid_job_name(job) {
            return Err(format!("Invalid job name: {job:?}"));
        }

        let job_id = self.new_job_id();
        let run_job = resolve_run_job(app)?;
        // Tauri puts the bundled runtime under the resource folder: Windows next to the exe, macOS in
        // Contents/Resources, Linux in /usr/lib/<app>/ (deb) or usr/lib/<app> (AppImage).
        let resource_dir = app.path().resource_dir().ok();
        let python = resolve_python(resource_dir.as_deref())?;
        let params_file = write_params_file(&job_id, &params)?;

        let args = job_command_args(&run_job, job, &params_file, &job_id);
        let mut cmd = Command::new(&python);
        cmd.args(&args);
        // Job output is JSON lines: force UTF-8 (the Windows console codepage would turn "é" into one invalid byte)
        cmd.env("PYTHONIOENCODING", "utf-8");
        cmd.env("PYTHONUTF8", "1");
        // The user folder (settings.json, imported engines): the same folder on every OS. On Windows it is
        // %APPDATA%\Pixeliate, as before; on Linux and macOS it is outside the install folder.
        if std::env::var_os("PIXELIATE_USER_DIR").is_none() {
            cmd.env("PIXELIATE_USER_DIR", crate::app_data_root());
        }
        if let Some(root) = bundled_root(&run_job) {
            cmd.env("PIXELIATE_ROOT", root);
        }
        cmd.stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());

        // Same environment as the sidecar so the jobs find the models/loras.
        {
            let Ok(config) = config_state.config.lock() else {
                return Err("Config lock poisoned".to_string());
            };
            if !config.models_dir.is_empty() {
                cmd.env("PIXELIATE_MODELS_DIR", &config.models_dir);
            }
            if !config.loras_dir.is_empty() {
                cmd.env("PIXELIATE_LORAS_DIR", &config.loras_dir);
            }
        }

        // ── Hide the console window on Windows ──
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x08000000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }

        // ── Unix: the job leads its own process group, so kill_tree takes its children down too ──
        #[cfg(unix)]
        {
            use std::os::unix::process::CommandExt;
            cmd.process_group(0);
        }

        crate::log_file(&format!(
            "[pipeline] start job={job} id={job_id} python={:?} args={:?}",
            python,
            args
        ));

        let mut child = cmd
            .spawn()
            .map_err(|e| format!("Failed to start job '{job}': {e}"))?;
        let pid = child.id();
        let Some(stdout) = child.stdout.take() else {
            let _ = child.kill();
            return Err("Job process has no stdout".to_string());
        };
        let Some(stderr) = child.stderr.take() else {
            let _ = child.kill();
            return Err("Job process has no stderr".to_string());
        };

        let cancelled = Arc::new(AtomicBool::new(false));
        {
            let mut jobs = self.jobs.lock().map_err(|e| e.to_string())?;
            jobs.insert(
                job_id.clone(),
                RunningJob {
                    job: job.to_string(),
                    pid,
                    started: now_millis(),
                    cancelled: cancelled.clone(),
                },
            );
        }

        // ── stderr → {type:"log", stream:"stderr"} ──
        {
            let app = app.clone();
            let job_id = job_id.clone();
            std::thread::spawn(move || {
                let reader = BufReader::new(stderr);
                for line in reader.lines().flatten() {
                    let line = line.trim();
                    if line.is_empty() {
                        continue;
                    }
                    let payload = json!({
                        "type": "log",
                        "job_id": job_id,
                        "stream": "stderr",
                        "message": line,
                    });
                    let _ = app.emit(PIPELINE_EVENT, payload);
                }
            });
        }

        // ── stdout → one JSON object per line, re-emitted as it arrives ──
        {
            let app = app.clone();
            let job_id = job_id.clone();
            let job_name = job.to_string();
            let params_file = params_file.clone();
            std::thread::spawn(move || {
                let saw_result = pump_stdout(stdout, &job_id, |payload| {
                    let _ = app.emit(PIPELINE_EVENT, payload);
                });

                let status = child.wait();
                let code = status.as_ref().ok().and_then(|s| s.code()).unwrap_or(-1);

                if !cancelled.load(Ordering::SeqCst) && !saw_result {
                    let payload = exit_error_result(&job_id, &job_name, code);
                    let _ = app.emit(PIPELINE_EVENT, payload);
                }

                // The job is over: drop it from the registry, clean the params file.
                let state = app.state::<PipelineState>();
                if let Ok(mut jobs) = state.jobs.lock() {
                    jobs.remove(&job_id);
                }
                let _ = std::fs::remove_file(&params_file);
                crate::log_file(&format!(
                    "[pipeline] end job={job_name} id={job_id} exit={code} result={saw_result}"
                ));
            });
        }

        Ok(job_id)
    }

    /// A job id that is not used yet.
    fn new_job_id(&self) -> String {
        let base = format!("job-{}", now_millis());
        let Ok(jobs) = self.jobs.lock() else {
            return base;
        };
        let mut job_id = base.clone();
        let mut counter = 2;
        while jobs.contains_key(&job_id) {
            job_id = format!("{base}-{counter}");
            counter += 1;
        }
        job_id
    }
}

/// Read the stdout of a job line by line and hand every line over as an event
/// payload. Returns true when a "result" line was seen.
fn pump_stdout<F>(stdout: impl std::io::Read, job_id: &str, mut on_event: F) -> bool
where
    F: FnMut(Value),
{
    let mut reader = BufReader::new(stdout);
    let mut saw_result = false;
    let mut raw: Vec<u8> = Vec::new();
    // Read bytes and decode lossily: `lines().flatten()` silently dropped any line that was not valid UTF-8,
    // which lost a job's result line when its text carried an accent in the wrong codepage.
    loop {
        raw.clear();
        match reader.read_until(b'\n', &mut raw) {
            Ok(0) | Err(_) => break,
            Ok(_) => {}
        }
        let decoded = String::from_utf8_lossy(&raw);
        let line = decoded.trim();
        if line.is_empty() {
            continue;
        }
        let mut payload = parse_line(line);
        if let Some(obj) = payload.as_object_mut() {
            obj.insert("job_id".to_string(), Value::String(job_id.to_string()));
            if obj.get("type").and_then(Value::as_str) == Some("result") {
                saw_result = true;
            }
        }
        on_event(payload);
    }
    saw_result
}

/// Turn one stdout line into an event payload: JSON objects are kept as they
/// are, anything else becomes a log line.
fn parse_line(line: &str) -> Value {
    match serde_json::from_str::<Value>(line) {
        Ok(value) if value.is_object() => value,
        Ok(value) => json!({ "type": "log", "message": value.to_string() }),
        Err(_) => json!({ "type": "log", "message": line }),
    }
}

/// The result emitted when a job dies without giving a result of its own.
fn exit_error_result(job_id: &str, job: &str, code: i32) -> Value {
    json!({
        "type": "result",
        "job_id": job_id,
        "status": "error",
        "message": format!("Job '{job}' exited with code {code} without a result line"),
        "exit_code": code,
    })
}

/// The job id, read from the raw invoke payload ("job_id" or "jobId").
fn job_id_from_request(request: &tauri::ipc::Request) -> Option<String> {
    let value = match request.body() {
        tauri::ipc::InvokeBody::Json(value) => value.clone(),
        tauri::ipc::InvokeBody::Raw(bytes) => serde_json::from_slice::<Value>(bytes).ok()?,
    };
    job_id_from_value(&value)
}

fn job_id_from_value(value: &Value) -> Option<String> {
    match value {
        Value::String(text) => Some(text.clone()),
        Value::Object(map) => ["job_id", "jobId", "id"]
            .iter()
            .find_map(|key| map.get(*key).and_then(|v| v.as_str()).map(String::from)),
        _ => None,
    }
}

/// The params are written to a temp JSON file — a JSON string is accepted too.
fn normalize_params(params: Value) -> Value {
    match params {
        Value::Null => json!({}),
        Value::String(text) => serde_json::from_str::<Value>(&text)
            .unwrap_or_else(|_| json!({ "text": text })),
        other => other,
    }
}

/// Job names come from the frontend: keep them to plain identifiers.
fn is_valid_job_name(job: &str) -> bool {
    !job.is_empty()
        && job.len() <= 64
        && !job.contains("..")
        && job
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
}

/// The command line of a job, in the order run_job.py expects it.
fn job_command_args(run_job: &Path, job: &str, params_file: &Path, job_id: &str) -> Vec<String> {
    vec![
        "-u".to_string(),
        run_job.to_string_lossy().to_string(),
        job.to_string(),
        params_file.to_string_lossy().to_string(),
        "--job-id".to_string(),
        job_id.to_string(),
    ]
}

/// Write the job params to a temp JSON file (no Windows command-line quoting).
fn write_params_file(job_id: &str, params: &Value) -> Result<PathBuf, String> {
    let path = std::env::temp_dir().join(format!("pixeliate_pipeline_{job_id}.json"));
    let body = serde_json::to_vec_pretty(params).map_err(|e| e.to_string())?;
    std::fs::write(&path, body)
        .map_err(|e| format!("Cannot write params file {}: {e}", path.display()))?;
    Ok(path)
}

/// The Python interpreter — same resolution as the sidecar (lib.rs).
///
/// Standalone (2026-11-30): the dev venv is looked for inside pixeliate/ (`.venv`), or given with
/// PIXELIATE_PYTHON. The research tree's venv (`.pixial`) is only a candidate when that tree is there
/// (PIXELIATE_RESEARCH_DIR, or the folder that holds pixeliate/ if it contains experiments/pixel_readability).
fn resolve_python(resource_dir: Option<&Path>) -> Result<PathBuf, String> {
    let os = host_os();
    let pixeliate_root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .map(|p| p.to_path_buf())
        .unwrap_or_default();
    let research_root = std::env::var("PIXELIATE_RESEARCH_DIR")
        .ok()
        .filter(|v| !v.trim().is_empty())
        .map(PathBuf::from)
        .or_else(|| pixeliate_root.parent().map(|p| p.to_path_buf()))
        .filter(|r| r.join("experiments").join("pixel_readability").is_dir());
    let exe_dir = std::env::current_exe()
        .ok()
        .and_then(|exe| exe.parent().map(|p| p.to_path_buf()));
    let env_python = std::env::var("PIXELIATE_PYTHON")
        .ok()
        .filter(|v| !v.trim().is_empty())
        .map(PathBuf::from);
    let candidates = python_candidates(
        os,
        exe_dir.as_deref(),
        resource_dir,
        env_python,
        &pixeliate_root,
        research_root.as_deref(),
    );
    pick_python(&candidates, system_python_name(os))
        .ok_or_else(|| "No Python executable found for the pipeline jobs".to_string())
}

/// The OS family the runtime layout depends on (python.exe on Windows, bin/python3 elsewhere).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum TargetOs {
    Windows,
    Unix,
}

/// The OS this build runs on.
pub(crate) fn host_os() -> TargetOs {
    if cfg!(windows) {
        TargetOs::Windows
    } else {
        TargetOs::Unix
    }
}

/// The bundled interpreter, relative to the resource folder: runtime/python.exe (Windows), runtime/bin/python3 (Linux, macOS).
pub(crate) fn runtime_interpreter(os: TargetOs) -> PathBuf {
    match os {
        TargetOs::Windows => PathBuf::from("runtime").join("python.exe"),
        TargetOs::Unix => PathBuf::from("runtime").join("bin").join("python3"),
    }
}

/// The interpreter of a venv, relative to the venv folder: Scripts/python.exe (Windows), bin/python (Unix).
pub(crate) fn venv_python_rel(os: TargetOs) -> PathBuf {
    match os {
        TargetOs::Windows => PathBuf::from("Scripts").join("python.exe"),
        TargetOs::Unix => PathBuf::from("bin").join("python"),
    }
}

/// The system Python looked up on the PATH as a last resort: python.exe (Windows), python3 (Linux, macOS).
pub(crate) fn system_python_name(os: TargetOs) -> &'static str {
    match os {
        TargetOs::Windows => "python.exe",
        TargetOs::Unix => "python3",
    }
}

/// The interpreter candidates, in the order they are tried. Pure: the OS and the folders are parameters.
///
/// The resource folder comes first (Tauri puts the bundled runtime there on every OS), then the folder of the
/// executable (Windows keeps the older layout python.exe next to the app).
pub(crate) fn python_candidates(
    os: TargetOs,
    exe_dir: Option<&Path>,
    resource_dir: Option<&Path>,
    env_python: Option<PathBuf>,
    pixeliate_root: &Path,
    research_root: Option<&Path>,
) -> Vec<PathBuf> {
    let mut out = Vec::new();
    // Production: the Python assembled by tools/build_runtime.py, next to the app or in the resources
    for base in [resource_dir, exe_dir].into_iter().flatten() {
        out.push(base.join(runtime_interpreter(os)));
    }
    // Production, older Windows layout: python.exe next to the app
    if os == TargetOs::Windows {
        if let Some(exe) = exe_dir {
            out.push(exe.join("python.exe"));
        }
    }
    // Explicit override
    if let Some(python) = env_python {
        out.push(python);
    }
    // Dev: venv Python at <pixeliate>/.venv/
    out.push(pixeliate_root.join(".venv").join(venv_python_rel(os)));
    // Dev, with the research tree: <research>/.pixial/build312/
    if let Some(research) = research_root {
        out.push(research.join(".pixial").join("build312").join(venv_python_rel(os)));
    }
    // System Python (the bare name, looked up on the PATH)
    out.push(PathBuf::from(system_python_name(os)));
    out
}

/// The first candidate that exists, or the bare system name (found by the OS on the PATH).
pub(crate) fn pick_python(candidates: &[PathBuf], system_name: &str) -> Option<PathBuf> {
    candidates
        .iter()
        .find(|python| python.exists() || python.to_str() == Some(system_name))
        .cloned()
}

/// The job runner — the repo checkout first, the bundled resource otherwise.
///
/// run_job.py finds pixeliate/ from its own path (px_paths.pixeliate_root), so the copy that
/// lives in the checkout has to win in dev: the bundled copy sits in <target>/debug/jobs/ and
/// would not find the assets/ folder next to it.
fn resolve_run_job(app: &AppHandle) -> Result<PathBuf, String> {
    // Only a dev build prefers the checkout: a released installer must run its own bundled runner, even on the
    // machine that built it (found 2026-12-04: the installed 0.1.0 ran the source-tree run_job.py).
    if cfg!(debug_assertions) {
        let dev = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("jobs")
            .join("run_job.py");
        if dev.exists() {
            return Ok(dev);
        }
    }
    let bundled = app
        .path()
        .resolve("jobs/run_job.py", tauri::path::BaseDirectory::Resource)
        .ok()
        .filter(|p| p.exists());
    match bundled {
        Some(path) => Ok(path),
        None => Err(format!(
            "run_job.py not found (looked at {:?})",
            PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("jobs").join("run_job.py")
        )),
    }
}

/// The folder that holds `assets/`, `comfyui-pixeliate/` and `community-workflows/` when the job runner is
/// the bundled copy: Tauri puts the resources that live above src-tauri (`../assets/...`) in `_up_/`,
/// next to `jobs/`. In dev (the checkout copy of run_job.py) there is nothing to set, the runner finds
/// pixeliate/ from its own path. An explicit PIXELIATE_ROOT always wins.
///
/// Cross-platform (2026-12-01): Tauri v2 keeps the relative layout of the resources under the resource folder on
/// every OS (Windows: next to the exe; macOS: Contents/Resources; Linux: /usr/lib/<app>/ or usr/lib/<app> in the
/// AppImage), so `_up_` sits next to `jobs/` wherever the bundle is installed. Nothing to change per OS here.
fn bundled_root(run_job: &Path) -> Option<PathBuf> {
    if std::env::var("PIXELIATE_ROOT").map(|v| !v.trim().is_empty()).unwrap_or(false) {
        return None;
    }
    let up = run_job.parent()?.parent()?.join("_up_");
    up.is_dir().then_some(up)
}

/// Kill a process and its children (Windows: taskkill /T /F).
fn kill_tree(pid: u32) {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x08000000;
        let status = Command::new("taskkill")
            .args(["/PID", &pid.to_string(), "/T", "/F"])
            .creation_flags(CREATE_NO_WINDOW)
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
        crate::log_file(&format!("[pipeline] taskkill /PID {pid} /T /F -> {status:?}"));
    }
    #[cfg(unix)]
    {
        // The job was started as the leader of its own process group (see start): that group is the job's
        // and only the job's, so killing it takes ComfyUI and the other children too. SIGKILL is 9 on Linux
        // and macOS. A pid that is not a group leader has no group of that number: nothing else is hit.
        const SIGKILL: i32 = 9;
        let rc = unsafe { killpg(pid as i32, SIGKILL) };
        crate::log_file(&format!("[pipeline] killpg({pid}, SIGKILL) -> {rc}"));
    }
}

#[cfg(unix)]
extern "C" {
    /// POSIX killpg(2): signal a whole process group.
    fn killpg(pgrp: i32, sig: i32) -> i32;
}

fn now_millis() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A long-lived python of the test, leader of its own process group on Unix (as the jobs are).
    fn sleeper(python: &Path) -> Command {
        let mut cmd = Command::new(python);
        #[cfg(unix)]
        {
            use std::os::unix::process::CommandExt;
            cmd.process_group(0);
        }
        cmd
    }

    #[test]
    fn the_bundled_interpreter_is_per_os() {
        assert_eq!(
            runtime_interpreter(TargetOs::Windows),
            PathBuf::from("runtime").join("python.exe")
        );
        assert_eq!(
            runtime_interpreter(TargetOs::Unix),
            PathBuf::from("runtime").join("bin").join("python3")
        );
        assert_eq!(venv_python_rel(TargetOs::Windows), PathBuf::from("Scripts").join("python.exe"));
        assert_eq!(venv_python_rel(TargetOs::Unix), PathBuf::from("bin").join("python"));
        assert_eq!(system_python_name(TargetOs::Windows), "python.exe");
        assert_eq!(system_python_name(TargetOs::Unix), "python3");
    }

    #[test]
    fn windows_candidates_keep_the_old_order() {
        let resources = Path::new("res");
        let exe = Path::new("app");
        let root = Path::new("pixeliate");
        let list = python_candidates(TargetOs::Windows, Some(exe), Some(resources), None, root, None);
        assert_eq!(list[0], resources.join("runtime").join("python.exe"));
        assert_eq!(list[1], exe.join("runtime").join("python.exe"));
        assert_eq!(list[2], exe.join("python.exe"));
        assert_eq!(list[3], root.join(".venv").join("Scripts").join("python.exe"));
        assert_eq!(list.last().unwrap(), &PathBuf::from("python.exe"));
        assert!(!list.iter().any(|p| p.to_string_lossy().contains("bin")));
    }

    #[test]
    fn unix_candidates_use_bin_and_the_system_python3() {
        let resources = Path::new("/usr/lib/pixeliate");
        let exe = Path::new("/usr/bin");
        let root = Path::new("/home/u/pixeliate");
        let research = Path::new("/home/u/research");
        let list = python_candidates(
            TargetOs::Unix,
            Some(exe),
            Some(resources),
            Some(PathBuf::from("/opt/py/bin/python3")),
            root,
            Some(research),
        );
        assert_eq!(list[0], resources.join("runtime").join("bin").join("python3"));
        assert_eq!(list[1], exe.join("runtime").join("bin").join("python3"));
        assert!(list.contains(&PathBuf::from("/opt/py/bin/python3")));
        assert!(list.contains(&root.join(".venv").join("bin").join("python")));
        assert!(list.contains(&research.join(".pixial").join("build312").join("bin").join("python")));
        assert!(!list.iter().any(|p| p.to_string_lossy().ends_with(".exe")));
        assert_eq!(list.last().unwrap(), &PathBuf::from("python3"));
    }

    #[test]
    fn the_first_existing_candidate_wins_or_the_bare_system_name() {
        let dir = std::env::temp_dir().join(format!("px_pick_{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let existing = dir.join("python3");
        std::fs::write(&existing, b"fake").unwrap();
        let missing = dir.join("nope");
        let list = vec![missing.clone(), existing.clone(), PathBuf::from("python3")];
        assert_eq!(pick_python(&list, "python3"), Some(existing));
        let bare = vec![missing, PathBuf::from("python3")];
        assert_eq!(pick_python(&bare, "python3"), Some(PathBuf::from("python3")));
        assert_eq!(pick_python(&[dir.join("nope")], "python3"), None);
        std::fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn the_bundled_runner_gets_its_root_from_the_up_folder() {
        let dir = std::env::temp_dir().join(format!("px_bundle_{}", std::process::id()));
        let jobs = dir.join("jobs");
        std::fs::create_dir_all(&jobs).unwrap();
        let run_job = jobs.join("run_job.py");
        std::env::remove_var("PIXELIATE_ROOT");
        assert_eq!(bundled_root(&run_job), None, "no _up_ folder: dev layout, nothing to set");
        std::fs::create_dir_all(dir.join("_up_")).unwrap();
        assert_eq!(bundled_root(&run_job), Some(dir.join("_up_")));
        std::fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn json_lines_are_kept_and_the_others_become_logs() {
        let payload = parse_line(r#"{"type":"progress","pct":42.0}"#);
        assert_eq!(payload["type"], "progress");
        assert_eq!(payload["pct"], 42.0);

        let payload = parse_line("Krea2 : vue SE (3/7)");
        assert_eq!(payload["type"], "log");
        assert_eq!(payload["message"], "Krea2 : vue SE (3/7)");

        let payload = parse_line("42");
        assert_eq!(payload["type"], "log");
    }

    #[test]
    fn the_job_id_is_read_from_either_spelling() {
        let value = json!({ "job_id": "job-1" });
        assert_eq!(job_id_from_value(&value).as_deref(), Some("job-1"));
        let value = json!({ "jobId": "job-2" });
        assert_eq!(job_id_from_value(&value).as_deref(), Some("job-2"));
        let value = json!("job-3");
        assert_eq!(job_id_from_value(&value).as_deref(), Some("job-3"));
        assert!(job_id_from_value(&json!({})).is_none());
    }

    #[test]
    fn job_names_stay_plain_identifiers() {
        assert!(is_valid_job_name("interpret"));
        assert!(is_valid_job_name("blob_monster"));
        assert!(!is_valid_job_name(""));
        assert!(!is_valid_job_name("../evil"));
        assert!(!is_valid_job_name("a/b"));
        assert!(!is_valid_job_name("a b"));
    }

    #[test]
    fn the_command_line_matches_the_spec() {
        let args = job_command_args(
            Path::new("jobs/run_job.py"),
            "interpret",
            Path::new("params.json"),
            "job-42",
        );
        assert_eq!(
            args,
            vec!["-u", "jobs/run_job.py", "interpret", "params.json", "--job-id", "job-42"]
        );
    }

    #[test]
    fn params_are_normalized() {
        assert_eq!(normalize_params(Value::Null), json!({}));
        assert_eq!(
            normalize_params(json!({ "text": "un blob acide" })),
            json!({ "text": "un blob acide" })
        );
        assert_eq!(
            normalize_params(json!("{\"text\":\"un blob acide\"}")),
            json!({ "text": "un blob acide" })
        );
        assert_eq!(normalize_params(json!("un blob acide")), json!({ "text": "un blob acide" }));
    }

    #[test]
    fn a_result_line_with_a_non_utf8_byte_is_not_lost() {
        // cp1252 "é" is the single byte 0xE9: the old `lines().flatten()` dropped the whole line.
        let mut raw: Vec<u8> = Vec::new();
        raw.extend_from_slice(b"{\"type\":\"progress\",\"message\":\"Pr\xe9paration\"}\n");
        raw.extend_from_slice(b"{\"type\":\"result\",\"status\":\"ok\",\"note\":\"mesur\xe9\"}\n");
        let mut payloads: Vec<Value> = Vec::new();
        let saw_result = pump_stdout(&raw[..], "job-8", |payload| payloads.push(payload));
        assert!(saw_result);
        assert_eq!(payloads.len(), 2);
        assert_eq!(payloads[1]["status"], json!("ok"));
    }

    #[test]
    fn stdout_lines_become_events_and_the_result_is_detected() {
        let raw = b"{\"type\":\"progress\",\"pct\":1.0}\nnot json\n{\"type\":\"result\",\"status\":\"ok\"}\n";
        let mut payloads = Vec::new();
        let saw_result = pump_stdout(&raw[..], "job-7", |payload| payloads.push(payload));
        assert!(saw_result);
        assert_eq!(payloads.len(), 3);
        assert_eq!(payloads[0]["type"], "progress");
        assert_eq!(payloads[0]["job_id"], "job-7");
        assert_eq!(payloads[1]["type"], "log");
        assert_eq!(payloads[2]["type"], "result");
        assert_eq!(payloads[2]["status"], "ok");
    }

    #[test]
    fn a_job_without_a_result_line_becomes_an_error_result() {
        let raw = b"Krea2 : chargement du modele\n";
        let mut payloads = Vec::new();
        let saw_result = pump_stdout(&raw[..], "job-9", |payload| payloads.push(payload));
        assert!(!saw_result);
        assert_eq!(payloads[0]["type"], "log");

        let payload = exit_error_result("job-9", "blob_monster", 3);
        assert_eq!(payload["type"], "result");
        assert_eq!(payload["status"], "error");
        assert_eq!(payload["job_id"], "job-9");
        assert_eq!(payload["exit_code"], 3);
        assert!(payload["message"].as_str().unwrap().contains("blob_monster"));
    }

    #[test]
    fn a_job_process_is_killed_with_its_tree() {
        let Ok(python) = resolve_python(None) else {
            return;
        };
        if !python.exists() {
            return;
        }
        let mut child = sleeper(&python)
            .args(["-c", "import time; time.sleep(60)"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .unwrap();
        let pid = child.id();

        kill_tree(pid);

        // The process must be gone (taskkill /T /F).
        let mut gone = false;
        for _ in 0..50 {
            if let Ok(Some(_)) = child.try_wait() {
                gone = true;
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(100));
        }
        assert!(gone, "the job process {pid} survived taskkill");
        let _ = child.wait();
    }

    #[test]
    fn kill_all_takes_every_running_job_down() {
        let Ok(python) = resolve_python(None) else {
            return;
        };
        if !python.exists() {
            return;
        }
        let mut child = sleeper(&python)
            .args(["-c", "import time; time.sleep(60)"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .unwrap();
        let pid = child.id();

        let state = PipelineState::default();
        {
            let mut jobs = state.jobs.lock().unwrap();
            jobs.insert(
                "job-1".to_string(),
                RunningJob {
                    job: "test".to_string(),
                    pid,
                    started: now_millis(),
                    cancelled: Arc::new(AtomicBool::new(false)),
                },
            );
        }

        kill_all(&state);

        let mut gone = false;
        for _ in 0..50 {
            if let Ok(Some(_)) = child.try_wait() {
                gone = true;
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(100));
        }
        assert!(gone, "the job process {pid} survived kill_all");
        assert!(state.jobs.lock().unwrap().is_empty());
        let _ = child.wait();
    }

    #[test]
    fn a_job_runs_in_its_own_python_process() {
        let Ok(python) = resolve_python(None) else {
            return; // no interpreter on this machine
        };
        if !python.exists() {
            return;
        }

        let dir = std::env::temp_dir().join(format!("pixeliate_pipeline_test_{}", now_millis()));
        std::fs::create_dir_all(&dir).unwrap();
        let script = dir.join("_selftest.py");
        std::fs::write(
            &script,
            "import json\nprint(json.dumps({'type': 'log', 'message': 'hello'}))\nprint(json.dumps({'type': 'result', 'status': 'ok'}))\n",
        )
        .unwrap();

        let params = write_params_file("job-test", &json!({ "text": "un blob acide" })).unwrap();
        let args = job_command_args(&script, "interpret", &params, "job-test");

        let mut cmd = Command::new(&python);
        cmd.args(&args).stdout(Stdio::piped()).stderr(Stdio::null());
        let mut child = cmd.spawn().unwrap();
        let stdout = child.stdout.take().unwrap();

        let mut payloads = Vec::new();
        let saw_result = pump_stdout(stdout, "job-test", |payload| payloads.push(payload));
        let status = child.wait().unwrap();

        assert!(status.success());
        assert!(saw_result);
        assert_eq!(payloads.len(), 2);
        assert_eq!(payloads[0]["type"], "log");
        assert_eq!(payloads[1]["type"], "result");
        assert_eq!(payloads[1]["job_id"], "job-test");

        let _ = std::fs::remove_dir_all(&dir);
        let _ = std::fs::remove_file(&params);
    }
}

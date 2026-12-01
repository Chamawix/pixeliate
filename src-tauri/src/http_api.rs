//! Pixeliate HTTP API Server
//!
//! A lightweight localhost HTTP server that allows external tools (LLMs, scripts,
//! VS Code Copilot, etc.) to control the Pixeliate pixel art editor.
//!
//! Endpoints:
//!   POST /command   — Execute an editor command (returns JSON result)
//!   GET  /state     — Get current project state summary
//!   GET  /screenshot— Get canvas as base64 PNG
//!   GET  /tools     — List available commands (MCP-style tool definitions)
//!   GET  /health    — Health check

use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tauri::{AppHandle, Emitter, Manager};
use tiny_http::{Header, Method, Response, Server};

/// Pending HTTP requests waiting for frontend responses.
/// Key: request_id, Value: (tx sender for the response)
type PendingMap = Arc<Mutex<HashMap<String, std::sync::mpsc::Sender<serde_json::Value>>>>;

/// Default port for the Pixeliate HTTP API
pub const DEFAULT_PORT: u16 = 7569;

/// Start the HTTP API server in a background thread.
pub fn start_server(app: AppHandle, port: u16) {
    let pending: PendingMap = Arc::new(Mutex::new(HashMap::new()));

    // Store a clone of the pending map in app state for the response command
    let pending_for_server = pending.clone();
    let pending_for_cmd = pending.clone();

    // Register the pending map so the Tauri command can access it
    // We use a simple approach: store in a thread-local via the manage system
    // Actually, we'll use a different approach - the command will be registered
    // with access to the pending map through managed state

    // The pending map needs to be accessible from the Tauri command.
    // We'll manage it as state.
    app.manage(PendingRequests {
        pending: pending_for_cmd,
    });

    std::thread::spawn(move || {
        let addr = format!("127.0.0.1:{}", port);
        let server = Server::http(&addr).unwrap_or_else(|e| {
            eprintln!("Failed to start HTTP API on {}: {}", addr, e);
            // Try next port
            let addr2 = format!("127.0.0.1:{}", port + 1);
            Server::http(&addr2).unwrap_or_else(|e| {
                panic!("Failed to start HTTP API: {}", e);
            })
        });

        eprintln!("Pixeliate HTTP API listening on http://{}", addr);

        for request in server.incoming_requests() {
            handle_request(request, &app, &pending_for_server);
        }
    });
}

/// Managed state holding the pending request map
pub struct PendingRequests {
    pub pending: PendingMap,
}

/// Handle a single HTTP request
fn handle_request(
    mut request: tiny_http::Request,
    app: &AppHandle,
    pending: &PendingMap,
) {
    let url = request.url().to_string();
    let method = request.method().clone();

    // CORS headers for all responses — use a generic helper
    let add_cors = |mut resp: Response<Box<dyn std::io::Read + Send>>| {
        let _ = resp.add_header(Header::from_bytes(&b"Access-Control-Allow-Origin"[..], &b"*"[..]).unwrap());
        let _ = resp.add_header(Header::from_bytes(&b"Access-Control-Allow-Methods"[..], &b"GET, POST, OPTIONS"[..]).unwrap());
        let _ = resp.add_header(Header::from_bytes(&b"Access-Control-Allow-Headers"[..], &b"Content-Type"[..]).unwrap());
        resp
    };

    // Handle CORS preflight
    if method == Method::Options {
        let empty: Box<dyn std::io::Read + Send> = Box::new(std::io::empty());
        let resp = Response::new(
            tiny_http::StatusCode(204),
            Vec::new(),
            empty,
            Some(0),
            None,
        );
        let _ = request.respond(add_cors(resp));
        return;
    }

    let is_get = |m: &Method| *m == Method::Get;
    let is_post = |m: &Method| *m == Method::Post;

    if is_get(&method) && url == "/health" {
        let body = serde_json::json!({
            "status": "ok",
            "app": "Pixeliate",
            "version": "1.0.0",
        });
        let _ = request.respond(add_cors(respond_json(&body)));
    } else if is_get(&method) && url == "/tools" {
        let tools = get_tool_definitions();
        let _ = request.respond(add_cors(respond_json(&tools)));
    } else if is_get(&method) && url == "/state" {
        let result = forward_to_frontend(app, pending, "get_state", serde_json::json!({}));
        let _ = request.respond(add_cors(respond_json(&result)));
    } else if is_get(&method) && url == "/screenshot" {
        let result = forward_to_frontend(app, pending, "get_screenshot", serde_json::json!({}));
        let _ = request.respond(add_cors(respond_json(&result)));
    } else if is_post(&method) && url == "/command" {
        let mut body = String::new();
        if let Err(e) = request.as_reader().read_to_string(&mut body) {
            let err = serde_json::json!({"status": "error", "message": format!("Failed to read body: {e}")});
            let _ = request.respond(add_cors(respond_json(&err)));
            return;
        }
        let cmd: serde_json::Value = match serde_json::from_str(&body) {
            Ok(v) => v,
            Err(e) => {
                let err = serde_json::json!({"status": "error", "message": format!("Invalid JSON: {e}")});
                let _ = request.respond(add_cors(respond_json(&err)));
                return;
            }
        };
        let command = cmd.get("command").and_then(|v| v.as_str()).unwrap_or("");
        let params = cmd.get("params").cloned().unwrap_or(serde_json::json!({}));
        let result = forward_to_frontend(app, pending, command, params);
        let _ = request.respond(add_cors(respond_json(&result)));
    } else if is_post(&method) && url == "/chat" {
        let mut body = String::new();
        if let Err(e) = request.as_reader().read_to_string(&mut body) {
            let err = serde_json::json!({"status": "error", "message": format!("Failed to read body: {e}")});
            let _ = request.respond(add_cors(respond_json(&err)));
            return;
        }
        let chat_req: serde_json::Value = match serde_json::from_str(&body) {
            Ok(v) => v,
            Err(e) => {
                let err = serde_json::json!({"status": "error", "message": format!("Invalid JSON: {e}")});
                let _ = request.respond(add_cors(respond_json(&err)));
                return;
            }
        };
        let result = forward_to_frontend(app, pending, "chat", chat_req);
        let _ = request.respond(add_cors(respond_json(&result)));
    } else {
        let err = serde_json::json!({
            "status": "error",
            "message": format!("Unknown endpoint: {} {}", method, url),
        });
        let _ = request.respond(add_cors(respond_json(&err).with_status_code(404)));
    }
}

/// Forward a command to the frontend via Tauri events and wait for the response.
fn forward_to_frontend(
    app: &AppHandle,
    pending: &PendingMap,
    command: &str,
    params: serde_json::Value,
) -> serde_json::Value {
    let request_id = format!("req_{}", uuid_like());

    let (tx, rx) = std::sync::mpsc::channel::<serde_json::Value>();

    // Register pending request
    {
        let mut map = pending.lock().unwrap();
        map.insert(request_id.clone(), tx);
    }

    // Emit event to frontend
    let event_payload = serde_json::json!({
        "request_id": request_id,
        "command": command,
        "params": params,
    });

    if app.emit("llm-command", event_payload).is_err() {
        // Clean up pending request
        let mut map = pending.lock().unwrap();
        map.remove(&request_id);
        return serde_json::json!({
            "status": "error",
            "message": "Failed to emit command event to frontend",
        });
    }

    // Wait for response with timeout. AI operations (model load + diffusion
    // generation) can take several minutes on low-end GPUs, so commands may
    // declare a custom timeout via the "timeout_secs" field (default 300s).
    let timeout_secs = params
        .get("timeout_secs")
        .and_then(|v| v.as_u64())
        .unwrap_or(300);
    match rx.recv_timeout(Duration::from_secs(timeout_secs)) {
        Ok(result) => result,
        Err(_) => {
            // Timeout — clean up
            let mut map = pending.lock().unwrap();
            map.remove(&request_id);
            serde_json::json!({
                "status": "error",
                "message": "Command timed out (60s). The frontend may be busy or unresponsive.",
            })
        }
    }
}

/// Generate a simple unique ID (timestamp + random)
fn uuid_like() -> String {
    use std::time::{SystemTime, UNIX_EPOCH};
    let ts = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis();
    let rand = ts % 100000;
    format!("{}{}", ts, rand)
}

/// Create a JSON HTTP response
fn respond_json(value: &serde_json::Value) -> Response<Box<dyn std::io::Read + Send>> {
    let body = serde_json::to_string(value).unwrap_or_else(|_| "{}".to_string());
    let bytes = body.into_bytes();
    Response::from_data(bytes)
        .with_header(
            Header::from_bytes(&b"Content-Type"[..], &b"application/json"[..]).unwrap(),
        )
        .with_status_code(200)
        .boxed()
}

/// Tauri command: frontend calls this to send the result of a command
#[tauri::command]
pub fn llm_command_response(
    state: tauri::State<PendingRequests>,
    request_id: String,
    result: serde_json::Value,
) -> Result<String, String> {
    let mut map = state.pending.lock().map_err(|e| e.to_string())?;
    if let Some(tx) = map.remove(&request_id) {
        let _ = tx.send(result);
        Ok("ok".to_string())
    } else {
        Err(format!("No pending request with id: {}", request_id))
    }
}

/// Get the port the HTTP API is running on (for display in UI)
#[tauri::command]
pub fn get_api_port() -> u16 {
    DEFAULT_PORT
}

/// Tool definitions for LLM consumption (MCP-style)
fn get_tool_definitions() -> serde_json::Value {
    serde_json::json!({
        "tools": [
            {
                "name": "get_state",
                "description": "Get the current editor state: canvas dimensions, layers, frames, tags, colors",
                "parameters": {}
            },
            {
                "name": "get_screenshot",
                "description": "Get the current canvas as a base64-encoded PNG image",
                "parameters": {}
            },
            {
                "name": "set_pixel",
                "description": "Set a single pixel at (x, y) to a given color",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "x": { "type": "integer", "description": "X coordinate (0-based)" },
                        "y": { "type": "integer", "description": "Y coordinate (0-based)" },
                        "color": { "type": "string", "description": "Hex color, e.g. #ff0000" }
                    },
                    "required": ["x", "y", "color"]
                }
            },
            {
                "name": "fill_rect",
                "description": "Fill a rectangle area with a solid color",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "x": { "type": "integer" },
                        "y": { "type": "integer" },
                        "w": { "type": "integer" },
                        "h": { "type": "integer" },
                        "color": { "type": "string", "description": "Hex color" }
                    },
                    "required": ["x", "y", "w", "h", "color"]
                }
            },
            {
                "name": "flood_fill",
                "description": "Flood fill from a point with a color (like paint bucket)",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "x": { "type": "integer" },
                        "y": { "type": "integer" },
                        "color": { "type": "string", "description": "Hex color" }
                    },
                    "required": ["x", "y", "color"]
                }
            },
            {
                "name": "clear_layer",
                "description": "Clear the active layer (or specified layer)",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "layer": { "type": "integer", "description": "Layer index (default: active)" }
                    }
                }
            },
            {
                "name": "resize_canvas",
                "description": "Resize the canvas to new dimensions (scales existing content)",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "width": { "type": "integer" },
                        "height": { "type": "integer" }
                    },
                    "required": ["width", "height"]
                }
            },
            {
                "name": "generate_art",
                "description": "AI-generate pixel art from a text prompt. Creates a new layer.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "prompt": { "type": "string", "description": "Description of the pixel art to generate" },
                        "width": { "type": "integer", "description": "Canvas width (default: current)" },
                        "height": { "type": "integer", "description": "Canvas height (default: current)" },
                        "steps": { "type": "integer", "description": "Inference steps (default: 30)" },
                        "colors": { "type": "integer", "description": "Color count quantization (default: 16)" },
                        "seed": { "type": "integer", "description": "Seed (-1 for random)" }
                    },
                    "required": ["prompt"]
                }
            },
            {
                "name": "remove_background",
                "description": "Remove the background of the current image using BiRefNet AI. Writes to active layer.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "bg_color": {
                            "type": "string",
                            "description": "Optional hex color for solid background (omit for transparent)"
                        }
                    }
                }
            },
            {
                "name": "upscale",
                "description": "Upscale the current image by an integer factor. Creates a new layer.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "scale": { "type": "integer", "description": "Scale factor (2, 3, or 4)" },
                        "ai_refine": { "type": "boolean", "description": "Use AI refinement (default: false)" }
                    }
                }
            },
            {
                "name": "select_layer",
                "description": "Select (activate) a layer by index or name",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "index": { "type": "integer", "description": "Layer index (0-based)" },
                        "name": { "type": "string", "description": "Layer name (alternative to index)" }
                    }
                }
            },
            {
                "name": "add_layer",
                "description": "Add a new empty layer",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": { "type": "string", "description": "Layer name" }
                    }
                }
            },
            {
                "name": "select_frame",
                "description": "Select (activate) a frame by index",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "index": { "type": "integer", "description": "Frame index (0-based)" }
                    },
                    "required": ["index"]
                }
            },
            {
                "name": "add_frame",
                "description": "Add a new animation frame (copies from active frame)",
                "parameters": {}
            },
            {
                "name": "duplicate_frame",
                "description": "Duplicate the active frame",
                "parameters": {}
            },
            {
                "name": "play_animation",
                "description": "Start or stop animation playback",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "play": { "type": "boolean", "description": "true to play, false to stop" }
                    }
                }
            },
            {
                "name": "export_png",
                "description": "Export the current frame as PNG",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "filename": { "type": "string", "description": "Output filename (default: auto-generated)" }
                    }
                }
            },
            {
                "name": "export_spritesheet",
                "description": "Export the full animation as a spritesheet with JSON metadata",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "layout": { "type": "string", "enum": ["horizontal", "per-tag", "grid"], "description": "Layout mode (default: per-tag)" },
                        "scale": { "type": "integer", "description": "Scale factor (default: 1)" }
                    }
                }
            },
            {
                "name": "save_project",
                "description": "Save the current project to a .pixial file",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "filename": { "type": "string", "description": "Output filename" }
                    }
                }
            },
            {
                "name": "undo",
                "description": "Undo the last action",
                "parameters": {}
            },
            {
                "name": "redo",
                "description": "Redo the last undone action",
                "parameters": {}
            }
        ]
    })
}

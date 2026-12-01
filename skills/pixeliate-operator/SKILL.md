---
name: pixeliate-operator
description: |
  Operate Pixeliate (the pixel art editor) programmatically via its HTTP API.
  Use when: the user wants to create/edit pixel art, generate AI sprites, build animations,
  export spritesheets, or asks you to "draw something in Pixeliate" / "use the pixel editor".
  Pixeliate must be running locally (it opens an HTTP API on localhost:7569).
---

# Pixeliate Operator Skill

## Overview
Pixeliate is a pixel art editor for game development with AI-powered sprite generation.
It exposes a local HTTP API at **`http://localhost:7569`** that allows you (the LLM)
to control every aspect of the editor: drawing, layers, animation frames, AI generation,
background removal, upscaling, and export.

## Prerequisites
- Pixeliate must be **running** on the user's machine
- The HTTP API is at `http://localhost:7569`
- No authentication needed — it's localhost only
- For embedded AI chat, Pixeliate auto-detects any running local LLM:
  - **llama.cpp** (`llama-server`) on `:8080` — preferred, lightest/fastest
  - **LM Studio** on `:1234`
  - **GPT4All** on `:4891`
  - **KoboldCpp** on `:5001`
  - Or any cloud OpenAI-compatible API (user provides URL + key)

## Quick Start

### 1. Check if Pixeliate is running
```bash
curl http://localhost:7569/health
```
Expected: `{"status":"ok","app":"Pixeliate",...}`

### 2. Discover available tools
```bash
curl http://localhost:7569/tools
```

### 3. Execute a command
```bash
curl -X POST http://localhost:7569/command \
  -H "Content-Type: application/json" \
  -d '{"command": "generate_art", "params": {"prompt": "green goblin sprite"}}'
```

## Available Commands

### Pixel Operations
| Command | Parameters | Description |
|---------|-----------|-------------|
| `set_pixel` | `x, y, color` (hex) | Set a single pixel |
| `fill_rect` | `x, y, w, h, color` | Fill a rectangle |
| `flood_fill` | `x, y, color` | Paint bucket fill |
| `clear_layer` | `layer?` | Clear active or specified layer |

### Canvas
| Command | Parameters | Description |
|---------|-----------|-------------|
| `resize_canvas` | `width, height` | Resize (scales content) |

### Layers
| Command | Parameters | Description |
|---------|-----------|-------------|
| `select_layer` | `index` or `name` | Activate a layer |
| `add_layer` | `name?` | Add empty layer |

### Animation
| Command | Parameters | Description |
|---------|-----------|-------------|
| `select_frame` | `index` | Activate frame |
| `add_frame` | — | Add frame (copies active) |
| `duplicate_frame` | — | Duplicate active frame |
| `play_animation` | `play` (bool) | Start/stop playback |

### AI (requires model loaded)
| Command | Parameters | Description |
|---------|-----------|-------------|
| `generate_art` | `prompt, width?, height?, steps?, colors?, seed?` | AI generate → new layer |
| `remove_background` | `bg_color?` (hex) | BiRefNet BG removal |
| `upscale` | `scale?, ai_refine?` | Upscale → new layer |

### Export
| Command | Parameters | Description |
|---------|-----------|-------------|
| `export_png` | `filename?` | Save current frame |
| `export_spritesheet` | `layout?, scale?` | Export sheet + JSON |
| `save_project` | `filename?` | Save .pixial project |

### Queries
| Command | Parameters | Description |
|---------|-----------|-------------|
| `get_state` | — | Canvas size, layers, frames, tags |
| `get_screenshot` | — | Canvas as base64 PNG |

### History
| Command | Parameters | Description |
|---------|-----------|-------------|
| `undo` | — | Undo last action |
| `redo` | — | Redo |

## Workflow Examples

### Generate a sprite and remove its background
```bash
# 1. Generate
curl -X POST http://localhost:7569/command -H "Content-Type: application/json" \
  -d '{"command":"generate_art","params":{"prompt":"knight warrior 32x32","width":32,"height":32}}'

# 2. Remove background
curl -X POST http://localhost:7569/command -H "Content-Type: application/json" \
  -d '{"command":"remove_background","params":{}}'

# 3. Export
curl -X POST http://localhost:7569/command -H "Content-Type: application/json" \
  -d '{"command":"export_png","params":{"filename":"knight.png"}}'
```

### Create a walk cycle animation
```bash
# 1. Generate base sprite
curl -X POST http://localhost:7569/command -H "Content-Type: application/json" \
  -d '{"command":"generate_art","params":{"prompt":"goblin walk cycle frame 1"}}'

# 2. Add frames
curl -X POST http://localhost:7569/command -H "Content-Type: application/json" \
  -d '{"command":"add_frame","params":{}}'

# 3. Generate variations on each frame
curl -X POST http://localhost:7569/command -H "Content-Type: application/json" \
  -d '{"command":"select_frame","params":{"index":1}}'

# 4. Export spritesheet
curl -X POST http://localhost:7569/command -H "Content-Type: application/json" \
  -d '{"command":"export_spritesheet","params":{"layout":"horizontal","scale":2}}'
```

### Draw a simple pattern pixel by pixel
```bash
# Draw a 4x4 red square at (10,10)
curl -X POST http://localhost:7569/command -H "Content-Type: application/json" \
  -d '{"command":"fill_rect","params":{"x":10,"y":10,"w":4,"h":4,"color":"#ff0000"}}'

# Set individual pixels
curl -X POST http://localhost:7569/command -H "Content-Type: application/json" \
  -d '{"command":"set_pixel","params":{"x":5,"y":5,"color":"#00ff00"}}'
```

## Response Format
All commands return JSON:
```json
{
  "status": "ok" | "error",
  "message": "Description of what happened",
  ...additional data
}
```

## Timeout Note
AI operations (generate_art, remove_background, upscale) can take 5-60 seconds
depending on hardware. The HTTP API has a 60-second timeout. GPU is much faster than CPU.

## Tips
- Always call `get_state` first to understand the current canvas
- AI generation creates a **new layer** (non-destructive)
- Use `get_screenshot` to see the current canvas as an image
- LoRA models can be loaded through the UI for specific art styles

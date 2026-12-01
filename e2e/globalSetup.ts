import { spawn, ChildProcessWithoutNullStreams } from 'child_process';
import path from 'path';
import fs from 'fs';
import { fileURLToPath } from 'url';

// Launch the real Pixeliate Tauri app with a remote-debugging-port so
// Playwright can connect to its WebView2 via CDP.

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
// PIXELIATE_APP_BINARY lets a worker point the tests at a binary built in
// another target dir (the default one can be locked by a concurrent build).
const APP_BINARY = process.env.PIXELIATE_APP_BINARY
  ? path.resolve(process.env.PIXELIATE_APP_BINARY)
  : path.resolve(__dirname, '../src-tauri/target/debug/pixeliate.exe');

const DEBUG_PORT = 9222;

declare global {
  var __PIXELIATE_APP__: ChildProcessWithoutNullStreams | undefined;
}

export default async function globalSetup() {
  if (!fs.existsSync(APP_BINARY)) {
    throw new Error(`App binary not found: ${APP_BINARY}. Run 'npm run tauri -- build --debug' first.`);
  }

  const proc = spawn(APP_BINARY, [], {
    env: {
      ...process.env,
      // WebView2 picks up extra Chromium flags from this variable, enabling CDP.
      WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: `--remote-debugging-port=${DEBUG_PORT}`,
      // Fast mode: sidecar uses 256x256 gen resolution instead of 512x512.
      // Quality is irrelevant for E2E tests — we just need valid pixels fast.
      PIXELIATE_FAST: "1",
      // The generation jobs (image_from_text, character_views) answer with existing results: no GPU in tests.
      // (PIXELIATE_E2E_REAL_GPU=1 turns it off for tests/real-gpu.spec.ts: one real Krea2 run, owner-only)
      PIXELIATE_FAKE_GPU_JOBS: process.env.PIXELIATE_E2E_REAL_GPU === "1" ? "" : "1",
    },
    stdio: 'pipe',
    shell: false,
    windowsHide: false, // keep the app visible for headed interactions
  });

  globalThis.__PIXELIATE_APP__ = proc;

  proc.stdout.on('data', (d) => console.log(`[app] ${d}`));
  proc.stderr.on('data', (d) => console.error(`[app] ${d}`));

  proc.on('exit', (code) => {
    console.log(`[app] exited with code ${code}`);
    globalThis.__PIXELIATE_APP__ = undefined;
  });

  // Wait for CDP endpoint to be ready
  const start = Date.now();
  while (Date.now() - start < 60_000) {
    try {
      const res = await fetch(`http://127.0.0.1:${DEBUG_PORT}/json/version`);
      if (res.ok) {
        console.log(`[globalSetup] Pixeliate CDP ready on port ${DEBUG_PORT}`);
        return;
      }
    } catch { /* not ready yet */ }
    await new Promise((r) => setTimeout(r, 500));
  }

  throw new Error(`Pixeliate did not expose CDP on port ${DEBUG_PORT} within 60 seconds`);
}

// Stop the Pixeliate app after all tests complete.

export default async function globalTeardown() {
  const proc = globalThis.__PIXELIATE_APP__;
  if (proc && !proc.killed) {
    proc.kill('SIGTERM');
    // Give the process a moment to shut down cleanly
    await new Promise((r) => setTimeout(r, 2_000));
    if (!proc.killed) {
      proc.kill('SIGKILL');
    }
  }
}

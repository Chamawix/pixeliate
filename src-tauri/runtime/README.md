# runtime/

The Python that ships inside the installer. It is **built, not committed**: run
`python tools/build_runtime.py` before `npm run tauri build`. Everything here except this file is git-ignored.
Without it the app falls back to `PIXELIATE_PYTHON`, a `.venv` next to the sources, or the system Python.

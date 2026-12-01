"""Dependency management for the sprite pipeline.

Installs missing Python deps lazily (mirrors install_torch pattern) and
pre-downloads the BiRefNet ONNX weights so first sprite generation
doesn't stall on a ~1GB download.
"""
import os
import subprocess
import sys


SPRITE_DEPS = ["rembg", "onnxruntime", "opencv-python-headless", "scikit-learn"]


def missing_deps() -> list:
    """Return the list of pipeline deps not yet importable."""
    import importlib
    missing = []
    for mod, pkg in [("rembg", "rembg"), ("cv2", "opencv-python-headless"),
                     ("sklearn", "scikit-learn")]:
        try:
            importlib.import_module(mod)
        except ImportError:
            missing.append(pkg)
    try:
        import onnxruntime  # noqa: F401
    except ImportError:
        missing.append("onnxruntime")
    return missing


def install_deps(progress_callback=None) -> dict:
    """pip-install missing deps. Returns {"status", "message"}."""
    missing = missing_deps()
    if not missing:
        return {"status": "ok", "message": "All sprite pipeline deps installed."}

    def _log(m):
        if progress_callback:
            progress_callback(m)

    _log(f"Installing: {', '.join(missing)}")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install"] + missing,
            capture_output=True, text=True, timeout=1200,
        )
        if result.returncode != 0:
            return {"status": "error",
                    "message": f"pip failed: {result.stderr[-400:]}"}
        return {"status": "ok", "message": f"Installed: {', '.join(missing)}"}
    except subprocess.TimeoutExpired:
        return {"status": "error", "message": "pip install timed out (20 min)"}


def prefetch_birefnet(u2net_home=None) -> dict:
    """Download the BiRefNet ONNX weights now (idempotent).

    Uses rembg's own pooch downloader — same URL, same MD5, same cache
    location (~/.u2net/birefnet-portrait.onnx) as runtime usage.
    """
    def _log(m):
        print(m, file=sys.stderr)

    try:
        from rembg.sessions.birefnet_portrait import BiRefNetSessionPortrait
        path = BiRefNetSessionPortrait.download_models()
        return {"status": "ok", "message": f"BiRefNet cached: {path}",
                "path": str(path)}
    except Exception as e:
        return {"status": "error",
                "message": f"BiRefNet prefetch failed: {e}"}

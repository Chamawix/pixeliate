#!/usr/bin/env python3
"""Assemble the Python that ships inside the installer, for Windows x64, Linux x86_64 and macOS (arm64, x86_64).

    python tools/build_runtime.py --sha256 <pin>            # downloads, then builds src-tauri/runtime/ for THIS machine
    python tools/build_runtime.py --check                    # only checks that src-tauri/runtime/ works
    python tools/build_runtime.py --platform linux-x86_64 --print-url   # the URL and pinned hash, downloads nothing

Platforms (the keys of RUNTIMES): windows-x86_64, linux-x86_64, macos-arm64, macos-x86_64.

  - Windows: the official "embeddable" Python 3.12.8 of python.org (a zip, unchanged since the first installer).
  - Linux and macOS: the "install_only" archives of python-build-standalone, CPython 3.12.16, release 20261124
    (https://github.com/astral-sh/python-build-standalone). Licence: PSF, listed in NOTICE.
    The sha256 of each archive comes from that release's SHA256SUMS file.

What it does, on the machine that BUILDS the installer (never on the user's machine):
  1. downloads the archive of the platform, checks its sha256 (refused on a mismatch) and unpacks it into
     src-tauri/runtime/ (Windows: python.exe at the top; Linux/macOS: bin/python3);
  2. Windows only: turns on site-packages in the `python3xx._pth` file;
  3. installs the packages the job runner needs into it with pip: Pillow and numpy, wheels only (about 35 MB).
     The job runner is CPU Python: no torch, no GPU libraries. ComfyUI brings its own Python for the models.
  4. runs the job runner's `capabilities` job with it, as a smoke test.

The build runs only on the system it is made for (the smoke test runs the interpreter); --print-url and
--platform work anywhere. The result is `src-tauri/runtime/` (git-ignored, except its README). Tauri bundles it,
and the app uses `runtime/python.exe` (Windows) or `runtime/bin/python3` (Linux, macOS) before any other Python
(see resolve_python in src-tauri/src/pipeline.rs).
Licences: Python (PSF), Pillow (HPND), numpy (BSD-3): all listed in NOTICE.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
RUNTIME = ROOT / "src-tauri" / "runtime"
PY_VERSION = "3.12.8"                       # the Windows embeddable Python
PBS_TAG = "20261124"                        # python-build-standalone release (SHA256SUMS of that release pins the hashes)
PBS_PY = "3.12.16"
PBS_BASE = "https://github.com/astral-sh/python-build-standalone/releases/download/%s/" % PBS_TAG
PACKAGES = ["pillow", "numpy", "scipy"]   # scipy: the 3D creature chain (py3d) fits surfaces and skin weights


class Runtime(NamedTuple):
    url: str
    sha256: str | None          # pinned: the build refuses another archive. None = the build needs --sha256
    archive: str                # "zip" (python.org embeddable) or "tar" (python-build-standalone)
    interpreter: tuple          # path under runtime/ : ("python.exe",) or ("bin", "python3")
    site: tuple                 # where pip installs, under runtime/
    pip_platforms: tuple        # pip --platform tags: wheels only, nothing is compiled


def _pbs(triple: str) -> str:
    return PBS_BASE + "cpython-%s%%2B%s-%s-install_only.tar.gz" % (PBS_PY, PBS_TAG, triple)


RUNTIMES = {
    "windows-x86_64": Runtime(
        url="https://www.python.org/ftp/python/%s/python-%s-embed-amd64.zip" % (PY_VERSION, PY_VERSION),
        sha256="8d3f33be9eb810f23c102f08475af2854e50484b8e4e06275e937be61ce3d2fb",
        archive="zip",
        interpreter=("python.exe",),
        site=("Lib", "site-packages"),
        pip_platforms=("win_amd64",),
    ),
    "linux-x86_64": Runtime(
        url=_pbs("x86_64-unknown-linux-gnu"),
        sha256="6774c7f49ee21c1723f7ac91961a5bf9f3ee3ae6e4d82ff58bd358958b546461",
        archive="tar",
        interpreter=("bin", "python3"),
        site=("lib", "python3.12", "site-packages"),
        pip_platforms=("manylinux_2_28_x86_64",),
    ),
    "macos-arm64": Runtime(
        url=_pbs("aarch64-apple-darwin"),
        sha256="431b99a9c2cdd37ad9b06e425be0e520d2dbce0552abe454257abef592fe3634",
        archive="tar",
        interpreter=("bin", "python3"),
        site=("lib", "python3.12", "site-packages"),
        # scipy ships arm64 wheels for macOS 12+ (and 14+); 11_0 matched nothing (release run of 2026-12-08)
        pip_platforms=("macosx_12_0_arm64",),
    ),
    "macos-x86_64": Runtime(
        url=_pbs("x86_64-apple-darwin"),
        sha256="ccce24cfd3f56f62561d2c9480fcc567ca3a9bac68450cd73e11aeb631befa1f",
        archive="tar",
        interpreter=("bin", "python3"),
        site=("lib", "python3.12", "site-packages"),
        pip_platforms=("macosx_10_13_x86_64",),
    ),
}


def entry(key: str) -> Runtime:
    """The table row of a platform key ("linux-x86_64"...). Exits with a clear message when unknown."""
    if key not in RUNTIMES:
        sys.exit("no runtime for %r (known: %s)" % (key, ", ".join(sorted(RUNTIMES))))
    return RUNTIMES[key]


def host_platform(os_name: str | None = None, plat: str | None = None, machine: str | None = None) -> str | None:
    """The platform key of this machine (or of the given os.name / sys.platform / platform.machine()),
    or None when the table has no runtime for it."""
    os_name = os.name if os_name is None else os_name
    plat = sys.platform if plat is None else plat
    machine = (platform.machine() if machine is None else machine).lower()
    if os_name == "nt":
        return "windows-x86_64" if machine in ("amd64", "x86_64") else None
    if plat.startswith("linux"):
        return "linux-x86_64" if machine in ("x86_64", "amd64") else None
    if plat == "darwin":
        if machine == "arm64":
            return "macos-arm64"
        if machine in ("x86_64", "amd64"):
            return "macos-x86_64"
    return None


def interpreter_of(root: Path, key: str) -> Path:
    """runtime/python.exe on Windows, runtime/bin/python3 on Linux and macOS."""
    return root.joinpath(*entry(key).interpreter)


def site_of(root: Path, key: str) -> Path:
    return root.joinpath(*entry(key).site)


def download(url: str, dest: Path) -> str:
    print("download", url)
    with urllib.request.urlopen(url, timeout=120) as resp:  # noqa: S310 (fixed https url in RUNTIMES)
        data = resp.read()
    dest.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    print("  %d bytes, sha256 %s" % (len(data), digest))
    return digest


def extract_tar(archive: Path, dest: Path) -> None:
    """python-build-standalone archives hold one top folder ("python/"): its content goes straight into dest."""
    with tarfile.open(archive, "r:gz") as tar:
        members = []
        for member in tar.getmembers():
            _, sep, rest = member.name.partition("/")
            if not sep or not rest:
                continue
            member.name = rest
            members.append(member)
        tar.extractall(dest, members=members, filter="data")


def pip_command(python: str, rt: Runtime, site: Path) -> list:
    """pip of the machine that builds, aimed at the target's tags: wheels only, nothing is compiled."""
    cmd = [python, "-m", "pip", "install", "--target", str(site), "--only-binary=:all:"]
    for tag in rt.pip_platforms:
        cmd += ["--platform", tag]
    cmd += ["--python-version", PY_VERSION.rsplit(".", 1)[0], "--implementation", "cp", "--upgrade", *PACKAGES]
    return cmd


def build(key: str, expected_sha256: str | None) -> None:
    if key != host_platform():
        sys.exit("build %s on its own system (this machine is %s): the smoke test runs the interpreter"
                 % (key, host_platform()))
    rt = entry(key)
    pinned = (rt.sha256 or "").lower() or None
    if expected_sha256 and pinned and expected_sha256.lower() != pinned:
        sys.exit("--sha256 differs from the hash pinned for %s in tools/build_runtime.py" % key)
    expected = (expected_sha256 or pinned or "").lower()
    if not expected:
        sys.exit("no pinned sha256 for %s: pass --sha256 (refused otherwise)" % key)
    RUNTIME.mkdir(parents=True, exist_ok=True)
    archive = RUNTIME / ("_python-embed.zip" if rt.archive == "zip" else "_python-standalone.tar.gz")
    digest = download(rt.url, archive)
    if digest != expected:
        archive.unlink()
        sys.exit("sha256 mismatch: expected %s" % expected)
    if rt.archive == "zip":
        with zipfile.ZipFile(archive) as z:
            z.extractall(RUNTIME)
        pth = next(RUNTIME.glob("python3*._pth"))
        lines = [l for l in pth.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#import site")]
        lines = [l for l in lines if l != "import site"]
        lines += ["Lib\\site-packages", "import site"]
        pth.write_text("\n".join(lines) + "\n", encoding="utf-8")
    else:
        extract_tar(archive, RUNTIME)
    archive.unlink()
    site = site_of(RUNTIME, key)
    site.mkdir(parents=True, exist_ok=True)
    subprocess.run(pip_command(sys.executable, rt, site), check=True)
    check(key)


def check(key: str | None = None) -> None:
    key = key or host_platform()
    if key is None or key != host_platform():
        sys.exit("--check runs the interpreter: run it on the system the runtime is for")
    py = interpreter_of(RUNTIME, key)
    if not py.is_file():
        sys.exit("no %s: run `python tools/build_runtime.py` first" % py)
    code = "import PIL, numpy, scipy, sys; print('runtime ok', sys.version.split()[0], PIL.__version__, numpy.__version__, scipy.__version__)"
    done = subprocess.run([str(py), "-I", "-c", code], capture_output=True, text=True)
    print(done.stdout.strip() or done.stderr.strip())
    if done.returncode != 0:
        sys.exit("the runtime cannot import Pillow, numpy and scipy")
    env = dict(os.environ, PIXELIATE_RESEARCH_DIR=str(RUNTIME / "none"))
    params = RUNTIME / "_check.json"
    params.write_text("{}", encoding="utf-8")
    done = subprocess.run([str(py), str(ROOT / "src-tauri" / "jobs" / "run_job.py"), "capabilities", str(params)],
                          capture_output=True, text=True, env=env)
    params.unlink()
    if '"status": "ok"' not in done.stdout:
        sys.exit("the job runner fails with this runtime:\n%s\n%s" % (done.stdout[-600:], done.stderr[-600:]))
    print("job runner ok with the embedded Python")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="only test the existing runtime")
    ap.add_argument("--sha256", help="expected sha256 of the archive (must match the pinned one when there is one)")
    ap.add_argument("--platform", help="one of: %s (default: this machine)" % ", ".join(sorted(RUNTIMES)))
    ap.add_argument("--print-url", action="store_true", help="print the URL and the pinned hash, download nothing")
    args = ap.parse_args(argv)
    key = args.platform or host_platform()
    if key is None:
        sys.exit("no runtime for this machine: use --platform (%s)" % ", ".join(sorted(RUNTIMES)))
    if args.print_url:
        rt = entry(key)
        print(json.dumps({"platform": key, "url": rt.url, "sha256": rt.sha256,
                          "interpreter": "/".join(rt.interpreter)}, indent=1))
        return
    check(key) if args.check else build(key, args.sha256)


if __name__ == "__main__":
    main()

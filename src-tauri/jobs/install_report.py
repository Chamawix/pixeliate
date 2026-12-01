"""Install report (W27): a short report of this machine and of what worked, shared BY THE USER.

Nothing is sent by the app. The job builds the report, the app shows it in full, and it opens GitHub on a
prefilled issue form: the user reads it and posts it (a public issue with the label install-report).
The format is documented in docs/INSTALL_REPORTS.md and read back by tools/install_reports.py: a key changed
here is a key changed there.

Data minimisation: no name, no user name, no absolute path, no IP, no unique id. Only the keys of KEYS.
Stdlib only, and no import of gen_jobs at module level (gen_jobs imports this module).
"""
from __future__ import annotations

import getpass
import os
import platform
import re
import sys
import urllib.parse
from pathlib import Path

REPORT_FORMAT = 1
REPO = "Chamawix/pixeliate"
ISSUE_URL = "https://github.com/%s/issues/new" % REPO
FORM = "install_report.yml"                # .github/ISSUE_TEMPLATE/install_report.yml
URL_LIMIT = 7000                           # GitHub accepts longer URLs; we stay well below
OUTCOMES = ("It works", "It partly works", "It does not work")
MAX_ERRORS = 5                             # the last errors of the session
FIELD_LIMIT = 120                          # a header value is cut to this many characters
ERROR_LIMIT = 400
NOTE_LIMIT = 500
TRUNCATED = " (truncated)"
KEYS = ("report", "pixeliate", "os", "os_version", "arch", "cpu_model", "cpu_cores", "ram_gb", "gpu",
        "gpu_vram_gb", "gpu_vendor", "tier", "python", "comfyui", "comfyui_running", "node_pack", "gallery",
        "outcome", "note", "errors")
PACK_NAME = "comfyui-pixeliate"            # comfy_live.PACK_NAME
# Words too common to be a user name: never replaced in a text.
_GENERIC_NAMES = {"user", "users", "admin", "public", "default", "system", "test", "root", "guest"}

_WIN_DRIVE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/][^\s\"'<>|*?]*")
_UNIX_HOME = re.compile(r"(?<![\w.:/~])/(?:home|Users|root)/[^\s\"'<>|]*")
_UNIX_ABS = re.compile(r"(?<![\w.:/~])/[\w.\-]+(?:/[\w.\-]*)+")
_BS_PATH = re.compile(r"(?<![\w.])\\{1,2}[\w.\-]+(?:\\[\w.\-]+)+")
_LINE = re.compile(r"^([a-z][a-z0-9_]*):(?: (.*))?$")
_REPORT_LINE = re.compile(r"^report:\s*(\d+)\s*$")


class _Capture:
    """Receives the result of a job that is called as a function (job_capabilities), without a process."""

    def __init__(self):
        self.data = {}

    def result(self, **fields):
        self.data.update(fields)

    def log(self, message, stream=None):
        pass

    def progress(self, message, stage=None, pct=None):
        pass


def _user_names():
    names = set()
    for var in ("USERNAME", "USER", "LOGNAME"):
        value = os.environ.get(var, "").strip()
        if len(value) >= 3:
            names.add(value)
    try:
        value = getpass.getuser().strip()
        if len(value) >= 3:
            names.add(value)
    except Exception:  # noqa: BLE001  (no user name available: nothing to remove)
        pass
    return [n for n in sorted(names, key=len, reverse=True) if n.lower() not in _GENERIC_NAMES]


def sanitize(text) -> str:
    """The text with every path and every user name taken out: home folder, drive paths (X:\\...),
    /home/<u>/..., /Users/<u>/..., any other absolute path, and the user name. Each one becomes <path> or <user>."""
    s = "" if text is None else str(text)
    home = os.path.expanduser("~")
    if home and home != "~":
        for variant in {home, home.replace("\\", "/"), home.replace("/", "\\")}:
            s = re.sub(re.escape(variant) + r"[^\s\"'<>|]*", "<path>", s, flags=re.I)
    s = _WIN_DRIVE.sub("<path>", s)
    s = _UNIX_HOME.sub("<path>", s)
    s = _BS_PATH.sub("<path>", s)
    s = _UNIX_ABS.sub("<path>", s)
    for name in _user_names():
        s = re.sub(r"(?<!\w)%s(?!\w)" % re.escape(name), "<user>", s, flags=re.I)
    return s


def _field(value, limit=FIELD_LIMIT) -> str:
    """One line, sanitised, no code fence inside, cut to limit (with a marker)."""
    s = sanitize(value).replace("```", "'''")
    s = " ".join(s.split())
    if len(s) > limit:
        s = s[:max(0, limit - len(TRUNCATED))].rstrip() + TRUNCATED
    return s


def _cut(text, cap) -> str:
    """The text shortened to cap characters for the URL budget; the marker says it was cut."""
    s = str(text or "")
    if len(s) <= cap:
        return s
    return s[:max(0, cap - len(TRUNCATED))].rstrip() + TRUNCATED


def _os_info():
    """-> (os name, os version, architecture). Windows 11 starts at build 22000."""
    system = platform.system()
    machine = platform.machine() or "unknown"
    if system == "Windows":
        version = platform.version() or platform.release()
        parts = version.split(".")
        build = int(parts[2]) if len(parts) >= 3 and parts[2].isdigit() else 0
        return ("Windows 11" if build >= 22000 else "Windows 10"), version, machine
    if system == "Darwin":
        return "macOS", platform.mac_ver()[0] or platform.release(), machine
    if system == "Linux":
        return "Linux", platform.release(), machine
    return (system or "unknown"), (platform.release() or "unknown"), machine


def python_kind() -> str:
    """Which Python runs the jobs: embedded (the runtime shipped next to the app), dev (a venv of the
    checkout or of the research tree), or system."""
    try:
        exe = Path(sys.executable).resolve()
    except (OSError, RuntimeError):
        return "system"
    parts = {p.lower() for p in exe.parts}
    if ".venv" in parts or ".pixial" in parts:
        return "dev"
    if exe.parent.name.lower() == "runtime" or (exe.parent / "pixeliate.exe").exists():
        return "embedded"
    return "system"


def _node_pack_linked(comfy) -> bool:
    if not comfy or not comfy.get("custom_nodes"):
        return False
    return (Path(comfy["custom_nodes"]) / PACK_NAME).exists()


def build_report(hardware, capabilities, app_version, errors, outcome, note) -> str:
    """The report as a fenced block of `key: value` lines (fixed order, see KEYS). Every free text is sanitised.

    hardware      : gen_jobs.probe_hardware() (gpu, ram_gb, cpu, tier)
    capabilities  : gen_jobs.job_capabilities() data (comfy, comfy_up, gallery)
    errors        : the last job error messages of the session (the last MAX_ERRORS are kept)
    outcome       : one of OUTCOMES, or "" when the user has not chosen yet
    note          : what the user typed (optional)
    """
    hw = hardware or {}
    cap = capabilities or {}
    gpu = hw.get("gpu") or None
    cpu = hw.get("cpu") or {}
    comfy = cap.get("comfy") or None
    os_name, os_version, arch = _os_info()
    errs = [str(e) for e in (errors or [])][-MAX_ERRORS:]
    lines = [
        "report: %d" % REPORT_FORMAT,
        "pixeliate: %s" % _field(app_version or "unknown", 40),
        "os: %s" % _field(os_name, 40),
        "os_version: %s" % _field(os_version, 60),
        "arch: %s" % _field(arch, 20),
        "cpu_model: %s" % _field(cpu.get("name") or "unknown"),
        "cpu_cores: %s" % (cpu.get("cores") or cpu.get("threads") or "unknown"),
        "ram_gb: %s" % (hw.get("ram_gb") or "unknown"),
        "gpu: %s" % (_field(gpu.get("name") or "unknown") if gpu else "none"),
        "gpu_vram_gb: %s" % ((gpu.get("vram_gb") if gpu.get("vram_gb") is not None else "unknown") if gpu else "none"),
        "gpu_vendor: %s" % (_field(gpu.get("vendor") or "unknown", 40) if gpu else "none"),
        "tier: %s" % _field(hw.get("tier") or "unknown", 40),
        "python: %s" % python_kind(),
        "comfyui: %s" % ("found" if comfy else "missing"),
        "comfyui_running: %s" % ("yes" if cap.get("comfy_up") else "no"),
        "node_pack: %s" % ("linked" if _node_pack_linked(comfy) else "not linked"),
        "gallery: %s" % (cap.get("gallery") if cap.get("gallery") is not None else "unknown"),
        "outcome: %s" % _field(outcome or "", 40),
        "note: %s" % _field(note or "", NOTE_LIMIT),
        "errors: %d" % len(errs),
    ]
    lines += ["error_%d: %s" % (i, _field(e, ERROR_LIMIT)) for i, e in enumerate(errs, 1)]
    return "```text\n" + "\n".join(line.rstrip() for line in lines) + "\n```"


def parse_report(text) -> dict:
    """The inverse of build_report. Tolerant: extra text before or after the block is ignored, and the block
    ends at the first line that is not `key: value` (the closing fence, a heading). No `report:` line -> {}.

    -> {"report": int, <key>: str for each key, "errors": [str], "error_count": int}
    """
    lines = str(text or "").splitlines()
    start = None
    for i, line in enumerate(lines):
        m = _REPORT_LINE.match(line.strip())
        if m:
            start = i
            break
    if start is None:
        return {}
    out = {"report": int(_REPORT_LINE.match(lines[start].strip()).group(1)), "errors": []}
    for line in lines[start + 1:]:
        m = _LINE.match(line.rstrip())
        if not m:
            break
        key, value = m.group(1), (m.group(2) or "").rstrip()
        if key.startswith("error_") and key[6:].isdigit():
            out["errors"].append(value)
        elif key == "errors":
            out["error_count"] = int(value) if value.isdigit() else len(out["errors"])
        else:
            out[key] = value
    out.setdefault("error_count", len(out["errors"]))
    return out


def issue_url(app_version, outcome, report) -> str:
    """The prefilled GitHub issue-form URL. Its parameters are the ids of install_report.yml (outcome, report)."""
    title = "Install report: %s (Pixeliate %s)" % (outcome or "outcome not chosen", _field(app_version or "?", 40))
    query = urllib.parse.urlencode(
        [("template", FORM), ("title", title), ("outcome", outcome or ""), ("report", report)],
        quote_via=urllib.parse.quote)
    return "%s?%s" % (ISSUE_URL, query)


# Successive attempts to fit the URL: the errors are cut first (the note is kept whole), then the note.
_FIT_STEPS = [(400, NOTE_LIMIT), (200, NOTE_LIMIT), (100, NOTE_LIMIT), (40, NOTE_LIMIT),
              (40, 200), (40, 60), (40, 0)]


def _fit(hardware, capabilities, app_version, errors, outcome, note):
    """-> (report, url). The URL stays under URL_LIMIT; a cut text says (truncated) in the report itself."""
    errs = [str(e) for e in (errors or []) if str(e).strip()][-MAX_ERRORS:]
    note = str(note or "")
    report = url = None
    for err_cap, note_cap in _FIT_STEPS:
        report = build_report(hardware, capabilities, app_version,
                              [_cut(e, err_cap) for e in errs], outcome, _cut(note, note_cap))
        url = issue_url(app_version, outcome, report)
        if len(url) <= URL_LIMIT:
            return report, url
    report = build_report(hardware, capabilities, app_version, [], outcome, "(truncated)")
    return report, issue_url(app_version, outcome, report)


def job_install_report(job, params):
    """Job `install_report` (CPU): {app_version, errors: [str], outcome, note} -> {report, url}.

    Calls the hardware probe and the capabilities of gen_jobs (imported here: no import cycle). Nothing is sent."""
    import gen_jobs  # noqa: PLC0415  (lazy: gen_jobs imports this module)
    outcome = str(params.get("outcome") or "").strip()
    if outcome and outcome not in OUTCOMES:
        raise ValueError("resultat inconnu : %s (attendu : %s)" % (outcome, ", ".join(OUTCOMES)))
    app_version = str(params.get("app_version") or "").strip()
    errors = params.get("errors") or []
    if not isinstance(errors, list):
        errors = []
    note = params.get("note") or ""
    cap = _Capture()
    gen_jobs.job_capabilities(cap, {})
    hardware = gen_jobs.probe_hardware()
    report, url = _fit(hardware, cap.data, app_version, errors, outcome, str(note))
    job.result(report=report, url=url)
    return 0

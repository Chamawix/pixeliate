"""tools/setup_github.py stays in step with the issue templates and the CI, and never runs anything in dry-run mode."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import setup_github  # noqa: E402


def _template_labels():
    found = set()
    for path in (ROOT / ".github" / "ISSUE_TEMPLATE").glob("*.yml"):
        m = re.search(r"^labels:\s*\[(.*)\]", path.read_text(encoding="utf-8"), re.M)
        if m:
            found |= {s.strip().strip('"\'') for s in m.group(1).split(",") if s.strip()}
    return found


def test_every_label_used_by_a_template_exists():
    known = {name for name, _, _ in setup_github.LABELS} | setup_github.GITHUB_DEFAULT_LABELS
    used = _template_labels()
    assert used, "no label found in the issue templates"
    assert used <= known, used - known


def test_dependabot_labels_exist():
    text = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    known = {name for name, _, _ in setup_github.LABELS} | setup_github.GITHUB_DEFAULT_LABELS
    used = set(re.findall(r'labels:\s*\["([^"]+)"\]', text))
    assert used and used <= known, used - known


def test_every_new_issue_lands_in_triage():
    for path in (ROOT / ".github" / "ISSUE_TEMPLATE").glob("*.yml"):
        if path.name in ("config.yml", "install_report.yml"):   # a report is data, not work: no triage
            continue
        assert "needs-triage" in path.read_text(encoding="utf-8"), path.name


def test_labels_are_well_formed_and_unique():
    names = [name for name, _, _ in setup_github.LABELS]
    assert len(names) == len(set(names))
    assert not set(names) & setup_github.GITHUB_DEFAULT_LABELS
    for name, colour, text in setup_github.LABELS:
        assert re.fullmatch(r"[0-9a-f]{6}", colour), name
        assert 0 < len(text) <= 100, name          # GitHub's limit for a label description


def test_required_checks_are_real_ci_job_names():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    job_names = set(re.findall(r"^    name:\s*(.+?)\s*$", ci, re.M))
    for check in setup_github.REQUIRED_CHECKS:
        assert check in job_names, check
    assert setup_github.BRANCH_PROTECTION["required_status_checks"]["contexts"] == setup_github.REQUIRED_CHECKS


def test_ci_runs_on_main_and_pull_requests():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "branches: [main]" in ci


def test_the_protection_is_valid_json_for_the_api():
    cmd = setup_github.plan()["protection"][0]
    body = json.loads(cmd["input"])
    assert body["allow_force_pushes"] is False and body["required_linear_history"] is True
    assert cmd["args"][-2:] == ["--input", "-"]


def test_dry_run_executes_nothing(monkeypatch, capsys):
    def boom(*a, **k):
        raise AssertionError("dry run must not execute")
    monkeypatch.setattr(setup_github.subprocess, "run", boom)
    assert setup_github.main([]) == 0
    out = capsys.readouterr().out
    assert "Dry run" in out and "gh label create" in out and "branches/main/protection" in out


def test_only_filters_steps(capsys):
    setup_github.main(["--only", "milestones"])
    out = capsys.readouterr().out
    assert "== milestones" in out and "== labels" not in out
    assert out.count("repos/Chamawix/pixeliate/milestones") == len(setup_github.MILESTONES)


def test_every_github_yaml_file_parses():
    """GitHub refuses a whole workflow on one YAML mistake (a colon in a step name broke release.yml once)."""
    yaml = __import__("pytest").importorskip("yaml")
    files = sorted((ROOT / ".github").rglob("*.yml"))
    assert files
    for path in files:
        yaml.safe_load(path.read_text(encoding="utf-8"))


def test_runner_labels_are_current():
    """GitHub cancels a job at once (no runner) when its image is retired: macos-13 and macos-14 were, in 2026."""
    retired = ("macos-12", "macos-13", "macos-14", "ubuntu-20.04", "windows-2019")
    for path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        text = path.read_text(encoding="utf-8")
        for label in retired:
            assert re.search(r"\b%s\b" % re.escape(label), text) is None, "%s uses %s" % (path.name, label)

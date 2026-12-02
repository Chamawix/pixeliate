"""The install report (W27): sanitising, the format round trip, the prefilled issue URL, the job, the aggregator.

GPU-free and network-free: the hardware probe and the capabilities are replaced, the aggregator reads a list
of issues from a fixture. The issue form is read from the repository, so the URL parameters cannot drift from it.
"""
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]          # pixeliate/
sys.path.insert(0, str(ROOT / "tools"))
import install_report  # noqa: E402  (conftest put src-tauri/jobs on sys.path)
import install_reports  # noqa: E402
import gen_jobs  # noqa: E402

FORM = ROOT / ".github" / "ISSUE_TEMPLATE" / "install_report.yml"
PREFIX = "https://github.com/Chamawix/pixeliate/issues/new?template=install_report.yml"
HW = {"gpu": {"name": "NVIDIA GeForce RTX 3060", "vram_gb": 12.0, "vendor": "nvidia"}, "ram_gb": 32,
      "cpu": {"name": "Example CPU 8-core", "cores": 8, "threads": 16}, "tier": "full", "reasons": []}
CAP = {"research": False, "comfy": {"root": "ComfyUI", "custom_nodes": "nowhere/custom_nodes"},
       "comfy_up": False, "gallery": 7}
HOME = os.path.expanduser("~")


class FakeJob:
    def __init__(self):
        self.out = None

    def result(self, **fields):
        self.out = fields

    def log(self, message, stream=None):
        pass

    def progress(self, message, stage=None, pct=None):
        pass


def _unquoted(url):
    return urllib.parse.unquote(url)


# ---------------------------------------------------------------- sanitize
def test_sanitize_removes_drive_paths():
    text = "failed at D:\\work\\proj\\run.py and E:/models/x.safetensors"
    out = install_report.sanitize(text)
    assert "D:" not in out and "E:" not in out
    assert "work" not in out and "safetensors" not in out
    assert out.count("<path>") == 2


def test_sanitize_removes_unix_home_paths():
    out = install_report.sanitize("see /home/exampleuser/proj/a.py and /Users/exampleuser/b and /root/c/d")
    assert "exampleuser" not in out and "/home/" not in out and "/Users/" not in out and "/root/" not in out
    assert out.count("<path>") == 3


def test_sanitize_keeps_urls_and_plain_words():
    out = install_report.sanitize("GET http://127.0.0.1:8188/api/prompt failed: and/or 1/2")
    assert "http://127.0.0.1:8188/api/prompt" in out
    assert "and/or" in out and "1/2" in out


def test_sanitize_removes_the_home_folder_and_the_user_name(monkeypatch):
    monkeypatch.setenv("USERNAME", "pixtester")
    monkeypatch.setenv("USER", "pixtester")
    text = "crash in %s\\AppData\\x.py, run by pixtester" % HOME
    out = install_report.sanitize(text)
    assert HOME not in out and "pixtester" not in out and "AppData" not in out
    assert "<user>" in out


def test_sanitize_keeps_generic_words_that_are_user_names_too(monkeypatch):
    monkeypatch.setenv("USERNAME", "user")
    assert "user" in install_report.sanitize("the user clicks")


# ---------------------------------------------------------------- build / parse
def test_build_then_parse_round_trip():
    report = install_report.build_report(HW, CAP, "0.1.0", ["first error", "second"], "It partly works",
                                         "it runs but slowly")
    assert report.startswith("```text\nreport: 1\n") and report.endswith("\n```")
    back = install_report.parse_report(report)
    assert back["report"] == 1
    assert back["pixeliate"] == "0.1.0"
    assert back["gpu"] == "NVIDIA GeForce RTX 3060" and back["gpu_vram_gb"] == "12.0"
    assert back["gpu_vendor"] == "nvidia" and back["tier"] == "full" and back["ram_gb"] == "32"
    assert back["cpu_cores"] == "8" and back["cpu_model"] == "Example CPU 8-core"
    assert back["comfyui"] == "found" and back["comfyui_running"] == "no"
    assert back["node_pack"] == "not linked" and back["gallery"] == "7"
    assert back["outcome"] == "It partly works" and back["note"] == "it runs but slowly"
    assert back["errors"] == ["first error", "second"] and back["error_count"] == 2
    assert back["python"] in ("embedded", "system", "dev")


def test_build_without_gpu_and_without_comfy():
    report = install_report.build_report({"gpu": None, "ram_gb": 8, "cpu": {}, "tier": "none"},
                                         {"comfy": None, "comfy_up": False, "gallery": 0}, "0.1.0", [], "", "")
    back = install_report.parse_report(report)
    assert back["gpu"] == "none" and back["gpu_vram_gb"] == "none" and back["gpu_vendor"] == "none"
    assert back["comfyui"] == "missing" and back["outcome"] == "" and back["note"] == ""
    assert back["errors"] == [] and back["error_count"] == 0


def test_parse_tolerates_text_around_the_block():
    report = install_report.build_report(HW, CAP, "0.1.0", ["boom"], "It works", "")
    text = "Some text from GitHub\n\n### Report\n\n" + report + "\n\n### Notes\n\nnote: not a key of the report\n"
    back = install_report.parse_report(text)
    assert back["outcome"] == "It works" and back["errors"] == ["boom"]
    assert back["note"] == ""                       # the line after the block is not read
    assert install_report.parse_report("no report in here at all") == {}


def test_build_keeps_one_line_per_key_and_no_fence_in_values():
    report = install_report.build_report(HW, CAP, "0.1.0", ["line one\nline two ``` nasty"], "It works",
                                         "a note\nover two lines")
    lines = report.split("\n")
    assert lines[0] == "```text" and lines[-1] == "```"
    assert "error_1: line one line two ''' nasty" in lines
    assert "note: a note over two lines" in lines
    assert report.count("```") == 2


def test_node_pack_linked_when_the_folder_is_there(tmp_path):
    (tmp_path / "custom_nodes" / install_report.PACK_NAME).mkdir(parents=True)
    cap = dict(CAP, comfy={"root": "x", "custom_nodes": str(tmp_path / "custom_nodes")})
    report = install_report.build_report(HW, cap, "0.1.0", [], "It works", "")
    assert install_report.parse_report(report)["node_pack"] == "linked"


def test_python_kind_values(monkeypatch):
    monkeypatch.setattr(install_report.sys, "executable", str(Path("C:/x/.pixial/build312/Scripts/python.exe")))
    assert install_report.python_kind() == "dev"
    monkeypatch.setattr(install_report.sys, "executable", str(Path("C:/x/app/runtime/python.exe")))
    assert install_report.python_kind() == "embedded"
    monkeypatch.setattr(install_report.sys, "executable", str(Path("C:/Python312/python.exe")))
    assert install_report.python_kind() == "system"


# ---------------------------------------------------------------- the URL
def _form_ids():
    text = FORM.read_text(encoding="utf-8")
    return set(re.findall(r"^\s+id:\s*(\w+)\s*$", text, re.M))


def test_the_form_has_the_fields_of_the_url():
    assert {"outcome", "report", "notes"} <= _form_ids()
    text = FORM.read_text(encoding="utf-8")
    assert re.search(r'^labels: \["install-report"\]$', text, re.M)
    assert "needs-triage" not in text
    assert "render: text" in text


def test_url_starts_with_the_repo_form_and_uses_the_field_ids():
    report, url = install_report._fit(HW, CAP, "0.1.0", ["boom"], "It works", "hi")
    assert url.startswith(PREFIX + "&")
    params = urllib.parse.parse_qs(urllib.parse.urlparse(url).query, keep_blank_values=True)
    assert set(params) <= {"template", "title", "outcome", "report"} | _form_ids()
    assert params["outcome"] == ["It works"]
    assert params["report"] == [report]
    assert params["template"] == ["install_report.yml"]


def test_url_stays_under_the_limit_with_very_long_texts():
    errors = ["E" * 5000 + " " + HOME + "\\x"] * 8
    note = "\u00e9" * 3000
    report, url = install_report._fit(HW, CAP, "0.1.0", errors, "It does not work", note)
    assert len(url) <= install_report.URL_LIMIT
    assert url.startswith(PREFIX)
    assert "(truncated)" in report
    assert HOME not in _unquoted(url)


def test_the_errors_are_cut_before_the_note():
    errors = ["x" * 3000] * 5
    report, url = install_report._fit(HW, CAP, "0.1.0", errors, "It works", "keep this note")
    assert "note: keep this note" in report
    assert "(truncated)" in report


def test_no_home_path_in_the_report_or_the_url():
    errors = ["could not read %s\\AppData\\cfg.json" % HOME]
    report, url = install_report._fit(HW, CAP, "0.1.0", errors, "It works", "in %s" % HOME)
    assert HOME not in report and HOME not in _unquoted(url)
    assert "<path>" in report


def test_outcome_must_be_one_of_the_three():
    with pytest.raises(ValueError):
        install_report.job_install_report(FakeJob(), {"outcome": "Maybe", "app_version": "0.1.0"})


# ---------------------------------------------------------------- the job
def test_job_returns_report_and_url(monkeypatch):
    monkeypatch.setattr(gen_jobs, "probe_hardware", lambda: HW)

    def fake_capabilities(job, params):
        job.result(research=False, research_dir=None, comfy=CAP["comfy"], comfy_up=False, gallery=7)
        return 0

    monkeypatch.setattr(gen_jobs, "job_capabilities", fake_capabilities)
    job = FakeJob()
    params = {"app_version": "0.1.0", "errors": ["boom at D:\\work\\a.py"], "outcome": "It partly works",
              "note": "slow"}
    assert gen_jobs.JOBS["install_report"](job, params) == 0
    assert set(job.out) == {"report", "url"}
    assert job.out["url"].startswith(PREFIX)
    back = install_report.parse_report(job.out["report"])
    assert back["outcome"] == "It partly works" and back["note"] == "slow"
    assert back["errors"] == ["boom at <path>"]


def test_job_without_outcome_leaves_it_empty(monkeypatch):
    monkeypatch.setattr(gen_jobs, "probe_hardware", lambda: HW)
    monkeypatch.setattr(gen_jobs, "job_capabilities", lambda job, params: job.result(comfy=None, gallery=0))
    job = FakeJob()
    install_report.job_install_report(job, {"app_version": "0.1.0"})
    assert "outcome=&" in job.out["url"]


# ---------------------------------------------------------------- the aggregator
def _body(report, outcome):
    return ("### How did it go?\n\n%s\n\n### Report\n\n%s\n\n### Notes (optional)\n\n_No response_\n"
            % (outcome, report))


def _issue(number, body, state="open", login="octocat"):
    return {"number": number, "state": state, "body": body, "user": {"login": login}, "labels": []}


def _as_os(report, os_name):
    """The same report as another machine would write it (the test runs on Windows and on the Linux CI)."""
    return re.sub(r"^os: .*$", "os: " + os_name, report, count=1, flags=re.M)


def _fixture_issues():
    win11 = _as_os(install_report.build_report(HW, CAP, "0.1.0", [], "It works", ""), "Windows 11")
    win10 = _as_os(install_report.build_report(HW, CAP, "0.1.0", ["err"], "It partly works", ""), "Windows 10")
    linux_hw = {"gpu": None, "ram_gb": 16, "cpu": {"name": "Linux CPU", "cores": 4}, "tier": "none"}
    linux = _as_os(install_report.build_report(linux_hw, CAP, "0.2.0", [], "It does not work", ""), "Linux")
    mac_hw = {"gpu": None, "ram_gb": 16, "cpu": {"name": "Mac CPU", "cores": 8}, "tier": "none"}
    mac = _as_os(install_report.build_report(mac_hw, CAP, "0.1.0", [], "It works", ""), "macOS")
    issues = [
        _issue(1, _body(win11, "It works")),
        _issue(2, _body(win10, "It partly works")),
        _issue(3, _body(linux, "It does not work")),
        _issue(4, _body(mac, "It works")),
        _issue(5, "just a bug report with no machine block"),
        {"number": 6, "state": "open", "body": _body(win11, "It works"), "user": {"login": "octocat"},
         "pull_request": {"url": "https://api.github.com/repos/x/y/pulls/6"}},
        _issue(7, _body(win11, "It works"), state="closed"),
    ]
    return issues


def test_aggregator_counts_and_groups(tmp_path):
    issues = _fixture_issues()
    result = install_reports.analyse(issues)
    assert result["stats"] == {"issues": 5, "reports": 4, "unparsable": 1, "pull_requests": 1, "closed": 1}
    by_os = {row["os"]: row for row in result["rows"]}
    assert set(by_os) == {"Windows", "Linux", "macOS"}
    assert by_os["Windows"]["total"] == 2
    assert by_os["Windows"]["outcomes"]["It works"] == 1 and by_os["Windows"]["outcomes"]["It partly works"] == 1
    assert by_os["Windows"]["latest"] == "0.1.0"
    assert by_os["Linux"]["latest"] == "0.2.0"
    assert result["rows"][0]["os"] == "Windows"                # sorted by number of reports

    out = tmp_path / "table.md"
    src = tmp_path / "issues.json"
    src.write_text(json.dumps(issues), encoding="utf-8")
    assert install_reports.main(["--from-json", str(src), "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "# Tested machines" in text
    assert "| Windows | NVIDIA GeForce RTX 3060 | 12.0 | 2 | 1 | 1 | 0 | 0 | 0.1.0 |" in text
    assert "| Linux | none | none | 1 |" in text
    assert "Reports: 4" in text and "Skipped: 1 without a readable report, 1 closed" in text


def test_aggregator_output_has_no_user_login(tmp_path):
    src = tmp_path / "issues.json"
    src.write_text(json.dumps(_fixture_issues()), encoding="utf-8")
    out = tmp_path / "table.md"
    install_reports.main(["--from-json", str(src), "--out", str(out)])
    assert "octocat" not in out.read_text(encoding="utf-8")


def test_aggregator_with_no_report_says_so(tmp_path):
    text = install_reports.render(install_reports.analyse([]))
    assert "No report yet." in text


def test_aggregator_table_is_well_formed():
    """Every line of the table has the same number of cells, and no empty cell (GitHub drops a malformed table)."""
    text = install_reports.render(install_reports.analyse(_fixture_issues()))
    rows = [line for line in text.splitlines() if line.startswith("|")]
    assert len(rows) >= 3
    widths = {line.count("|") for line in rows}
    assert len(widths) == 1, rows[:2]
    assert all("||" not in line for line in rows), rows[:2]

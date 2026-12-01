"""The "Tested machines" table: built from the public install reports (issues labelled install-report).

    python tools/install_reports.py --from-json issues.json        # a list of GitHub REST issue objects
    python tools/install_reports.py --repo Chamawix/pixeliate      # GITHUB_TOKEN in the environment is optional
    python tools/install_reports.py --repo Chamawix/pixeliate --out tested-machines.md

Each issue body is read with install_report.parse_report (the block the app built). An issue without a report is
counted and skipped; a pull request is ignored; a closed issue is left out (closing an issue withdraws the report,
docs/INSTALL_REPORTS.md). No user login ends up in the output. Stdlib only.

The workflow .github/workflows/install-reports.yml runs it and publishes the table.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src-tauri" / "jobs"))
import install_report  # noqa: E402

LABEL = "install-report"
API = "https://api.github.com"
PER_PAGE = 100
MAX_PAGES = 50
OUTCOMES = list(install_report.OUTCOMES)
NOT_GIVEN = "not given"
# The dropdown of the issue form is written under its heading, e.g. "### How did it go?" then the choice.
_FORM_OUTCOME = re.compile(r"^### How did it go\?[ \t]*\r?\n+(.+?)\s*$", re.M)


def fetch_issues(repo: str, token: str | None = None) -> list[dict]:
    """Every issue (open and closed, pull requests included: they are filtered later) with the label, all pages."""
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
               "User-Agent": "pixeliate-install-reports"}
    if token:
        headers["Authorization"] = "Bearer " + token
    issues: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        query = urllib.parse.urlencode({"labels": LABEL, "state": "all", "per_page": PER_PAGE, "page": page})
        req = urllib.request.Request("%s/repos/%s/issues?%s" % (API, repo, query), headers=headers)
        with urllib.request.urlopen(req, timeout=60) as resp:
            batch = json.loads(resp.read().decode("utf-8"))
        issues.extend(batch)
        if len(batch) < PER_PAGE:
            break
    return issues


def _form_outcome(body: str) -> str:
    """The choice made on the issue form (the user can change it there), or ''."""
    m = _FORM_OUTCOME.search(body)
    value = m.group(1).strip() if m else ""
    return value if value in OUTCOMES else ""


def _version_key(version: str) -> tuple:
    numbers = [int(n) for n in re.findall(r"\d+", version)]
    return tuple(numbers) or (0,)


def _cell(value: str) -> str:
    return " ".join(str(value).replace("|", "/").split()) or "-"


def analyse(issues: list[dict]) -> dict:
    """-> {"stats": {...}, "outcomes": Counter, "rows": [row, ...]} with one row per (OS family, GPU, VRAM)."""
    stats = {"issues": 0, "reports": 0, "unparsable": 0, "pull_requests": 0, "closed": 0}
    outcomes: Counter = Counter()
    groups: dict[tuple, dict] = {}
    for issue in issues:
        if "pull_request" in issue:
            stats["pull_requests"] += 1
            continue
        if issue.get("state") == "closed":
            stats["closed"] += 1
            continue
        stats["issues"] += 1
        body = issue.get("body") or ""
        report = install_report.parse_report(body)
        if "report" not in report:
            stats["unparsable"] += 1
            continue
        stats["reports"] += 1
        outcome = _form_outcome(body) or report.get("outcome") or NOT_GIVEN
        outcomes[outcome] += 1
        os_family = (report.get("os") or "unknown").split(" ")[0] or "unknown"
        gpu = report.get("gpu") or "none"
        vram = report.get("gpu_vram_gb") or "none"
        group = groups.setdefault((os_family, gpu, vram), {
            "os": os_family, "gpu": gpu, "vram": vram, "total": 0, "outcomes": Counter(), "latest": "",
        })
        group["total"] += 1
        group["outcomes"][outcome] += 1
        version = report.get("pixeliate") or ""
        if version and (not group["latest"] or _version_key(version) > _version_key(group["latest"])):
            group["latest"] = version
    rows = sorted(groups.values(), key=lambda g: (-g["total"], g["os"], g["gpu"], g["vram"]))
    return {"stats": stats, "outcomes": outcomes, "rows": rows}


def render(result: dict) -> str:
    stats, outcomes, rows = result["stats"], result["outcomes"], result["rows"]
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    head = ["| OS | Graphics card | VRAM (GB) | Reports | %s | Latest Pixeliate |"
            % " | ".join(OUTCOMES + [NOT_GIVEN]),
            "|---|---|---|---:|%s|---|" % ("---:|" * (len(OUTCOMES) + 1))]
    body = []
    for row in rows:
        counts = [str(row["outcomes"][o]) for o in OUTCOMES + [NOT_GIVEN]]
        body.append("| %s | %s | %s | %d | %s | %s |" % (
            _cell(row["os"]), _cell(row["gpu"]), _cell(row["vram"]), row["total"],
            " | ".join(counts), _cell(row["latest"])))
    lines = [
        "# Tested machines",
        "",
        "Updated %s from the public issues labelled `%s`." % (today, LABEL),
        "",
        "- Reports: %d (from %d open issues)" % (stats["reports"], stats["issues"]),
        "- Outcomes: " + ", ".join("%s %d" % (o, outcomes[o]) for o in OUTCOMES + [NOT_GIVEN]),
        "- Skipped: %d without a readable report, %d closed" % (stats["unparsable"], stats["closed"]),
        "",
    ]
    lines += head + body
    if not rows:
        lines += ["", "No report yet."]
    lines += [
        "",
        "These rows come from public issues: each one is a machine whose owner posted a report from the app "
        "(Preferences > My machine > Share an install report). Nothing is sent by the app itself. "
        "To add yours, see docs/INSTALL_REPORTS.md.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build the Tested machines table from the install-report issues.")
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--from-json", metavar="FILE", help="a JSON list of GitHub REST issue objects")
    source.add_argument("--repo", metavar="OWNER/NAME", help="read the issues from GitHub")
    ap.add_argument("--out", metavar="FILE", help="write the Markdown here (default: standard output)")
    args = ap.parse_args(argv)
    if args.from_json:
        issues = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
    else:
        issues = fetch_issues(args.repo, os.environ.get("GITHUB_TOKEN") or None)
    text = render(analyse(issues))
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

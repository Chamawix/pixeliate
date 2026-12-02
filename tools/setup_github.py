"""One-time setup of the GitHub repository: labels, milestones, merge rules, branch protection, security reporting.

The maintainer runs it once, after the first push (the branch `main` must exist for the protection).
It needs the GitHub CLI (`gh auth login` done). By default it only PRINTS the commands; `--apply` runs them.

    python tools/setup_github.py                 # dry run: shows what would be done
    python tools/setup_github.py --apply         # does it
    python tools/setup_github.py --apply --only labels milestones

Every step can be run again safely (labels are updated in place, existing milestones are skipped).
The rules are explained in docs/MAINTAINING.md.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys

REPO = "Chamawix/pixeliate"

DESCRIPTION = ("A pixel art editor that turns a sentence into a sprite, with the ComfyUI workflows you choose. "
               "Local first, runs on a 6 GB card.")
TOPICS = ["pixel-art", "pixel-art-editor", "sprite-editor", "gamedev", "comfyui", "tauri", "generative-art",
          "sprite-animation", "open-source"]

# GitHub already creates: bug, documentation, duplicate, enhancement, good first issue, help wanted, invalid,
# question, wontfix. These are added (or updated) on top. Colours are 6 hex digits, no '#'.
LABELS = [
    ("needs-triage", "fbca04", "Not looked at by a maintainer yet"),
    ("workflow", "1d76db", "A ComfyUI workflow does not import or run"),
    ("gallery", "0e8a16", "A community workflow entry (community-workflows/)"),
    ("standard", "5319e7", "The workflow standard, a public contract: discuss in an issue first"),
    ("editor", "bfd4f2", "Drawing tools, layers, frames, palettes, export"),
    ("create-tab", "c2e0c6", "Chat, plans, job queue, archetypes"),
    ("i18n", "c5def5", "Translations (en, fr, es, ...)"),
    ("installer", "e4e669", "Installer, first launch, embedded runtime"),
    ("breaking", "b60205", "Changes behaviour or a format people rely on: say it in CHANGELOG"),
    ("blocked", "000000", "Waiting on something outside this issue"),
    ("dependencies", "0366d6", "Dependency updates (Dependabot)"),
    ("install-report", "0075ca", "A machine report shared by a user (tools/install_reports.py)"),
]
GITHUB_DEFAULT_LABELS = {"bug", "documentation", "duplicate", "enhancement", "good first issue", "help wanted",
                         "invalid", "question", "wontfix"}

MILESTONES = [
    ("v0.1 public alpha", "Editor + Create tab; a sentence gives an animated monster on 6 GB; a video workflow; "
                          "everything is a replaceable ComfyUI workflow; installers for Windows (tested), Linux and macOS (experimental)."),
    ("v0.2 characters", "Characters in 8 directions with walk and idle, retouches propagated, measured quality."),
    ("v0.3 community", "Models installed per hardware tier, optional cloud workflows, a specialised model."),
]

# Checks that must pass before a pull request can merge. Only the fast, deterministic CI jobs at first:
# add "Build and run E2E tests on Windows" once it has been green on GitHub for a while (docs/MAINTAINING.md).
REQUIRED_CHECKS = [
    "Check the community workflow gallery",
    "Standalone clone check (no research tree, no ComfyUI)",
]

BRANCH_PROTECTION = {
    "required_status_checks": {"strict": True, "contexts": REQUIRED_CHECKS},
    "enforce_admins": False,  # a lone maintainer can still repair main in an emergency
    "required_pull_request_reviews": {"required_approving_review_count": 0, "dismiss_stale_reviews": True},
    "restrictions": None,
    "required_linear_history": True,
    "allow_force_pushes": False,
    "allow_deletions": False,
    "required_conversation_resolution": True,
}


def plan(repo: str = REPO) -> dict[str, list[dict]]:
    """Every command, grouped by step. A command is {"args": [...], "input": str | None, "ok_if": str | None}."""
    steps: dict[str, list[dict]] = {}
    steps["repo"] = [
        {"args": ["gh", "repo", "edit", repo, "--description", DESCRIPTION,
                  *sum((["--add-topic", t] for t in TOPICS), []),
                  "--enable-issues", "--enable-discussions", "--enable-wiki=false", "--enable-projects",
                  "--enable-squash-merge", "--enable-merge-commit=false", "--enable-rebase-merge=false",
                  "--delete-branch-on-merge", "--allow-update-branch"]},
    ]
    steps["security"] = [
        {"args": ["gh", "api", "-X", "PUT", "repos/%s/private-vulnerability-reporting" % repo]},
    ]
    steps["labels"] = [
        {"args": ["gh", "label", "create", name, "--repo", repo, "--color", colour, "--description", text, "--force"]}
        for name, colour, text in LABELS
    ]
    steps["milestones"] = [
        {"args": ["gh", "api", "-X", "POST", "repos/%s/milestones" % repo, "-f", "title=%s" % title,
                  "-f", "description=%s" % text, "-f", "state=open"],
         "ok_if": "already_exists"}
        for title, text in MILESTONES
    ]
    steps["protection"] = [
        {"args": ["gh", "api", "-X", "PUT", "repos/%s/branches/main/protection" % repo, "--input", "-"],
         "input": json.dumps(BRANCH_PROTECTION)},
    ]
    return steps


def run(steps: dict[str, list[dict]], apply: bool, only: list[str] | None = None) -> int:
    failures = 0
    for step, commands in steps.items():
        if only and step not in only:
            continue
        print("== %s" % step)
        for cmd in commands:
            shown = " ".join(_quote(a) for a in cmd["args"])
            if cmd.get("input"):
                shown += "   <<< " + cmd["input"]
            if not apply:
                print("   " + shown)
                continue
            proc = subprocess.run(cmd["args"], input=cmd.get("input"), capture_output=True, text=True)
            out = (proc.stdout + proc.stderr).strip()
            if proc.returncode == 0:
                print("   ok    " + shown[:110])
            elif cmd.get("ok_if") and cmd["ok_if"] in out:
                print("   skip  " + shown[:110] + "  (already there)")
            else:
                failures += 1
                print("   FAIL  " + shown[:110] + "\n         " + out[:400].replace("\n", "\n         "))
    if not apply:
        print("\nDry run: nothing was changed. Run again with --apply to do it.")
    return 1 if failures else 0


def _quote(arg: str) -> str:
    return '"%s"' % arg if (" " in arg or not arg) else arg


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="run the commands (default: only print them)")
    ap.add_argument("--repo", default=REPO, help="owner/name (default: %(default)s)")
    ap.add_argument("--only", nargs="+", choices=["repo", "security", "labels", "milestones", "protection"])
    args = ap.parse_args(argv)
    if args.apply and not shutil.which("gh"):
        print("The GitHub CLI (gh) is not installed: https://cli.github.com/", file=sys.stderr)
        return 2
    return run(plan(args.repo), args.apply, args.only)


if __name__ == "__main__":
    sys.exit(main())

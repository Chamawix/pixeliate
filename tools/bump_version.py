#!/usr/bin/env python3
"""Set the Pixeliate version in the three places that carry it, and open a section in CHANGELOG.md.

    python tools/bump_version.py 0.1.0          # set it
    python tools/bump_version.py --show         # print the three versions (and complain if they differ)

Semantic Versioning: MAJOR.MINOR.PATCH, optional pre-release such as 0.1.0-alpha.1.
Files: package.json, src-tauri/Cargo.toml (the [package] version), src-tauri/tauri.conf.json.
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?$")
PACKAGE = ROOT / "package.json"
CARGO = ROOT / "src-tauri" / "Cargo.toml"
TAURI = ROOT / "src-tauri" / "tauri.conf.json"
CHANGELOG = ROOT / "CHANGELOG.md"


def read_versions(root: Path = ROOT) -> dict[str, str]:
    pkg = json.loads((root / "package.json").read_text(encoding="utf-8"))["version"]
    tauri = json.loads((root / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))["version"]
    cargo_text = (root / "src-tauri" / "Cargo.toml").read_text(encoding="utf-8")
    cargo = re.search(r'^version\s*=\s*"([^"]+)"', cargo_text.split("[dependencies]")[0], re.M).group(1)
    return {"package.json": pkg, "Cargo.toml": cargo, "tauri.conf.json": tauri}


def set_version(version: str, root: Path = ROOT, today: str | None = None) -> None:
    if not SEMVER.match(version):
        raise ValueError("%r is not a Semantic Version (MAJOR.MINOR.PATCH[-pre-release])" % version)
    pkg_path, cargo_path, tauri_path = root / "package.json", root / "src-tauri" / "Cargo.toml", root / "src-tauri" / "tauri.conf.json"
    # plain text substitution: the files keep their formatting
    text = pkg_path.read_text(encoding="utf-8")
    pkg_path.write_text(re.sub(r'("version"\s*:\s*")[^"]+(")', r"\g<1>%s\g<2>" % version, text, count=1), encoding="utf-8")
    text = tauri_path.read_text(encoding="utf-8")
    tauri_path.write_text(re.sub(r'("version"\s*:\s*")[^"]+(")', r"\g<1>%s\g<2>" % version, text, count=1), encoding="utf-8")
    text = cargo_path.read_text(encoding="utf-8")
    head, sep, tail = text.partition("[dependencies]")
    head = re.sub(r'^(version\s*=\s*")[^"]+(")', r"\g<1>%s\g<2>" % version, head, count=1, flags=re.M)
    cargo_path.write_text(head + sep + tail, encoding="utf-8")
    changelog = root / "CHANGELOG.md"
    if changelog.is_file():
        log = changelog.read_text(encoding="utf-8")
        header = "## [%s] - %s" % (version, today or datetime.date.today().isoformat())
        if "## [%s]" % version not in log:
            log = log.replace("## [Unreleased]\n", "## [Unreleased]\n\n%s\n" % header, 1)
            changelog.write_text(log, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("version", nargs="?")
    ap.add_argument("--show", action="store_true")
    args = ap.parse_args()
    if args.show or not args.version:
        versions = read_versions()
        for name, value in versions.items():
            print("%-18s %s" % (name, value))
        if len(set(versions.values())) > 1:
            print("the three versions differ", file=sys.stderr)
            return 1
        return 0
    try:
        set_version(args.version)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    print("version %s set in package.json, Cargo.toml, tauri.conf.json" % args.version)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""bump_version sets one version in the three files, refuses a bad one, and the three agree in the repo."""
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import bump_version as bv  # noqa: E402


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "src-tauri").mkdir()
    for rel in ("package.json", "src-tauri/Cargo.toml", "src-tauri/tauri.conf.json", "CHANGELOG.md"):
        shutil.copy2(ROOT / rel, tmp_path / rel)
    return tmp_path


def test_the_three_versions_agree_in_the_repo():
    versions = bv.read_versions()
    assert len(set(versions.values())) == 1, versions


def test_set_version_changes_the_three_files_and_the_changelog(tree):
    bv.set_version("0.2.0-alpha.1", tree, today="2026-12-01")
    versions = bv.read_versions(tree)
    assert set(versions.values()) == {"0.2.0-alpha.1"}, versions
    log = (tree / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## [0.2.0-alpha.1] - 2026-12-01" in log
    assert log.index("## [Unreleased]") < log.index("## [0.2.0-alpha.1]")


def test_a_dependency_version_is_not_touched(tree):
    before = (tree / "src-tauri" / "Cargo.toml").read_text(encoding="utf-8").split("[dependencies]")[1]
    bv.set_version("1.2.3", tree)
    after = (tree / "src-tauri" / "Cargo.toml").read_text(encoding="utf-8").split("[dependencies]")[1]
    assert before == after


def test_setting_twice_does_not_duplicate_the_changelog_section(tree):
    bv.set_version("0.3.0", tree, today="2026-12-02")
    bv.set_version("0.3.0", tree, today="2026-12-02")
    assert (tree / "CHANGELOG.md").read_text(encoding="utf-8").count("## [0.3.0]") == 1


@pytest.mark.parametrize("bad", ["1", "1.2", "v1.2.3", "1.2.3.4", "01.2.3", "latest", ""])
def test_a_bad_version_is_refused(tree, bad):
    with pytest.raises(ValueError):
        bv.set_version(bad, tree)
    assert len(set(bv.read_versions(tree).values())) == 1

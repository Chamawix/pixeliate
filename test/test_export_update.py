"""tools/export_public.py --update: brings a clone of the public repository in line, and keeps its .git."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import export_public  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


@pytest.fixture
def clone(tmp_path):
    """A clone whose files are the selection of two real files plus one file the selection no longer has."""
    repo = tmp_path / "public"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "README.md").write_bytes((ROOT / "README.md").read_bytes())
    (repo / "LICENSE").write_text("an old licence text", encoding="utf-8")
    (repo / "gone.txt").write_text("a file that left the project", encoding="utf-8")
    (repo / "local-note.txt").write_text("untracked, not ours", encoding="utf-8")
    _git(repo, "add", "README.md", "LICENSE", "gone.txt")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "init")
    return repo


def test_update_copies_changes_deletes_what_left_and_keeps_git(clone):
    selected = [ROOT / "README.md", ROOT / "LICENSE", ROOT / "NOTICE"]
    report = export_public.update(selected, clone)
    assert report == {"added": ["NOTICE"], "changed": ["LICENSE"], "deleted": ["gone.txt"]}
    assert (clone / "LICENSE").read_bytes() == (ROOT / "LICENSE").read_bytes()
    assert not (clone / "gone.txt").exists()
    assert (clone / ".git").is_dir()
    assert (clone / "local-note.txt").exists()          # untracked files are never touched
    assert export_public.update(selected, clone) == {"added": [], "changed": [], "deleted": []}


def test_update_refuses_a_folder_without_git(tmp_path):
    with pytest.raises(SystemExit) as exc:
        export_public.main(["--update", str(tmp_path)])
    assert "not a git clone" in str(exc.value)

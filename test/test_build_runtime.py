"""tools/build_runtime.py : la table des runtimes (Windows, Linux, macOS), sans rien telecharger.

Aucun reseau : urlopen est remplace par une fonction qui echoue. Les OS sont simules par des parametres."""
import json
import re
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_runtime  # noqa: E402


def no_network(*args, **kwargs):
    raise AssertionError("the network must not be used here")


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.setattr(build_runtime.urllib.request, "urlopen", no_network)
    return monkeypatch


def test_la_table_couvre_les_quatre_plateformes():
    assert set(build_runtime.RUNTIMES) == {"windows-x86_64", "linux-x86_64", "macos-arm64", "macos-x86_64"}


def test_chaque_url_est_https_et_de_source_connue():
    for key, rt in build_runtime.RUNTIMES.items():
        assert rt.url.startswith("https://"), key
        assert rt.url.startswith(("https://www.python.org/", "https://github.com/astral-sh/")), key


def test_chaque_hash_epingle_fait_64_caracteres_hexa():
    for key, rt in build_runtime.RUNTIMES.items():
        assert rt.sha256 is not None and re.fullmatch(r"[0-9a-f]{64}", rt.sha256), key


def test_windows_garde_son_python_org_et_son_hash():
    rt = build_runtime.RUNTIMES["windows-x86_64"]
    assert rt.url == "https://www.python.org/ftp/python/3.12.8/python-3.12.8-embed-amd64.zip"
    assert rt.sha256 == "8d3f33be9eb810f23c102f08475af2854e50484b8e4e06275e937be61ce3d2fb"
    assert rt.archive == "zip"


def test_print_url_ne_telecharge_rien(offline, capsys):
    for key in build_runtime.RUNTIMES:
        build_runtime.main(["--platform", key, "--print-url"])
        info = json.loads(capsys.readouterr().out)
        assert info["platform"] == key
        assert info["url"] == build_runtime.RUNTIMES[key].url
        assert info["sha256"] == build_runtime.RUNTIMES[key].sha256


def test_linux_et_macos_prennent_les_archives_python_build_standalone():
    for key in ("linux-x86_64", "macos-arm64", "macos-x86_64"):
        rt = build_runtime.RUNTIMES[key]
        assert rt.archive == "tar"
        assert rt.url.startswith("https://github.com/astral-sh/python-build-standalone/releases/download/")
        assert "install_only.tar.gz" in rt.url and "3.12.16" in rt.url


def test_le_python_par_systeme(tmp_path):
    assert build_runtime.interpreter_of(tmp_path, "windows-x86_64") == tmp_path / "python.exe"
    assert build_runtime.interpreter_of(tmp_path, "linux-x86_64") == tmp_path / "bin" / "python3"
    assert build_runtime.interpreter_of(tmp_path, "macos-arm64") == tmp_path / "bin" / "python3"
    assert build_runtime.interpreter_of(tmp_path, "macos-x86_64") == tmp_path / "bin" / "python3"


def test_les_paquets_par_systeme(tmp_path):
    assert build_runtime.site_of(tmp_path, "windows-x86_64") == tmp_path / "Lib" / "site-packages"
    assert build_runtime.site_of(tmp_path, "linux-x86_64") == tmp_path / "lib" / "python3.12" / "site-packages"


def test_le_systeme_de_la_machine():
    assert build_runtime.host_platform("nt", "win32", "AMD64") == "windows-x86_64"
    assert build_runtime.host_platform("nt", "win32", "ARM64") is None
    assert build_runtime.host_platform("posix", "linux", "x86_64") == "linux-x86_64"
    assert build_runtime.host_platform("posix", "darwin", "arm64") == "macos-arm64"
    assert build_runtime.host_platform("posix", "darwin", "x86_64") == "macos-x86_64"
    assert build_runtime.host_platform("posix", "linux", "aarch64") is None


def test_pip_vise_les_tags_de_chaque_systeme(tmp_path):
    win = build_runtime.pip_command("py", build_runtime.RUNTIMES["windows-x86_64"], tmp_path)
    assert win[win.index("--platform") + 1] == "win_amd64"
    assert "--only-binary=:all:" in win and win[win.index("--python-version") + 1] == "3.12"
    lin = build_runtime.pip_command("py", build_runtime.RUNTIMES["linux-x86_64"], tmp_path)
    assert "manylinux_2_28_x86_64" in lin
    mac = build_runtime.pip_command("py", build_runtime.RUNTIMES["macos-arm64"], tmp_path)
    assert "macosx_12_0_arm64" in mac      # scipy arm64 wheels start at macOS 12
    assert mac[-len(build_runtime.PACKAGES):] == build_runtime.PACKAGES
    assert "scipy" in build_runtime.PACKAGES, "la chaine 3D (py3d) a besoin de scipy dans le runtime"


def test_build_refuse_sans_hash_epingle(offline):
    rt = build_runtime.RUNTIMES["linux-x86_64"]._replace(sha256=None)
    offline.setitem(build_runtime.RUNTIMES, "linux-x86_64", rt)
    offline.setattr(build_runtime, "host_platform", lambda *a, **k: "linux-x86_64")
    with pytest.raises(SystemExit, match="no pinned sha256"):
        build_runtime.build("linux-x86_64", None)


def test_build_refuse_un_hash_different_de_l_epingle(offline):
    offline.setattr(build_runtime, "host_platform", lambda *a, **k: "linux-x86_64")
    with pytest.raises(SystemExit, match="differs"):
        build_runtime.build("linux-x86_64", "0" * 64)


def test_build_refuse_une_autre_machine(offline):
    offline.setattr(build_runtime, "host_platform", lambda *a, **k: "windows-x86_64")
    with pytest.raises(SystemExit, match="own system"):
        build_runtime.build("linux-x86_64", None)
    with pytest.raises(SystemExit, match="runtime is for"):
        build_runtime.check("linux-x86_64")


def test_plateforme_inconnue_est_refusee(capsys):
    with pytest.raises(SystemExit, match="no runtime"):
        build_runtime.main(["--platform", "solaris-sparc", "--print-url"])


def test_l_archive_perd_son_dossier_du_haut(tmp_path):
    src = tmp_path / "src"
    (src / "python" / "bin").mkdir(parents=True)
    (src / "python" / "bin" / "python3").write_bytes(b"#!fake")
    (src / "python" / "lib" / "python3.12").mkdir(parents=True)
    (src / "python" / "lib" / "python3.12" / "os.py").write_text("# fake\n", encoding="utf-8")
    archive = tmp_path / "python.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(src / "python", arcname="python")
    dest = tmp_path / "runtime"
    dest.mkdir()
    build_runtime.extract_tar(archive, dest)
    assert (dest / "bin" / "python3").is_file()
    assert (dest / "lib" / "python3.12" / "os.py").is_file()
    assert not (dest / "python").exists()


def test_le_workflow_de_release_epingle_les_memes_hashes():
    text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    for key, rt in build_runtime.RUNTIMES.items():
        assert rt.sha256 in text, "release.yml must pin the hash of %s" % key

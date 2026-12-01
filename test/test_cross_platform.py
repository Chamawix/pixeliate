"""Pixeliate hors Windows, teste sur Windows avec des sorties et des systemes simules.

Rien n'est lance pour de vrai : pas de nvidia-smi, pas de sysctl, pas de kill, pas de ComfyUI.
  - probe_hardware : les sorties de /proc/cpuinfo, sysctl (macOS), nvidia-smi, et la sortie Windows inchangee
  - _kill_unix / _kill_tree : un faux processus, os.killpg et taskkill remplaces
  - make_junction / ensure_node_pack : lien, copie, et rien de supprime
"""
import os
import signal
import subprocess
from pathlib import Path

import pytest

import comfy_live
import gen_jobs


class FakeProc:
    def __init__(self, pid):
        self.pid = pid
        self.terminated = False

    def terminate(self):
        self.terminated = True


def fake_run(outputs):
    """Un faux _run : la sortie de la premiere commande dont le debut correspond, sinon ''."""
    def run(cmd):
        for prefix, text in outputs:
            if cmd[:len(prefix)] == prefix:
                return text.strip()          # comme le vrai _run
        return ""
    return run


# ---------------------------------------------------------------- sorties de commandes
def test_nom_du_processeur_dans_proc_cpuinfo():
    text = "processor\t: 0\nvendor_id\t: AuthenticAMD\nmodel name\t: AMD Ryzen 7 5800X 8-Core Processor\n"
    assert gen_jobs.cpu_name_from_cpuinfo(text) == "AMD Ryzen 7 5800X 8-Core Processor"
    assert gen_jobs.cpu_name_from_cpuinfo("processor : 0\nHardware : BCM2835\n") == ""     # ARM sans « model name »
    assert gen_jobs.cpu_name_from_cpuinfo("") == ""


def test_octets_de_sysctl():
    assert gen_jobs.parse_int("17179869184\n") == 17179869184
    assert gen_jobs.parse_int("") == 0
    assert gen_jobs.parse_int("sysctl: unknown oid") == 0


def test_nvidia_smi_csv():
    assert gen_jobs.gpu_from_nvidia_smi("NVIDIA GeForce RTX 3060, 12288\n") == {
        "name": "NVIDIA GeForce RTX 3060", "vram_gb": 12.0, "vendor": "nvidia"}
    assert gen_jobs.gpu_from_nvidia_smi("") is None
    assert gen_jobs.gpu_from_nvidia_smi("pas une carte") is None


# ---------------------------------------------------------------- probe_hardware
@pytest.fixture
def machine(monkeypatch, tmp_path):
    """Un disque simule (la racine = le dossier de test, pas de lecteur Windows)."""
    monkeypatch.setattr(gen_jobs, "_disk_root", lambda: str(tmp_path))
    monkeypatch.setattr(gen_jobs, "_ram_bytes", lambda: (16 * 1024 ** 3, None, 8))
    return monkeypatch


def test_linux_sans_nvidia_donne_le_processeur_de_cpuinfo(machine):
    machine.setattr(gen_jobs, "_os_kind", lambda: "linux")
    machine.setattr(gen_jobs, "_run", fake_run([]))
    machine.setattr(gen_jobs, "_read_text", lambda path: "model name : Intel(R) Xeon(R) CPU\n" if str(path) == "/proc/cpuinfo" else "")
    out = gen_jobs.probe_hardware()
    assert out["gpu"] is None and out["tier"] == "none"
    assert out["cpu"]["name"] == "Intel(R) Xeon(R) CPU"
    assert out["cpu"]["threads"] == 8 and out["ram_gb"] == 16
    assert out["disk"] == str(Path(gen_jobs._disk_root()))


def test_linux_avec_nvidia_smi(machine):
    machine.setattr(gen_jobs, "_os_kind", lambda: "linux")
    machine.setattr(gen_jobs, "_run", fake_run([(["nvidia-smi"], "NVIDIA GeForce RTX 3060, 12288\n")]))
    machine.setattr(gen_jobs, "_read_text", lambda path: "model name : AMD Ryzen\n")
    out = gen_jobs.probe_hardware()
    assert out["gpu"]["vendor"] == "nvidia" and out["gpu"]["vram_gb"] == 12.0
    assert out["tier"] == "full"                     # 12 Go de carte, 16 Go de RAM


def test_macos_apple_silicon_donne_la_ram_unifiee_et_le_motif_honnete(machine):
    machine.setattr(gen_jobs, "_os_kind", lambda: "macos")
    machine.setattr(gen_jobs.platform, "machine", lambda: "arm64")
    machine.setattr(gen_jobs, "_run", fake_run([(["sysctl", "-n", "machdep.cpu.brand_string"], "Apple M2 Pro\n")]))
    out = gen_jobs.probe_hardware()
    assert out["gpu"] == {"name": "Apple M2 Pro", "vram_gb": 16, "vendor": "apple"}
    assert out["tier"] == "none"
    assert out["reasons"][0] == "Apple GPU: ComfyUI runs on MPS, untested with Pixeliate"
    assert out["cpu"]["name"] == "Apple M2 Pro"


def test_macos_intel_sans_gpu_apple(machine):
    machine.setattr(gen_jobs, "_os_kind", lambda: "macos")
    machine.setattr(gen_jobs.platform, "machine", lambda: "x86_64")
    machine.setattr(gen_jobs, "_run", fake_run([(["sysctl"], "Intel(R) Core(TM) i5\n")]))
    out = gen_jobs.probe_hardware()
    assert out["gpu"] is None and out["tier"] == "none"
    assert "Apple GPU" not in " ".join(out["reasons"])


def test_ram_macos_par_sysctl_hw_memsize(monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "psutil", None)      # psutil absent : repli sysctl
    monkeypatch.setattr(gen_jobs, "_os_kind", lambda: "macos")
    monkeypatch.setattr(gen_jobs, "_run", fake_run([(["sysctl", "-n", "hw.memsize"], "34359738368\n")]))
    total, cores, threads = gen_jobs._ram_bytes()
    assert total == 34359738368 and cores is None and threads >= 1


def test_disque_sans_racine_donne_le_dossier_personnel(monkeypatch):
    monkeypatch.setattr(gen_jobs.px_paths, "jobs_out_dir", lambda: Path("sortie_relative"))
    assert gen_jobs._disk_root() == str(Path.home())


def test_windows_sortie_inchangee(machine):
    machine.setattr(gen_jobs, "_os_kind", lambda: "windows")
    machine.setattr(gen_jobs, "_run", fake_run([
        (["nvidia-smi"], "NVIDIA GeForce RTX 3060, 12288\n"),
        (["powershell"], "Intel(R) Core(TM) i7-9700\n"),
    ]))
    out = gen_jobs.probe_hardware()
    assert out["gpu"] == {"name": "NVIDIA GeForce RTX 3060", "vram_gb": 12.0, "vendor": "nvidia"}
    assert out["cpu"]["name"] == "Intel(R) Core(TM) i7-9700"
    assert out["tier"] == "full"
    assert set(out) == {"gpu", "ram_gb", "cpu", "disk_free_gb", "disk", "tier", "reasons", "measured"}


def test_windows_sans_nom_de_processeur_retombe_sur_platform(machine, monkeypatch):
    machine.setattr(gen_jobs, "_os_kind", lambda: "windows")
    machine.setattr(gen_jobs, "_run", fake_run([]))
    monkeypatch.setattr(gen_jobs.platform, "processor", lambda: "repli")
    assert gen_jobs.probe_hardware()["cpu"]["name"] == "repli"


# ---------------------------------------------------------------- arreter ComfyUI (Unix)
def test_kill_unix_tue_le_groupe_quand_le_processus_en_est_le_chef(monkeypatch):
    calls = []
    monkeypatch.setattr(gen_jobs.os, "getpgid", lambda pid: pid, raising=False)
    monkeypatch.setattr(gen_jobs.os, "killpg", lambda pgid, sig: calls.append((pgid, sig)), raising=False)
    proc = FakeProc(4242)
    gen_jobs._kill_unix(proc)
    assert calls == [(4242, signal.SIGTERM)]
    assert proc.terminated is False


def test_kill_unix_ne_touche_jamais_le_groupe_de_pixeliate(monkeypatch):
    calls = []
    monkeypatch.setattr(gen_jobs.os, "getpgid", lambda pid: 100, raising=False)   # le groupe du parent : interdit
    monkeypatch.setattr(gen_jobs.os, "killpg", lambda pgid, sig: calls.append((pgid, sig)), raising=False)
    proc = FakeProc(4242)
    gen_jobs._kill_unix(proc)
    assert calls == []
    assert proc.terminated is True


def test_kill_unix_processus_deja_parti(monkeypatch):
    def gone(pid):
        raise ProcessLookupError(pid)
    monkeypatch.setattr(gen_jobs.os, "getpgid", gone, raising=False)
    monkeypatch.setattr(gen_jobs.os, "killpg", lambda *a: pytest.fail("killpg must not run"), raising=False)
    proc = FakeProc(4242)
    gen_jobs._kill_unix(proc)
    assert proc.terminated is True


def test_kill_tree_sous_windows_appelle_taskkill_sans_rien_tuer(monkeypatch):
    seen = []
    monkeypatch.setattr(gen_jobs.subprocess, "run", lambda cmd, **kw: seen.append(cmd))
    gen_jobs._kill_tree(FakeProc(4242))
    if os.name == "nt":
        assert seen == [["taskkill", "/PID", "4242", "/T", "/F"]]
    else:
        assert seen == []


# ---------------------------------------------------------------- lier le pack dans custom_nodes
@pytest.fixture
def pack(tmp_path, monkeypatch):
    source = tmp_path / "pack"
    (source / "nodes").mkdir(parents=True)
    (source / "nodes" / "px.py").write_text("# node\n", encoding="utf-8")
    custom = tmp_path / "ComfyUI" / "custom_nodes"
    custom.mkdir(parents=True)
    monkeypatch.setattr(comfy_live, "_is_windows", lambda: False)
    monkeypatch.setattr(comfy_live, "PACK_SOURCE", source)
    monkeypatch.setattr(comfy_live, "nodes_dir", lambda: custom)
    return source, custom


def fake_symlink(calls):
    def symlink(src, dst, target_is_directory=False):
        calls.append((str(src), str(dst), target_is_directory))
    return symlink


def test_unix_lien_symbolique_avec_target_is_directory(pack, monkeypatch):
    source, custom = pack
    calls = []
    monkeypatch.setattr(comfy_live.os, "symlink", fake_symlink(calls))
    info = comfy_live.ensure_node_pack()
    assert info["ok"] and info["created"] and info["method"] == "lien"
    assert calls == [(str(source.resolve()), str(custom / "comfyui-pixeliate"), True)]


def test_unix_copie_si_le_lien_echoue(pack, monkeypatch):
    source, custom = pack

    def refuse(*a, **k):
        raise OSError("symlinks not allowed")
    monkeypatch.setattr(comfy_live.os, "symlink", refuse)
    info = comfy_live.ensure_node_pack()
    target = custom / "comfyui-pixeliate"
    assert info["ok"] and info["method"] == "copie"
    assert (target / "nodes" / "px.py").is_file()


def test_copie_echouee_ne_laisse_rien(pack, monkeypatch):
    source, custom = pack

    def refuse(*a, **k):
        raise OSError("symlinks not allowed")

    def broken_copy(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(comfy_live.os, "symlink", refuse)
    monkeypatch.setattr(comfy_live.shutil, "copytree", broken_copy)
    info = comfy_live.ensure_node_pack()
    assert info["ok"] is False and "copie impossible" in info["reason"]
    assert not (custom / "comfyui-pixeliate").exists()


def test_un_dossier_qui_n_est_pas_notre_lien_n_est_jamais_supprime(pack):
    source, custom = pack
    mine = custom / "comfyui-pixeliate"
    mine.mkdir()
    (mine / "keep.txt").write_text("a user's own pack\n", encoding="utf-8")
    info = comfy_live.ensure_node_pack()
    assert info["ok"] is True and info["reason"] == "deja installe"
    assert (mine / "keep.txt").is_file()
    with pytest.raises(FileExistsError):
        comfy_live.make_junction(source, mine)
    assert (mine / "keep.txt").is_file()


# ---------------------------------------------------------------- user folder and ComfyUI process group
import px_paths  # noqa: E402


@pytest.mark.parametrize("platform_name, xdg, expected", [
    ("darwin", "", ("Library", "Application Support", "Pixeliate")),
    ("linux", "", (".local", "share", "Pixeliate")),
    ("linux", "XDG", ("XDG", "Pixeliate")),
])
def test_user_folder_outside_the_install_on_unix(monkeypatch, tmp_path, platform_name, xdg, expected):
    monkeypatch.delenv("PIXELIATE_USER_DIR", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.setattr(px_paths.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr("sys.platform", platform_name)
    if xdg:
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "XDG"))
    else:
        monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    got = px_paths.user_dir()
    assert got == tmp_path.joinpath(*expected)


def test_user_folder_on_windows_is_unchanged(monkeypatch, tmp_path):
    monkeypatch.delenv("PIXELIATE_USER_DIR", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert px_paths.user_dir() == tmp_path / "Pixeliate"


def test_comfyui_starts_in_its_own_group_on_unix():
    """_kill_tree kills the group only when ComfyUI leads it: the start must ask for a new session."""
    source = Path(gen_jobs.__file__).read_text(encoding="utf-8")
    start = source.index("started = subprocess.Popen(_comfy_start_cmd(found)")
    assert 'start_new_session=(os.name != "nt")' in source[start:start + 700]

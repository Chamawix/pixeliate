"""Runner des jobs Pixeliate (spec d'integration v1, 2026-11-25).

Usage :  python run_job.py <job> <params.json> [--job-id ID]

Chaque ligne de sortie est un objet JSON (ensure_ascii=True, flush : lignes 100 % ASCII) :
    {"type":"progress","job_id":ID,"stage":...,"pct":...,"message":...}
    {"type":"log","job_id":ID,"message":...}
    {"type":"partial","job_id":ID,"index":...,"total":...,"label":...,"png_b64":...}
    {"type":"ask","job_id":ID,"ask_id":...,"mode":...,"question":...,"options":[...],"default":...,"timeout_s":...,"images_b64":[...]}
    {"type":"ask_timeout","job_id":ID,"ask_id":...,"answer":...}
    {"type":"result","job_id":ID,"status":"ok", ...champs du job...}
    {"type":"result","job_id":ID,"status":"error","message":...,"traceback":...}
Code de sortie : 0 si le job a reussi, 1 sinon.

Le « partial » part des que l'image existe (un sprite RGBA en base64) : le front
montre les vignettes au fur et a mesure, sans attendre la fin du job.

Jobs : interpret, interp_stop, guide, list_outputs, load_sprites, blob_monster,
hardware_probe, image_from_text, character_views, animate_layer, propagate_master,
engines_list, engine_import_workflow, engine_remove, flows_get, flows_save (gen_jobs.py).
run_archetype (gen_jobs.py, standard v2, 2026-11-27) : un moteur quel que soit son archetype,
sorties par clip et direction, paramètres du paquet (params).
Le job comfy_answer (gen_jobs.py) repond a une question posee par le noeud PxAsk.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import creature_assets  # noqa: E402
import gen_jobs  # noqa: E402
import interp_rules  # noqa: E402
import interp_server  # noqa: E402
import px_paths  # noqa: E402

# La chaine blob (relais vers experiments/idol_probe/tripo/blob_pipeline.py) : arbre de recherche seulement.
# PIXELIATE_BLOB_PIPELINE : permet de tester le relais avec un script factice (jamais la chaine GPU).
# PIXELIATE_BLOB_PYTHON : l'interpreteur du relais ; sinon celui de l'arbre (.pixial) ; sinon celui qui lance ce job.


def _blob_pipeline():
    env = (os.environ.get("PIXELIATE_BLOB_PIPELINE") or "").strip()
    if env:
        return Path(env)
    base = px_paths.research_dir()
    return (base / "experiments" / "idol_probe" / "tripo" / "blob_pipeline.py") if base is not None else None


def _blob_python():
    env = (os.environ.get("PIXELIATE_BLOB_PYTHON") or "").strip()
    if env:
        return Path(env)
    base = px_paths.research_dir()
    venv = gen_jobs.venv_python(base / ".pixial" / "build312") if base is not None else None
    return venv if (venv is not None and venv.is_file()) else Path(sys.executable)


class JobError(Exception):
    """Erreur metier : le message va dans le resultat JSON, la traceback aussi."""


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=True) + "\n")
    sys.stdout.flush()


class Job:
    def __init__(self, job_id):
        self.job_id = job_id

    def progress(self, message, stage=None, pct=None):
        obj = {"type": "progress", "job_id": self.job_id, "message": message}
        if stage is not None:
            obj["stage"] = stage
        if pct is not None:
            obj["pct"] = pct
        emit(obj)

    def log(self, message, stream=None):
        obj = {"type": "log", "job_id": self.job_id, "message": message}
        if stream is not None:
            obj["stream"] = stream
        emit(obj)

    def partial(self, index, total, label, png_b64):
        """Une image est prete : elle part maintenant (sprite RGBA en base64)."""
        emit({"type": "partial", "job_id": self.job_id, "index": int(index),
              "total": (None if total is None else int(total)),
              "label": str(label), "png_b64": png_b64})

    def ask(self, ask_id, mode, question, options, default, timeout_s, images_b64):
        """Le graph pose une question : le chat doit repondre (job comfy_answer)."""
        emit({"type": "ask", "job_id": self.job_id, "ask_id": ask_id, "mode": mode,
              "question": question, "options": list(options or []), "default": default,
              "timeout_s": int(timeout_s or 0), "images_b64": list(images_b64 or [])})

    def ask_timeout(self, ask_id, answer):
        """Personne n'a repondu : le graph continue avec la reponse par defaut."""
        emit({"type": "ask_timeout", "job_id": self.job_id, "ask_id": ask_id, "answer": answer})

    def result(self, **fields):
        obj = {"type": "result", "job_id": self.job_id, "status": "ok"}
        obj.update(fields)
        emit(obj)

    def error(self, message, tb=None):
        obj = {"type": "result", "job_id": self.job_id, "status": "error", "message": message}
        if tb:
            obj["traceback"] = tb
        emit(obj)


# ---------------------------------------------------------------- interpret
def _interpret_rules(text):
    fn, source = interp_rules.rules_engine()
    out = fn(text)
    return {"kind": out.get("kind", "monstre"),
            "species": out.get("species", "absent"),
            "element": out.get("element", "none")}, "rules", source


def _interpret_ft(text, job):
    missing = interp_server.missing_models()
    if missing:
        raise RuntimeError("fichiers de modele absents : %s" % ", ".join(missing))
    ok, message = interp_server.ensure_server(log=job.log)
    if not ok:
        raise RuntimeError(message)
    grammar = interp_server.build_grammar(interp_rules.catalogue())
    raw = interp_server.completion(interp_server.PROMPT % text, grammar)
    parts = (raw or "").split("|")
    kind = parts[0].strip().lower() if parts else ""
    species = parts[1].strip() if len(parts) > 1 else ""
    element = parts[2].strip() if len(parts) > 2 else ""
    if kind not in ("monstre", "personnage", "objet"):
        raise RuntimeError("reponse invalide du modele : %r" % raw)
    if kind != "monstre":
        species = "none"
    elif species not in interp_rules.species_ids():
        species = "absent"
    if element not in interp_rules.element_ids() + ["none"]:
        element = "none"
    return {"kind": kind, "species": species, "element": element, "raw": raw}, "gemma-ft", "llama-server"


def job_interpret(job, params):
    text = (params.get("text") or "").strip()
    if not text:
        raise JobError("parametre 'text' manquant")
    wanted = (params.get("engine") or "auto").strip().lower()
    if wanted not in ("auto", "gemma-ft", "rules"):
        raise JobError("moteur inconnu : %s" % wanted)
    job.progress("interpretation de %r" % text, stage="interpret")
    t0 = time.time()
    if wanted == "rules":
        parsed, engine, source = _interpret_rules(text)
    else:
        try:
            parsed, engine, source = _interpret_ft(text, job)
        except Exception as exc:
            if wanted == "gemma-ft":
                raise
            job.log("moteur gemma-ft indisponible (%s) : repli sur les regles" % exc)
            parsed, engine, source = _interpret_rules(text)
    ms = (time.time() - t0) * 1000.0
    parsed.setdefault("raw", "%s|%s|%s" % (parsed["kind"], parsed["species"], parsed["element"]))
    stopped = None
    if params.get("stop_after") and engine == "gemma-ft":
        # the Créer tab asks for this: no llama-server left running in the background after the answer
        try:
            stopped = bool(interp_server.stop_server()[0])
        except Exception:  # noqa: BLE001
            stopped = False
    job.result(kind=parsed["kind"], species=parsed["species"], element=parsed["element"],
               raw=parsed["raw"], engine=engine, ms=round(ms, 1),
               species_info=interp_rules.species_info(parsed["species"]),
               source=source, text=text, server_stopped=stopped)
    return 0


def job_interp_stop(job, params):
    stopped, message, pid = interp_server.stop_server()
    job.log(message)
    job.result(stopped=stopped, message=message, pid=pid)
    return 0


# ---------------------------------------------------------------- guide
def job_guide(job, params):
    species = (params.get("species") or "").strip()
    if not species:
        raise JobError("parametre 'species' manquant")
    info = interp_rules.species_info(species)
    guide = creature_assets.guide_for(species, info)
    job.log(guide["status_text"])
    job.result(species=species, guide_png_b64=guide["png_b64"], status_text=guide["status_text"],
               runnable_chain=guide["runnable_chain"], body=guide["body"],
               species_info=info)
    return 0


# ---------------------------------------------------------------- list_outputs / load_sprites
def job_list_outputs(job, params):
    outputs = creature_assets.list_outputs()
    job.result(outputs=outputs)
    return 0


def job_load_sprites(job, params):
    path = (params.get("path") or "").strip()
    if not path:
        raise JobError("parametre 'path' manquant")
    clip_name = (params.get("clip_name") or params.get("clip") or "").strip() or None
    data = creature_assets.load_sprites(path, clip_name)
    job.log("%s : %d directions, %dx%d" % (data["path"], len(data["directions"]), data["width"], data["height"]))
    job.result(width=data["width"], height=data["height"], directions=data["directions"],
               path=data["path"], clip_name=data["clip_name"])
    return 0


# ---------------------------------------------------------------- blob_monster (relais)
def _default_out_dir(element):
    stamp = time.strftime("%Y%m%d_%H%M%S")
    return str(px_paths.jobs_out_dir() / ("blob_%s_%s" % (element, stamp)))


def job_blob_monster(job, params):
    element = (params.get("element") or "").strip()
    if not element:
        raise JobError("parametre 'element' manquant")
    script = _blob_pipeline()
    if script is None:                          # pas d'arbre de recherche (ni script indique) : message clair
        raise JobError(px_paths.CHAIN_NEEDS_RESEARCH)
    if not script.is_file():
        raise JobError("blob_pipeline.py introuvable")
    python = _blob_python()
    if not python.is_file():
        raise JobError("interpreteur introuvable : %s" % creature_assets.rel(python))
    out_dir = (params.get("out_dir") or "").strip() or _default_out_dir(element)
    out_dir = str(px_paths.resolve_rel(out_dir).resolve())   # absolute: blob_pipeline runs its steps from another cwd
    cmd = [str(python), "-u", str(script), "--element", element]
    description = (params.get("description") or "").strip()
    if description:
        cmd += ["--description", description]
    cmd += ["--out", out_dir]
    job.progress("chaine blob : %s -> %s" % (element, out_dir), stage="start")
    work_dir = str(px_paths.research_dir() or px_paths.pixeliate_root())
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=work_dir,
                            text=True, encoding="utf-8", errors="replace", bufsize=1)

    def drain_stderr():
        for line in proc.stderr:
            line = line.rstrip()
            if line:
                job.log(line, stream="stderr")

    thread = threading.Thread(target=drain_stderr, daemon=True)
    thread.start()
    result = None
    for line in proc.stdout:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            job.log(line)
            continue
        if not isinstance(obj, dict):
            job.log(line)
            continue
        obj["job_id"] = job.job_id
        if obj.get("type") == "result":
            result = obj
            obj.setdefault("out_dir", out_dir)
        emit(obj)
    proc.wait()
    thread.join(timeout=5)
    if result is None:
        raise JobError("blob_pipeline.py n'a produit aucun resultat (code %d)" % proc.returncode)
    return 1 if result.get("status") == "error" else 0


JOBS = {
    "interpret": job_interpret,
    "interp_stop": job_interp_stop,
    "guide": job_guide,
    "list_outputs": job_list_outputs,
    "load_sprites": job_load_sprites,
    "blob_monster": job_blob_monster,
    **gen_jobs.JOBS,   # hardware_probe, image_from_text, character_views, animate_layer, propagate_master (2026-11-26)
                       # engines_list, engine_import_workflow, engine_remove, flows_get, flows_save (2026-11-27)
                       # comfy_answer (2026-11-27) : reponse a une question PxAsk
}


def load_params(path):
    if not path:
        return {}
    p = Path(path)
    if not p.is_file():
        raise JobError("fichier de parametres introuvable : %s" % path)
    raw = p.read_text(encoding="utf-8").strip()
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise JobError("les parametres doivent etre un objet JSON")
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(prog="run_job.py", description="Job runner Pixeliate")
    parser.add_argument("job", help="nom du job")
    parser.add_argument("params", nargs="?", default="", help="fichier JSON de parametres")
    parser.add_argument("--job-id", dest="job_id", default=None)
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    job_id = args.job_id or ("job-%d" % int(time.time() * 1000))
    job = Job(job_id)
    try:
        params = load_params(args.params)
    except Exception as exc:
        job.error(str(exc) or exc.__class__.__name__, traceback.format_exc())
        return 1
    handler = JOBS.get(args.job)
    if handler is None:
        job.error("job inconnu : %s (jobs : %s)" % (args.job, ", ".join(sorted(JOBS))))
        return 1
    try:
        return handler(job, params) or 0
    except Exception as exc:
        job.error(str(exc) or exc.__class__.__name__, traceback.format_exc())
        return 1


if __name__ == "__main__":
    sys.exit(main())

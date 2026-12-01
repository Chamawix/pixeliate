# AGENTS.md: rules for AI coding agents

Read this before changing anything. Humans: the same rules are in [CONTRIBUTING.md](CONTRIBUTING.md) and
[docs/MAINTAINING.md](docs/MAINTAINING.md).

## Architecture

```
pixeliate/
├── src/                      Frontend: HTML5 canvas editor, vanilla JS (main.js), Create tab (creer-ui.js),
│                             locales/{en,fr,es}.json
├── src-tauri/
│   ├── src/                  Rust shell: lib.rs (window, IPC), pipeline.rs (job runner), http_api.rs (:7569)
│   ├── jobs/                 Python job runner, started per job: run_job.py, gen_jobs.py, engines.py,
│   │   └── workflows/        the bundled ComfyUI workflows (*.pxwf.json)
│   └── sidecar/              Legacy torch sidecar (hidden unless the legacy setting is on)
├── comfyui-pixeliate/        The Pixeliate node pack for ComfyUI (PxAsk, PxPreview, PxText, PxSeed, blob nodes)
├── community-workflows/      The gallery, checked by tools/community_workflows.py
├── assets/                   Guides (mannequins), palettes, interpreter catalogue
├── docs/                     The workflow standard (a public contract), releasing, maintaining
├── e2e/                      Playwright tests driving the real app over CDP
├── test/                     pytest for the job layer
└── tools/                    export_public.py, clone_check.py, bump_version.py, setup_github.py, ...
```

Generation never happens in the app itself: every generation is a ComfyUI workflow that fills an archetype
(`image`, `views`, `animation`, `creature`, `retouch`) through nodes titled `px:…`. The format is described in
[docs/pixeliate-workflow-standard.md](docs/pixeliate-workflow-standard.md); do not change it without an issue.

## Rules

1. **The editor stays a pixel art editor.** Anything generated ends as ordinary pixels in layers and frames.
2. **Every visible text goes through `t()`** and exists in `en`, `fr` and `es` (`test/test_locales.py` checks).
3. **Every change comes with a test**: an e2e spec for the interface, a pytest for the job layer.
4. **Tests never need a GPU.** The e2e suite fakes the painting with `PIXELIATE_FAKE_GPU_JOBS=1`.
5. **No machine-specific path.** Paths go through `src-tauri/jobs/px_paths.py` and `comfy_locate.py`;
   `tools/export_public.py --scan-only` refuses personal paths, keys, model files and files over 10 MB.
6. **Never commit models, keys or tokens**, and never add a model download the user did not ask for.
7. **A workflow's style words never live in the `px:prompt` node**: the app overwrites that node with the
   user's words. Put fixed words in `PxText` nodes joined with `StringConcatenate`.
8. **One seed for the whole workflow**: when several samplers must vary together, feed them from one `PxSeed`
   node titled `px:seed`.
9. **Licences:** app code takes permissive or AGPL-compatible dependencies only; list new ones in `NOTICE`.
   Every model named in a workflow has its licence and an https link.

## Commands

```bash
npm install
npm run tauri dev                                   # run the app
npm run build:debug && npm run test:e2e             # interface, end to end
python -m pytest test/test_engines.py test/test_slots.py test/test_px_archetypes.py \
       test/test_community_workflows.py test/test_locales.py   # job layer (full list: docs/RELEASING.md)
cd src-tauri && cargo test --lib                    # Rust
python tools/clone_check.py                         # the project works on its own
python tools/community_workflows.py check --strict  # the gallery
python tools/export_public.py --scan-only           # nothing private would be published
```

Do not run `pytest test/` on everything: the folder also holds slow research scripts that need a GPU and models.

## Git

Branch from `main` (`feat/…`, `fix/…`, `docs/…`, `workflow/…`), open a pull request, title it in the
Conventional Commits style (`feat: …`, `fix: …`). Pull requests are squash-merged. Do not push to `main`,
do not force-push, and do not commit or push unless the person you work for asked you to.

## Done means

- [ ] The tests above that touch your change pass, and a new test covers it
- [ ] `clone_check.py` and `export_public.py --scan-only` are clean
- [ ] Texts exist in en / fr / es
- [ ] A line under `## [Unreleased]` in CHANGELOG.md if users will notice the change

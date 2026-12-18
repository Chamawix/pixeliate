# Releasing Pixeliate

For maintainers. Nothing here pushes anything: you run each step yourself.

## 1. First publication (once)

```bash
python tools/export_public.py --scan-only                 # must say 0 blocking findings
python tools/export_public.py --out ../pixeliate-public   # a clean copy, no history, no models
cd ../pixeliate-public
python tools/clone_check.py                               # the copy works on its own
git init -b main && git add . && git commit -m "feat: first public version"
git remote add origin https://github.com/Chamawix/pixeliate.git
git push -u origin main
python tools/setup_github.py --apply                      # labels, milestones, protection of main (docs/MAINTAINING.md)
```

After this first push, every change reaches `main` through a pull request (docs/MAINTAINING.md). To carry
changes from a private working tree into the public clone, never empty the clone:

```bash
python tools/export_public.py --update ../pixeliate-public   # copies what changed, deletes what left, keeps .git
cd ../pixeliate-public && git switch -c fix/short-name && git status   # read it, then commit, push, open a PR
```

The exporter leaves out build output, local work, the author's experiment scripts in `test/` and anything that
looks like a model or a personal path. If the scan blocks, fix the source file it names and run it again.
CI runs the same scan on every pull request.

## 2. Build the installer (per OS)

Each OS builds its own installer on its own machine. `tools/build_runtime.py` has the table of the runtimes
(`RUNTIMES`: URL and pinned sha256 per platform) and refuses any archive whose hash differs.

```bash
# Windows x64 (tested): python 3.12.8 embeddable from python.org, checked 2026-11-30
python tools/build_runtime.py --sha256 8d3f33be9eb810f23c102f08475af2854e50484b8e4e06275e937be61ce3d2fb
python tools/build_runtime.py --check
npm install
npm run tauri build -- --bundles nsis          # src-tauri/target/release/bundle/nsis/

# Linux x86_64 (experimental, untested): CPython 3.12.16 install_only, python-build-standalone 20261124
python tools/build_runtime.py --platform linux-x86_64 --sha256 6774c7f49ee21c1723f7ac91961a5bf9f3ee3ae6e4d82ff58bd358958b546461
npm run tauri build -- --bundles appimage,deb  # bundle/appimage/ and bundle/deb/

# macOS arm64 (experimental, untested): --platform macos-arm64 --sha256 431b99a9c2cdd37ad9b06e425be0e520d2dbce0552abe454257abef592fe3634
# macOS x86_64 (experimental, untested): --platform macos-x86_64 --sha256 ccce24cfd3f56f62561d2c9480fcc567ca3a9bac68450cd73e11aeb631befa1f
npm run tauri build -- --bundles app,dmg       # bundle/dmg/
```

`build_runtime.py --platform <key> --print-url` prints the URL and the pinned hash of a platform, without downloading.
Run it on the system the runtime is for: the smoke test runs the interpreter. Linux needs the WebKitGTK packages
(see `.github/workflows/release.yml`); macOS needs the Xcode command line tools.

`build_runtime.py` downloads the archive of the platform and the wheels of Pillow and numpy on the machine
that builds (runtime folder 93 MB on Windows, installer 28 MB). Always pass `--sha256` so a swapped archive is refused.
The installed app then uses `<install dir>/runtime/python.exe` (Windows) or `runtime/bin/python3` (Linux, macOS)
for its job runner, so the user needs no Python.
Models are never bundled: see the README and NOTICE.

`.github/workflows/release.yml` runs the four builds (Windows, Linux, macOS arm64 and x86_64) and attaches their
installers to one draft release. Linux and macOS builds are unsigned and marked experimental in the release notes.

## 3. Before tagging

- [ ] `python -m pytest test/test_engines.py test/test_slots.py test/test_px_archetypes.py test/test_community_workflows.py test/test_locales.py test/test_nodepack.py test/test_gen_jobs.py test/test_jobs.py test/test_comfy_locate.py test/test_px3d_lotA.py test/test_px3d_lotB.py test/test_retouch.py test/test_bump_version.py test/test_video_cleanup.py test/test_element_looks.py test/test_setup_github.py test/test_install_report.py test/test_build_runtime.py test/test_cross_platform.py test/test_export_update.py test/test_px3d_rig.py test/test_shape_words.py test/test_compare_rig_video.py test/test_py3d_package.py test/test_deps_install.py`
- [ ] `python tools/clone_check.py` and `python tools/community_workflows.py check --strict`
- [ ] `npm run build:debug && npm run test:e2e` (the legacy torch tile tests generate on the GPU: the card must be
      free; `npm run test:e2e:legacy` runs only them)
- [ ] `cargo test --lib` in `src-tauri/`
      Known local flake: the legacy GPU group (AI Generate, Inpaint, Seamless Tile) can time out at the end of a
      full run (they pass alone, and the two non-GPU tests that follow can fail in their wake): the torch sidecar
      has lost its CUDA state after the earlier real generations, all the more when the desktop already holds part
      of the card. Restart the app, free the GPU, and run `npm run test:e2e:legacy`. CI is the reference.
- [ ] NOTICE: re-run `cargo metadata` and check the npm lock file for new licences
- [ ] `python tools/bump_version.py X.Y.Z` (sets the version in `package.json`, `src-tauri/Cargo.toml` and `src-tauri/tauri.conf.json`, opens the section in `CHANGELOG.md`), then move the "Unreleased" notes under it
- [ ] `git tag vX.Y.Z && git push --tags`: `.github/workflows/release.yml` builds the installers (Windows, Linux, macOS) and attaches them to one DRAFT release; you read it and publish it

## What is this?

<!-- A workflow for the gallery, or a change to the app? Delete what does not apply. -->

### Gallery entry (`community-workflows/<archetype>/<slug>/`)

- [ ] `python tools/community_workflows.py check --strict` is green
- [ ] I ran it once in Pixeliate (or in ComfyUI) on my card: ______ (GPU), ______ min
- [ ] Every model has its licence and an https link, no model file is in the PR
- [ ] No key, token or personal path in the files
- [ ] If a node is online/cloud, `cloud` says who is billed
- [ ] I did not run `index`: a maintainer regenerates INDEX.md (or run it and commit the result)

### App change

Closes #<!-- issue number, if any -->

- [ ] The title follows Conventional Commits (`feat: …`, `fix: …`, `docs: …`), it becomes the commit on `main`
- [ ] Tests pass (`npm run test:e2e`, `python -m pytest test/test_engines.py ...`), and a new test covers the change
- [ ] Texts go through `t()` in en / fr / es
- [ ] A line under `## [Unreleased]` in CHANGELOG.md if users will notice it
- [ ] No model, key, token or personal path in the diff

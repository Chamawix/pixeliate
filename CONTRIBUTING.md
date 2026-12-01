# Contributing to Pixeliate

Thank you. The project is AGPL-3.0-or-later and has **no CLA**: what you contribute stays under that licence.

## Ways to help

| You are | Start here |
|---|---|
| A ComfyUI user | Make a workflow and add it to the gallery: [community-workflows/README.md](community-workflows/README.md) |
| A pixel artist | Try the editor, file what is awkward; palettes go in `assets/palettes/` |
| A translator | `src/locales/{en,fr,es}.json`: add a language by copying `en.json` (`python -m pytest test/test_locales.py` checks every key exists) |
| A developer | Pick an issue labelled `good first issue`, or one of the open roadmap items |

## Development

```bash
npm install
npm run tauri dev
npm run build:debug && npm run test:e2e   # the interface, driven end to end
python -m pytest test/test_engines.py test/test_slots.py test/test_px_archetypes.py test/test_community_workflows.py test/test_locales.py
```

Please keep these rules, they are what makes the app dependable:

- The editor stays a pixel art editor. A generation feature ends as pixels in layers and frames.
- Every user-visible text goes through `t()` and exists in English, French and Spanish.
- A bug fix or feature comes with a test: an e2e spec for the interface, a pytest for the job layer.
- Tests must not need a GPU: the e2e suite fakes the painting (`PIXELIATE_FAKE_GPU_JOBS=1`).
- Never commit models, keys, tokens or personal paths.
- Small, focused pull requests. Say what you tested and on which machine.

## Workflows and the standard

The format is a public contract: [docs/pixeliate-workflow-standard.md](docs/pixeliate-workflow-standard.md).
A change to it needs an issue first, because every gallery entry depends on it.

## Branches and pull requests

1. Fork the repository and make a branch from `main`: `feat/short-name`, `fix/short-name`, `docs/…`,
   `workflow/…` for a gallery entry.
2. Keep it small and focused. Open the pull request early as a draft if you want feedback.
3. Title it like a commit message, in the [Conventional Commits](https://www.conventionalcommits.org/) style:
   `feat: …`, `fix: …`, `docs: …`, `workflow: …`. It becomes the single commit on `main` (pull requests are
   squash-merged).
4. If users will notice the change, add a line under `## [Unreleased]` in [CHANGELOG.md](CHANGELOG.md).
5. CI must be green. A maintainer reviews, may ask for changes, and merges.

For anything big (a new archetype, a change to the standard, a new dependency), open an issue first so we agree on
the shape before you spend the time. How the project is run in detail: [docs/MAINTAINING.md](docs/MAINTAINING.md).

## Behaviour

Read the [code of conduct](CODE_OF_CONDUCT.md). In short: be kind and concrete, disagree about the work and not
the person.

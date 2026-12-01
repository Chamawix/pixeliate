# Maintaining Pixeliate

How the project is run: branches, pull requests, issues, versions and releases. Contributors only need
[CONTRIBUTING.md](../CONTRIBUTING.md); this page is the reference behind it.

## Branches: GitHub flow

```
main ──●────────●──────────●───────●──── (always releasable, protected)
        \      /  \       /         \
         feat/x     fix/y            tag v0.1.0 → release.yml builds the installer
```

- **`main` is the only long-lived branch.** It always builds and passes CI. Nobody pushes to it directly.
- **Every change is a short branch and a pull request**, named after what it does:
  `feat/…` (new feature), `fix/…` (bug), `docs/…`, `workflow/…` (gallery entry), `chore/…` (tooling, deps).
  Branches live days, not months. Contributors work from their fork.
- **Pull requests are squash-merged.** One pull request = one commit on `main`, whose title is the pull request
  title. The branch is deleted after the merge.
- **No `develop` branch.** With one maintainer and no fixed release dates, a second integration branch only
  delays feedback and doubles the merges. Unfinished work stays on its branch, or ships hidden behind a setting.
- **A fix for an older release** (only when `main` already holds changes that must not ship): branch
  `release/0.1.x` from the tag `v0.1.0`, cherry-pick the fix, tag `v0.1.1` there, and merge the fix into `main` too.

## Pull requests

- **Title** in the [Conventional Commits](https://www.conventionalcommits.org/) style, because it becomes the
  commit on `main`: `feat: retouch layer with a mask`, `fix(export): frame order in the JSON`,
  `workflow: Wan 2.2 5B small card`, `docs: …`, `test: …`, `chore: …`. Add `!` for a breaking change
  (`feat!: …`) and the label `breaking`.
- **Before merging:** the required CI checks are green, the conversations are resolved, user-visible changes have a
  line under `## [Unreleased]` in [CHANGELOG.md](../CHANGELOG.md), and texts exist in English, French and Spanish.
- **Reviews:** while there is a single maintainer, the maintainer may merge their own pull request once CI is
  green (GitHub does not let anyone approve their own pull request). When a second maintainer joins, one
  approval becomes required, in the branch protection and in [CODEOWNERS](../.github/CODEOWNERS).
- **Required checks** (branch protection): the gallery check and the standalone clone check. The Windows e2e job
  runs on every pull request too; make it required once it has been green on GitHub for a few weeks.

## Issues

| Label | Meaning |
|---|---|
| `needs-triage` | New, not looked at yet. Every template adds it; the maintainer removes it when sorted. |
| `bug`, `enhancement`, `documentation`, `question` | What kind of issue it is (GitHub's defaults). |
| `workflow`, `gallery`, `standard` | ComfyUI workflows: a broken import, a gallery entry, the standard itself. |
| `editor`, `create-tab`, `installer`, `i18n` | Which part of the app. |
| `good first issue`, `help wanted` | Open to newcomers / a hand is welcome. |
| `breaking`, `blocked`, `dependencies` | Changes a format or behaviour / waiting on something / Dependabot. |
| `duplicate`, `invalid`, `wontfix` | Closed without a change, always with a sentence saying why. |

- **Triage** at least once a week: label, ask for what is missing, set a milestone if it is planned.
- **Milestones** carry the roadmap: `v0.1 public alpha`, `v0.2 characters`, `v0.3 community`. An issue
  without a milestone is not planned yet, which is fine.
- **Questions and open ideas** go to Discussions; issues are for work to do.
- **Install reports** (label `install-report`, posted from the app) are data for the Tested machines table, not work: no triage. See [INSTALL_REPORTS.md](INSTALL_REPORTS.md).
- No bot closes issues automatically. An issue closes when it is fixed, or with an explanation.
- **Security reports** never go in public issues: private advisories only ([SECURITY.md](../SECURITY.md)).

## Versions and releases

- [Semantic Versioning](https://semver.org/). Before 1.0.0, a minor version (0.**2**.0) may break things; it says
  so in the changelog. The workflow standard has its own number (`standard: 2`) and changes only through an issue.
- Every release follows the checklist of [RELEASING.md](RELEASING.md): tests, `tools/bump_version.py X.Y.Z`,
  tag `vX.Y.Z` on `main`. `release.yml` then builds the Windows installer into a **draft** release, which the
  maintainer reads and publishes by hand.

## Dependencies

Dependabot opens grouped pull requests once a month for npm, Cargo and the GitHub Actions. A new dependency, or a
new model in a bundled workflow, needs its licence checked and added to [NOTICE](../NOTICE): app code accepts
permissive or AGPL-compatible licences only, and a model's licence is shown to the user, never hidden.

## First-time setup of the repository

After the first push, once: install the [GitHub CLI](https://cli.github.com/), run `gh auth login`, then

```bash
python tools/setup_github.py            # shows what it will do
python tools/setup_github.py --apply    # description and topics, squash-only merges, Discussions,
                                        # private vulnerability reports, labels, milestones, protection of main
```

Then, by hand in the repository settings: check that Actions are allowed, and enable Dependabot security updates
(Settings > Code security).

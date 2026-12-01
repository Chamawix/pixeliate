# Install reports

Pixeliate ships a Windows build (tested) and Linux and macOS builds (experimental). An install report tells the
maintainers which machines work, so that a public page can list the tested machines. Sharing one is always your
choice.

## What the app does, and what it does not

- **Nothing is sent by the app.** There is no server. Preferences > My machine > *Share an install report* (and the
  first-launch machine analysis, as a secondary link) builds the report on your machine and shows it to you in full.
- You choose the result (*It works*, *It partly works*, *It does not work*) and can type a note. The report updates
  as you choose.
- *Open on GitHub* opens your browser on a prefilled issue form. Only links that start with
  `https://github.com/Chamawix/pixeliate/` are ever opened. *Copy* copies the report text.
- **You** read the report, and **you** post it. The issue is public.

## What the report contains

The report is a block of `key: value` lines, one per line, in this order. The first line, `report: 1`, is the format
version. A key is never renamed without a new format number.

| Key | Meaning |
|---|---|
| `report` | Format version (1). |
| `pixeliate` | Pixeliate version, for example `0.1.0`. |
| `os` | Operating system family and name: `Windows 10`, `Windows 11`, `macOS`, `Linux`. |
| `os_version` | System version as the system reports it, for example `10.0.26100`. |
| `arch` | Processor architecture, for example `AMD64`. |
| `cpu_model` | Processor model name. |
| `cpu_cores` | Number of physical cores. |
| `ram_gb` | Memory in gigabytes, rounded. |
| `gpu` | Graphics card model, or `none`. |
| `gpu_vram_gb` | Graphics memory in gigabytes, or `none`. |
| `gpu_vendor` | Graphics card vendor (`nvidia`), or `none`. |
| `tier` | The hardware tier Pixeliate recommends: `high`, `full`, `light` or `none`. |
| `python` | Which Python runs the jobs: `embedded` (shipped with the app), `system`, or `dev` (a development environment). |
| `comfyui` | `found` or `missing`: whether Pixeliate found a ComfyUI folder. |
| `comfyui_running` | `yes` or `no`: whether ComfyUI answered at the moment of the report. |
| `node_pack` | `linked` or `not linked`: whether the Pixeliate node pack is in ComfyUI's `custom_nodes`. |
| `gallery` | Number of workflows in the gallery that comes with the app. |
| `outcome` | Your choice: `It works`, `It partly works`, `It does not work`. |
| `note` | What you typed, optional, one line. |
| `errors` | How many error lines follow. |
| `error_1`, `error_2`, … | The last job error messages of this session (at most 5). |

Unknown values are written as `unknown`. A report that is too long for the issue link keeps every key; the errors
are cut first, then the note, and the cut text ends with `(truncated)`.

## What is never in it

- Your name, your user name, or any path. Every path (a drive path such as `X:\...`, a home folder, `/home/...`,
  `/Users/...`) is replaced by `<path>`, and your user name by `<user>`, before the report is built.
- Your IP address, a machine identifier, a serial number, a hostname, the list of your files or your models.
- Anything from your drawings or your prompts, except the note you type yourself and the error messages (which are
  cleaned the same way).

## How the table is built

`tools/install_reports.py` reads the issues labelled `install-report` (open issues only: closing an issue withdraws
its report). Each issue body is read with the same parser the app's format is defined in (`parse_report`). An issue
without a readable report is counted and skipped. A pull request is ignored.

The rows group the reports by operating system family, graphics card and graphics memory. Each row counts the
outcomes and gives the latest Pixeliate version seen. The rows are sorted by the number of reports. No user name
appears in the table. When an issue holds a choice made on the form, that choice is counted; otherwise the outcome
of the report is.

The workflow `.github/workflows/install-reports.yml` runs when a report issue is opened, edited, labelled,
unlabelled, closed or reopened, every week, and on demand. It writes the table to the job summary, and into the
pinned issue when the repository variable `INSTALL_REPORTS_ISSUE` is set. Nothing is committed to the repository.

To run it by hand: `python tools/install_reports.py --repo Chamawix/pixeliate --out tested-machines.md`
(`GITHUB_TOKEN` in the environment is optional, it only raises the rate limit), or
`python tools/install_reports.py --from-json issues.json` with a saved list of issues.

## Removing your data

- Edit your issue to remove anything you do not want public, or **close** it: a closed issue leaves the table at the
  next run.
- Maintainers delete an issue on request.

## Maintainer setup (once)

1. Create an issue titled *Tested machines*, with any body. Pin it.
2. Note its number, then set the repository variable `INSTALL_REPORTS_ISSUE` to that number
   (Settings > Secrets and variables > Actions > Variables).
3. Run the workflow once with *Run workflow* (`workflow_dispatch`): the table appears in the issue.

The label `install-report` is created by `python tools/setup_github.py --apply`, with the other labels.

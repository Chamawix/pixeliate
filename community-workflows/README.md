# Community workflows

Workflows that other people made for Pixeliate: a better painter, a video model, a cloud provider, a whole
creature chain. Browse them in [INDEX.md](INDEX.md), download one, then in Pixeliate go to
*Preferences > My creations > Add my ComfyUI workflow*.

```
community-workflows/
  image/       one picture from a description
  views/       a character in 8 directions
  animation/   animate a layer
  creature/    an animated creature, every clip and direction
    <your-slug>/
      workflow.pxwf.json   the package: metadata + the ComfyUI API export
      README.md            what it makes, requirements, how you tested it
      preview.png|gif      what it produces (2 MB max)
```

An entry is only the workflow. **No model files are ever stored here**: each model is listed with its licence and
the link where to get it, and Pixeliate tells the user which ones are missing.

## Add yours in 5 steps

1. Read [the standard](../docs/pixeliate-workflow-standard.md) (10 minutes). The one rule: give a few nodes the titles `px:...`.
2. Start from a template: [image](../src-tauri/jobs/workflows/templates/px_image_template.pxwf.json) or [animation](../src-tauri/jobs/workflows/templates/px_animation_template.pxwf.json).
3. Copy [animation/pixeliate-wan22-14b-lightning](animation/pixeliate-wan22-14b-lightning) to `<archetype>/<your-slug>/` and edit the `pixeliate` block: name, notes, licence, models, vram_gb, minutes, params.
4. Check it: `python tools/community_workflows.py check --strict`. The checker is the app's own import code, so what passes here imports in Pixeliate.
5. Open a pull request. CI runs the same check. A maintainer also runs the workflow once before merging.

## What a good entry says

| Field | Why |
|---|---|
| `models[]` with `file`, `folder`, `licence`, `url` | people see what to download and whether they may use the result |
| `models[].download` (optional) and `models[].sha256` (optional) | a direct https link lets *Prepare* download the file after the licence is ticked; the hash is checked when given |
| `custom_nodes[]` with `name`, `url` | so it installs on a fresh ComfyUI |
| `vram_gb` and `minutes` | the smallest card you tested, and the time you measured, not a guess |
| `cloud` | if any node sends the prompt or pictures to a service: who is billed. The checker refuses a graph with cloud nodes and `"cloud": null` |
| `no_preview` | a sentence, when you cannot make a preview (a card you do not have): it replaces preview.png / preview.gif |
| `licence` | the licence of **your workflow file** (MIT, Apache-2.0, CC0-1.0, CC-BY-4.0, ...) |
| `params[]` | the knobs the user gets in the Advanced panel and that the chat fills ("16 colours") |

## What is refused

- model files, or anything over 6 MB per entry
- API keys, tokens, personal paths (`C:\Users\you\...`)
- a model whose licence you could not find
- a graph that does not fill its archetype (the checker names the missing `px:` role)
- workflows that need a click in ComfyUI's own page (the only interaction allowed is the `PxAsk` node)

Non-commercial models are accepted, but the index flags them so nobody is surprised.

## Reporting a problem with an entry

Open an issue naming the entry (`animation/pixeliate-wan22-14b-lightning`), your card, and the message Pixeliate showed.

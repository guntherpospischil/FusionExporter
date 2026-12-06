# FusionExporter

Copies Autodesk Fusion cloud projects down to a local folder tree: every Design as
a Fusion Archive (`.f3d`) and a STEP File, in folders that mirror the cloud's. Runs
again only export what changed, and the whole thing can run unattended overnight.

Anything that could not be copied faithfully says so, in writing, beside the files
or in the run's report. An archive that hides its own gaps is worse than one that
states them.

**Status:** all milestones (M0–M7) done. Exercised end to end on one real Team Hub
(38 Fusion Projects, 437 Items) on Windows with Fusion 2707.1.23; everything else
is tested against a fake Fusion (`python -m unittest`, about 590 tests).

## What you get

```
<Export Target>\
├── _fusion-exporter\          manifest, Run Reports, logs -- the tool's own
├── Gearbox\                   a Fusion Project
│   ├── f3d\Frame.f3d
│   ├── step\Frame.step
│   ├── original\bracket.step  an uploaded non-Fusion file, as uploaded
│   └── Housing\               a Fusion Folder
│       ├── f3d\Lid.f3d
│       └── step\Lid.step
└── Fixtures\
```

- **Every Design in two formats.** Fusion's own archive, and STEP for anything else
  that reads CAD. Uploaded non-Fusion files are copied as they are.
- **A Run Report per run** (`run-*.md` and `.json`), giving every Item exactly one
  outcome: *Exported*, *Exported With Warning*, *Skipped* or *Failed*, with the reason.
  The warnings matter: Fusion reports some exports as successful that should not be
  trusted — a STEP File with no solid bodies, hidden components left out, an
  assembly archive holding only references.
- **Assemblies are stated, not hidden.** The API cannot write an assembly's archive
  with its parts inside, so each part is exported in its own folder, and a
  `READ-ME-links-only.txt` beside the assembly says which archives are
  references-only and where their parts went.
- **Incremental.** A manifest remembers what was exported. A Design is exported
  again only when it has a new version, failed last time, or its files are missing.
- **Nothing is ever deleted** — not in Fusion, not on disk. Files a Design no longer
  produces are reported as orphans, or moved to `_fusion-exporter\superseded\`.

Out of scope, by decision: Drawings, electronics documents, version history, `.f3z`
packages, and anything that writes back to Fusion. [SPEC.md §1.1](./SPEC.md) says why.

## Why it works the way it does

There is no headless Fusion and no supported way to export a Design without opening
it, so this is a **Fusion add-in** working through Fusion's own API ([ADR
0001](./docs/adr/0001-in-app-add-in-over-cloud-routes.md) covers the cloud routes
and why they were rejected). Fusion is not built for long batch loops: it slows,
grows, and the occasional Design hangs the STEP export for ever. So for big exports
a separate **supervisor**, outside Fusion, launches it, watches its progress, and
restarts it — in chunks, and whenever it stalls.

## Requirements

- Windows, and Autodesk Fusion, signed in to the account whose Hub you export.
- Python 3.7 or later on the PATH — only for the supervisor, `tune` and the tests.
  The add-in itself runs on Fusion's bundled Python.
- Disk space: roughly twice the size of the Designs' archives (STEP Files are often
  larger than the `.f3d`).

## Install the add-in

1. Clone this repository somewhere permanent. The add-in loads the
   `fusion_exporter` package from the folder above it, so it must stay inside the
   repository.
2. In Fusion: **Utilities → Scripts and Add-Ins → Add-Ins → +**, pick the
   `FusionExporterAddIn` folder, tick **Run on Startup**, and **Run**.

After pulling new code, restart Fusion: its loaded modules outlive stopping and
starting the add-in.

## Export interactively

Press **Fusion Exporter** in the Utilities tab (Add-Ins panel). The dialog lists your
Hubs and Fusion Projects live from Fusion; choose the projects and an empty folder
as the Export Target, and press **OK**.

The run first reads every selected project, folder by folder, and exports nothing
until it has — every property read is a network call, so this takes minutes for a
big selection. It then exports at around 5–10 s per Design. **Stop after this
Item** ends it cleanly; run it again to carry on where it stopped.

**OK** saves your choices to `%APPDATA%\FusionExporter\config.json`; **Cancel**
saves nothing. "Re-export everything" applies to that one run only.

## Export unattended

For a whole Hub, use the supervisor. Save the selection with the dialog first, close
Fusion completely, then from the repository root:

```powershell
python -m fusion_exporter.supervisor --check
```

```powershell
python -m fusion_exporter.supervisor
```

The first only checks — Fusion closed, the target writable, enough disk, the screen
lock — and says which Fusion launcher it would start. The second runs until the
export is complete, keeping the machine awake. Leave Fusion alone while it runs: the
supervisor stops Fusion by name.

- `--config PATH` uses another configuration file than the dialog's — handy for
  keeping a whole-Hub selection apart from everyday ones.
- `--fusion PATH` names the launcher if it cannot be found (the target of Fusion's
  Start-menu shortcut).
- Exit status: 0 complete, 1 stopped or given up, 2 could not start.

To stop it early, create an empty file named `STOP` in
`<Export Target>\_fusion-exporter\`; the run stops after the current Item.

Each supervision writes `supervisor-*.txt` (for people) and `.jsonl` (for `tune`)
beside the Run Reports.

## Configuration

`%APPDATA%\FusionExporter\config.json`, written by the dialog. Hand edits are fine;
an unknown or misspelt key is refused rather than ignored.

| Key | Meaning | Default |
|---|---|---|
| `export_target` | Local root folder | required |
| `hub`, `projects` | What to export, by id (names are for people) | required |
| `step_extension` | `.step` or `.stp` | `.step` |
| `step_want_temp_ids` | Embed Fusion face/edge ids in STEP | `false` |
| `force_visibility` | Show hidden components before the STEP export | `false` |
| `open_visibly` | Open documents visibly (an escape hatch) | `false` |
| `chunk_size` | Designs per Fusion lifetime, under the supervisor | `200` |
| `stall_timeout_minutes` | Silence before the supervisor restarts Fusion | `12` |
| `systemic_failure_threshold` | Consecutive failures that stop a run | `10` |

The last three were measured on a real Hub ([SPEC.md §5.1](./SPEC.md)). To measure
them on yours, after a supervised run:

```powershell
python -m fusion_exporter.tune "<Export Target>"
```

It writes a `tuning-*.md` report with recommended values and the arithmetic behind
each. [docs/m7-trial.md](./docs/m7-trial.md) is the full procedure.

## Known limits

- **Assembly archives hold references, not geometry** — a platform limit, stated in
  every affected folder (see above). The STEP File beside it has the full geometry.
- **A Design that hangs Fusion** is tried twice, then recorded as Failed and not
  tried again until it changes. Whatever it wrote before hanging — usually its
  archive — is kept and listed.
- **Mesh-only Designs** get an archive and no STEP: STEP cannot carry meshes, and
  converting a complex one can hang Fusion.
- **Long paths:** Items whose output path would exceed Windows' 260 characters fail
  with that reason rather than being shortened silently.
- **Enterprise Hubs** are untested; the API lists Personal and Team Hubs.

## Repository

| Path | What |
|---|---|
| `fusion_exporter/core/` | Everything that does not need Fusion: decisions, naming, manifest, reports, tuning |
| `fusion_exporter/fusion/` | The Fusion side: walking projects, opening, exporting, the run loop |
| `fusion_exporter/supervisor/` | The supervisor (plain Python; never imports Fusion's API) |
| `FusionExporterAddIn/` | The add-in: button, dialog, unattended start |
| `tests/` | Unit and end-to-end tests against a fake Fusion |
| `spikes/` | Throwaway probes that settled the platform questions |
| [`SPEC.md`](./SPEC.md) | The specification, with every platform finding and why each decision was made |
| [`PLAN.md`](./PLAN.md) | The milestones and what each one found |
| [`GLOSSARY.md`](./GLOSSARY.md) | The vocabulary: Hub, Fusion Project, Item, Design, Export Target… |

The split between `core/` and `fusion/` is enforced by a test: nothing in `core/`,
the supervisor or `tune` may import Fusion's API, which is what lets most of the
tool be tested without Fusion.

## Tests

```powershell
python -m unittest discover -s tests -t .
```

No Fusion needed. The end-to-end tests run the real run loop and supervisor against
a fake Fusion that can hang, crash, refuse to close documents and be slow to list
its projects — each of those learned from a real run.

## License

[Apache-2.0](./LICENSE)

# M7 trial — exporting a real Hub, and measuring it

What to run, in what order, and what to send back, so that M7's exit criterion can
be judged and SPEC.md §5.1's defaults replaced with measured ones.

**Done, 2026-12-06: the exit criterion is met** and §5.1 holds the measured values
(PLAN.md M7). Steps 1–5 are done; step 6 stays open for want of such Designs. Kept as
the procedure for measuring again — on a much larger Hub, or another machine.

Allow an evening for the export itself. Most of the steps before it take minutes.

## 0. Before you start

- Python 3.7 or later on the PATH, outside Fusion, for the supervisor and `tune`.
- An Export Target on a local disk with room for the Hub: roughly twice the size of
  the Designs' archives, since STEP Files are often larger than the `.f3d`.
- Save and close everything in Fusion. The supervisor refuses to start while Fusion
  is running, because it stops Fusion by name and would close your session.
- Turn off the screen lock for the evening, or accept the risk in SPEC.md §10.4.

## 1. The environment probe (2 minutes, answers §14.3 and §14.10 in part) — done 2026-12-06

1. In Fusion: **Utilities → Scripts and Add-Ins → Scripts → +**, pick
   `spikes\environment_probe`, and **Run**.
2. Compare the Hubs it lists with the Hubs at the top of the Data Panel. Note any
   Hub that appears there but not in the probe, and what kind of Hub it is.
3. Send back `probe-environment.txt`. It holds no names or addresses beyond the Hub
   names, and only the last six characters of each id.

## 2. Install the add-in and run it once interactively (answers §14.9) — done 2026-12-06

1. **Scripts and Add-Ins → Add-Ins → +**, pick `FusionExporterAddIn`, tick **Run on
   Startup**, and **Run**. If it was already installed, **restart Fusion** whenever
   the code has changed: the add-in's modules stay loaded for the life of Fusion,
   so stopping and starting the add-in alone may keep running the old code.
2. Keep the full-Hub selection in a file of its own, so the small test below does
   not replace it. If the dialog's last saved selection is the whole Hub, copy it
   now; otherwise make the copy after selecting every project and pressing OK once
   (then **Stop after this Item** at once — it stops within a folder or two):

   ```powershell
   Copy-Item "$env:APPDATA\FusionExporter\config.json" "$env:APPDATA\FusionExporter\full-hub.json"
   ```
3. Open the dialog from the **Fusion Exporter** button in the **Scripts and Add-Ins**
   panel. Choose the Hub, **one small Fusion Project** — a handful of Designs — and
   an empty Export Target. Leave the numeric settings at their defaults.
4. Press **OK** and wait. Every run first reads all the selected projects, folder
   by folder, and exports nothing until it has; the dialog says "Reading Fusion
   Project 1 of 1". Once it switches to counting Items ("3 of 12 -- …"), let a few
   Designs finish, then press **Stop after this Item**.

*Why one small project:* reading is slow — every property is a network call. The
first attempt, with all 38 projects selected, had read 23 of them (68 folders) in
four minutes and exported nothing yet when it was cancelled. That is expected, not
a fault; it just makes a poor quick test.

Check, and note:

- Were files written under the Export Target, beside `_fusion-exporter`? If every
  Design fails with a document-close error instead, §14.9's ordering assumption is
  wrong. Stop here and send the Run Report.
- Are any documents the *exporter* opened left open afterwards? There should be
  none. A document you had open yourself stays open; the exporter never touches it.
- Did the progress dialog stay responsive (§14.5)?
- `_fusion-exporter\last-run-log.txt` now has a line per project read, with its
  folder and item counts and how long it took. Send it back: it is the first
  measurement of how long reading the whole Hub will take.

Only **OK** saves the dialog's choices, and OK always starts a run; **Cancel** saves
nothing. That is why the full-Hub selection is kept in its own file, which step 3
names with `--config`.

## 3. The supervised export (the evening) — done 2026-12-06

Close Fusion completely. Then, from the repository root:

```powershell
python -m fusion_exporter.supervisor --config "$env:APPDATA\FusionExporter\full-hub.json" --check
```

```powershell
python -m fusion_exporter.supervisor --config "$env:APPDATA\FusionExporter\full-hub.json"
```

The first only checks; fix anything it calls BLOCKED. The second runs until the
export is complete. Leave the machine alone. It is fine to look in now and then; it
is not fine to use Fusion.

Things worth noting while it runs, if you happen to see them (§14.10):

- Did Fusion show a document-recovery prompt after a restart? If so, the supervisor
  will report start-up timeouts — note it.
- Did a launch sit at Fusion's start screen without the export beginning? That is
  the add-in's start-up event not firing at start-up.

## 4. Measure it — done 2026-12-06

```powershell
python -m fusion_exporter.tune <Export Target>
```

It prints whether the M7 exit criterion is met and the recommended values, and
writes `tuning-YYYYMMDD-HHMMSS.md` and `.json` into `<Export Target>\_fusion-exporter\`.

## 5. Send back — done 2026-12-06

From `<Export Target>\_fusion-exporter\`:

- the newest `tuning-*.md` and `tuning-*.json`
- the newest `supervisor-*.txt` and `supervisor-*.jsonl`
- the newest `run-*.md` — the evidence the exit criterion asks for

and your notes from steps 1–3. The Run Reports name your Designs and folders; read
them before passing them on if that matters.

## 6. If you have them (§14.4, §14.7, §14.8)

None of these blocks M7. Each is a Design you may or may not have:

- **A Design with a linked Manufacture machine (§14.4).** After the export, open its
  `.f3d` from the `f3d` folder (**File → Open → Open from my computer**) and see
  whether the Manufacture workspace still has the machine.
- **A Design with T-Spline (Form) bodies and the timeline switched off (§14.7).** The
  Run Report must list it as **Failed** with the T-Spline reason, not as a stall.
- **A Design with one body hidden inside a visible component (§14.7).** Compare the
  STEP File with the Design: is the hidden body in it?
- **An uploaded non-Fusion file (§14.8).** Its `original` copy should be there. The
  run log says which download form it needed.

## What happened

The first supervised start found three things no fake Fusion could: the supervisor
started a launcher copy without its `.ini`; reading a folder failed while Fusion's
data was still loading; and the Hub listed no projects for the first half-minute.
Each was fixed and recorded (SPEC §10.5, §6.2, §10.2). The fourth start exported
the whole Hub: 6 launches, 2.4 hours, 437 Items, one Design given up after its STEP
export hung. The tuning report then led to two more fixes — a stalled Design's
finished archive is now kept on record, and the stall rule no longer asks for 47
minutes — and §5.1's defaults were replaced: `chunk_size` 200,
`stall_timeout_minutes` 12, `systemic_failure_threshold` 10.

Configuration files saved before then keep the values they were saved with, until
the dialog saves new ones or they are edited.

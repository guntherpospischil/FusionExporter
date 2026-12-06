# Spikes

Throwaway probes for the open questions in [SPEC.md](../SPEC.md) §14. They share no
code with the tool.

The first three questions here are answered — see SPEC §14.1 and §14.2 for the
results and what they changed. `environment_probe` was added for M7 and run on
2026-12-06 (`test4/probe-environment.txt`); see SPEC §14.3 and §14.10. Keep `compare_archives.py` and `archive_content_probe`: both
are worth re-running against M2's fixture assembly, since the design they were first
run on was a single component with one appearance.

| Script | Question | State |
|---|---|---|
| `invisible_export_probe` | Does export work on an invisibly-opened document? (§14.1) | **answered: yes** |
| `archive_extension_probe` | Do the exporters append their own extension? (§14.2) | **answered: conditionally** |
| `compare_archives.py` | Is an invisible archive missing anything? | tool, no Fusion needed |
| `archive_content_probe` | Do the two archives reconstruct the same model? | **answered: yes** |
| `environment_probe` | Which Hubs does the API see; does `isStartupComplete` exist? (§14.3, §14.10) | **§14.10: exists.** §14.3: partly — no enterprise type exists in the API; needs an account with an enterprise Hub |

## Running the Fusion scripts

1. **Utilities** → **Scripts and Add-Ins** → **Scripts** tab → green **+** →
   **Script from folder**, and pick one of the folders here. Once per probe.
2. Open a saved cloud design — ideally one with solid bodies and nothing hidden.
3. Select the script and press **Run**. Pick an output folder when asked; a report
   is written there and a summary shown.

`invisible_export_probe` **closes the active document without saving**, because it
has to reopen the same DataFile invisibly. Save your work first. The others close
nothing of yours; `environment_probe` needs no document open at all.

## compare_archives.py

Plain Python, no Fusion:

```
python compare_archives.py visible.f3d invisible.f3d
```

A Fusion Archive is a zip container. This sorts its streams into categories and
compares them by uncompressed length and CRC, because the payloads use a compression
method Python cannot read and the stream names carry fresh GUIDs on every export.

Three tiers of verdict, deliberately:

- **BREP geometry** and **design data + history** are the archive's reason for
  existing. Any difference is disqualifying.
- **OGS graphics cache** and **browser model-tree state** are viewport artefacts. An
  invisibly-opened document never draws, so it has nothing to cache; a difference
  here is expected and is where the whole 24% size gap lives.
- Everything else is reported as **unexplained** — neither expected nor fatal. On
  the measured pair this flagged a 45-byte difference in the appearance streams,
  which is almost certainly an embedded identifier rather than a lost material, but
  is not proven. `archive_content_probe` is what settles it.

The whitelist was deliberately *not* widened to make that 45 bytes disappear.

## archive_content_probe

The functional counterpart to `compare_archives.py`, and the last open piece of
§14.1. Imports `visible.f3d` and `invisible.f3d` into new documents and compares what
Fusion actually reconstructs: components, occurrences, bodies, solid bodies, volume,
surface area, timeline length, and the set of appearance names.

Point it at the folder `invisible_export_probe` wrote. Read the result as:

- **everything the same** → §14.1 is closed; the archive size difference is viewport
  cache only, and the appearance delta was an identifier
- **anything differs** → invisible export loses something; §13 should fall back to
  visible opens until it is understood

The appearance names are in there specifically to close the 45-byte question.

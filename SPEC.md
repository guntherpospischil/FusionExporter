# Fusion Exporter — Specification

Status: **draft, pre-implementation**
Date: 2026-12-05

A tool that copies the contents of Autodesk Fusion cloud projects down to a local
folder tree, as Fusion Archives and STEP Files, mirroring the cloud folder structure.

Terms written in the vocabulary of [GLOSSARY.md](./GLOSSARY.md) are used throughout
with exactly the meanings defined there. In particular **Fusion Project** and
**Fusion Folder** always mean the cloud-side things, **Item** means anything in a
Fusion Folder that is not a folder, and **Design** means only those Items that open
as a Fusion 3D model and are therefore exportable.

---

## 1. Purpose

Produce a local, self-describing copy of selected Fusion Projects in which:

- every exportable Design is present in Fusion's own format and in a neutral
  interchange format,
- the folder structure of the cloud is recognisable on disk,
- and anything that could **not** be copied faithfully says so, in writing, next to
  or about the files concerned.

The third point carries as much weight as the first two. The platform cannot archive
every kind of Fusion content faithfully (§3), and an archive that hides its own gaps
is worse than one that states them.

### 1.1 Non-goals

Deliberately out of scope. Each is a decision, not an oversight.

| Not done | Why |
|---|---|
| Exporting Drawings | Native `.f2d` cannot be saved out at all; only DWG/DXF/PDF are reachable, and only through a Preview API (§3.6). Listed as a future extension in §14. |
| Exporting electronics documents | Only EAGLE 9.6.2 formats are reachable, through a namespace Autodesk marks Preview with an explicit instruction not to ship against it (§3.6). |
| Exporting version history | Latest version only (§6.3). Fusion remains the system of record for history. |
| Producing `.f3z` | The in-app API has no such capability (§3.4). |
| Re-assembling Linked Designs | The tool records the Reference Graph; reconstruction is a human act. |
| Deleting anything, anywhere | Neither in Fusion nor in the Export Target. Orphans are reported (§9.3). A file the current Design can no longer produce is *moved* to `_fusion-exporter\superseded\` (§7.2), never deleted. |
| Uploading, syncing or two-way operation | Strictly one direction: cloud to disk. |
| Running without a signed-in Fusion installation | See §3.3 and ADR candidate in §13. |

---

## 2. Deliverables of this specification

This document, [GLOSSARY.md](./GLOSSARY.md), and
[ADR 0001](./docs/adr/0001-in-app-add-in-over-cloud-routes.md), which records why the
in-app route was chosen over the two cloud routes. No implementation exists yet.

Two prerequisites must be settled **before** implementation begins, because each can
invalidate part of the design. Both have throwaway probes in
[`spikes/`](./spikes/README.md); the questions are §14.1 and §14.2.

---

## 3. Platform constraints

These are verified properties of the platform, not design choices. The design exists
largely to accommodate them, so they are stated first.

### 3.1 Every Design must be opened to be exported

`DataFile.download` is documented to work for non-Fusion data but to **fail for F3D
files**. There is no in-app route to a Design's bytes without opening it as a
document and driving the export manager. Consequence: export cost is dominated by
document opens.

### 3.2 Enumeration and export are slow

An Autodesk engineering manager has stated that the Data API is "inherently slow in
nature because it makes the REST API call to Fusion DM system" on each access.
Reported measurements: enumerating a hub of 10 projects / 50 folders / 84 Items took
about a minute for names alone; a STEP export of a 317-Design project took about 27
minutes, i.e. roughly 5 seconds per Design.

Consequences: every property read on a cloud object is treated as a network call and
cached; a whole-hub Export Run is an overnight job; and incremental re-runs (§9) are
a requirement rather than an optimisation.

### 3.3 There is no headless or out-of-process operation

Autodesk staff have confirmed there is no out-of-process API and no supported
command-line invocation. Undocumented executable switches have been observed in a
single community report but are explicitly treated here as **unsupported**. The only
documented automatic entry point is an add-in manifest flag that runs code when
Fusion starts.

Consequence: the tool is an add-in inside a running, signed-in Fusion with a UI
(§4), and the supervisor's only lever over Fusion is starting and killing the
process (§10).

### 3.4 The API can never write a Fusion Archive containing geometry for a Linked Design

The export manager offers no `.f3z` factory. An official support article confirms
Fusion's own UI refuses `.f3d` when a design contains linked components, or when a
Manufacture machine is linked, and offers only `.f3z`. API expert consensus is that
real `.f3z` files are produced only server-side. Third-party experience is that an
`.f3d` written from a Linked Design contains only references, which still point at
the original cloud files, so it is not portable.

Consequence: §7.3. The Fusion Archive of a Linked Design is written, but is not an
archive in any useful sense, and the tool says so.

### 3.5 A long batch loop is expected to fail

Autodesk's threading documentation states that the yield function a long loop needs
"is not appropriate in a long term loop and will likely result in Fusion crashing at
some point", while simultaneously forbidding Fusion API calls from worker threads.
There is therefore no officially supported pattern for this tool's main loop.

Community measurements of long loops report 8–12 GB of memory consumed and, more
importantly, **superlinear slowdown** — later iterations take longer than earlier
ones.

Consequence: the supervisor (§10) is mandatory, not a refinement.

### 3.6 Per-Item export capability

| Item kind | Typical extension | Fusion Archive | STEP | Handling |
|---|---|---|---|---|
| Design | `f3d` | yes | yes, if solid bodies | exported (§7) |
| Linked Design | `f3d` | links only | yes, full geometry | exported with warning (§7.3) |
| Drawing | `f2d` | no | no | skipped (§7.5) |
| Electronics document | `fsch`, `fbrd`, `flbr`, `fprj` | no | no | skipped (§7.5) |
| Untranslated Upload | original extension | no | no | copied as-is (§7.4) |

Generative studies, simulation studies, CAM setups, flat patterns and working models
are not separate Items; they live inside a Design's document and are not separately
addressable here.

### 3.7 STEP export has three silent failure modes

1. **Hidden components are omitted.** An official article confirms that a component
   not visible at export time is absent from the resulting STEP File.
2. **A Design with no solid bodies** (mesh-only, or sketches only) produces a valid,
   body-free STEP File and reports success.
3. **A complex mesh can hang the conversion indefinitely**, with no error and no
   return. Because Fusion is single-threaded for API work, nothing inside Fusion can
   detect or interrupt this.

Consequences: §7.2 (inspection before export) and §10.3 (the stall watchdog, which
is the only possible remedy for the third).

### 3.8 The export call's return value is unreliable

The success boolean is documented only as "true if the export was successful", but is
reported to return true on failed translations *and* false on successful ones.

Consequence: every export is verified by inspecting what appeared on disk (§7.6).
The boolean is advisory only.

### 3.9 Closing documents

Closing with "save changes" raises a modal prompt, which would hang an unattended
run; closing is also unsupported inside command event handlers. Consequence:
documents are always closed without saving, and the export loop never runs inside a
command handler (§4.2).

---

## 4. Architecture

Two components.

### 4.1 The add-in

A Fusion add-in, written in Python against the in-app API. It performs selection,
traversal, export, inspection, verification, manifest maintenance and reporting. It
is fully usable on its own, without the supervisor — that is how a single Fusion
Project is exported interactively.

The add-in manifest sets the run-on-startup flag, which is what makes auto-resume
(§10.2) possible. **Auto-resume fires only when the manifest for a target holds an
explicit in-progress flag**; otherwise starting Fusion for ordinary work must have no
effect whatsoever.

*As built (M5):* the add-in loads at start-up only to create its button. Nothing it
does on start-up exports anything; auto-resume arrives with the supervisor (M6).
Fusion holds event handlers weakly, so the add-in keeps a reference to every handler
it registers, or the button would silently stop responding once one was collected.

**One run at a time** (review, 2026-12-05). A run yields to Fusion's UI between Items
(§11.5), so without a guard a second run could start inside the first — someone
pressing Export during an unattended chunk — and the two would interleave their
writes to one manifest. The runner refuses to start while another run is active in
the same Fusion, and the add-in greys its button out for the duration.

### 4.2 Command-handler constraint

The export loop must not run inside a command's event handlers, because documents
cannot be closed there (§3.9). The command that the toolbar button invokes therefore
only edits configuration (§5) and schedules the run; the loop itself begins after the
command has terminated.

*As built (M5):* the dialog's OK handler validates and saves the configuration, then
fires a custom event, and returns. The export runs in that custom event's handler.
That the event is delivered only after the command has finished — so that closing
documents is allowed — is the documented pattern, but has not been verified in Fusion
(§14.9).

### 4.3 The supervisor

A separate process, outside Fusion. It launches Fusion, watches the manifest as a
progress heartbeat, kills and relaunches Fusion on a stall or at a chunk boundary,
and holds the machine awake for the duration. It is the only component that can
recover from §3.5 and §3.7.3. Full behaviour in §10.

### 4.4 Entry point in the Fusion UI

A button in the **Utilities** tab of the Design workspace, alongside Fusion's other
export and add-in commands.

---

## 5. Configuration

A single configuration file is the definition of an Export Run. The dialog is an
editor for that file; the supervisor and auto-resume read the same file and need no
UI. There is exactly one representation, with two front doors.

The configuration file lives **in the user profile**, at
`%APPDATA%\FusionExporter\config.json`, not in the Export Target: losing or moving an
archive must never lose settings, and an Export Target must never be polluted with
configuration. (An earlier draft said "beside the add-in"; the add-in's code may be a
source checkout, where a file of local paths would end up under version control.) The manifest (§9.1), by contrast,
lives inside the Export Target, because it describes that specific tree and must
travel with it.

The dialog populates the Hub and Fusion Project lists live from Fusion, so no
identifier is ever typed by hand. The Export Target is chosen with Fusion's own
folder picker, not a typed path.

Configuration contents:

| Key | Meaning | Default |
|---|---|---|
| `export_target` | Local root directory | none; required |
| `hub` | The Hub to export from, as `{id, name}` | none; required |
| `projects` | The Fusion Projects selected, each as `{id, name}` | none; required |
| `step_extension` | `.step` or `.stp` — the only two the exporter honours (§14.2) | `.step` |
| `step_want_temp_ids` | Embed Fusion face and edge identifiers in the STEP File | `false` |
| `force_visibility` | Switch hidden components on before STEP export | `false` |
| `full_reexport` | Re-export everything, once (see below) | `false` |
| `open_visibly` | Open documents visibly — an escape hatch for §13 | `false` |
| `chunk_size` | Designs per Fusion lifetime | 200 |
| `stall_timeout_minutes` | Heartbeat silence before the supervisor kills Fusion | 12 |
| `systemic_failure_threshold` | Consecutive failures that stop a run | 10 |
| `show_progress_dialog` | Show the in-Fusion progress dialog | `true` interactive, `false` under supervisor |

**Ids are authoritative, names are for people.** A Hub or Fusion Project renamed in
Fusion is still found; the name in the file is only there so a person can read it.
A selected project that no longer exists is skipped with a warning; if none remain,
the run stops.

**Unknown keys are refused, not ignored.** A misspelt `"full_reexprot": true` that
silently did nothing is exactly the mistake a hand-edited file invites. Every problem
is reported at once, so fixing a file is not a sequence of single complaints. A file
that exists but cannot be read is an error, never silently replaced.

**`full_reexport` is a one-off request, not a standing setting** (decided in M5). Left
true, every supervised restart (§10.2) would start the whole export over and the run
would never finish. So the run records the request in the manifest as a numbered
generation (§9.2), and the add-in clears the flag in this file as soon as the manifest
has recorded it — not at the end of the run, when a crash could have left it
standing. In the dialog it is a checkbox labelled "this run only", unticked every
time the dialog opens. The dialog never saves it to the file at all: it goes straight
to the run it starts. Saving it and relying on the run to clear it left a window — a
run that failed before recording the request (the Hub not yet visible, say) left it
set, and the next supervised run would have re-exported everything unasked.

### 5.1 Rationale for the four numeric defaults

**Measured, 2026-12-06** (M7): `python -m fusion_exporter.tune` (§5.2) on the
unattended export of a whole Team Hub — 38 Fusion Projects, 437 Items, 384 Designs
timed across four Fusion processes of up to 100 Designs, Fusion 2707.1.23 on a
68.6 GB machine. One Hub on one machine: a much larger Hub, or a smaller machine,
should run `tune` again.

- **chunk_size 200** (was 100, reasoned). No slowdown with position was found —
  the Theil–Sen slope was −0.002 s per Design — and memory grew 7.7 MB per Design
  from 2.06 GB, which would reach 60% of memory only after some 5,000. Neither
  bound bites, so the cap does: twice the longest process measured. A restart costs
  8.7 minutes, nearly all of it walking the selection again, so fewer restarts are
  worth having. The §3.5 reports of memory growth and superlinear slowdown were not
  reproduced at 100 Designs; 200 is as far as the evidence reaches.
- **stall_timeout 12 min** (was 10). Ordinary exports were short — median 6.4 s,
  99th percentile 28 s — but one Design took 15.5 minutes. Twelve minutes is the
  §5.2 rule: the longest fits a retry's doubled allowance (24 minutes) with half
  again to spare, so such a Design stalls once and passes on the retry, while a
  real hang costs 12 + 24 minutes before it is given up on.
- **systemic_failure_threshold 10** (unchanged). The run had no streak of failures
  at all, so nothing argues for changing it: individual bad Designs cluster rarely;
  ten in a row indicates sign-out, a full disk or a lost connection, not data.
- **step_want_temp_ids** — off, because the identifiers serve round-trip
  integrations rather than archives (§8.4). Exposed because turning them on costs
  nothing if a consumer wants them.

### 5.2 Measuring them (M7)

```
python -m fusion_exporter.tune <Export Target>
```

Reads every Run Report and supervisor journal in the target's `_fusion-exporter\`
and writes `tuning-YYYYMMDD-HHMMSS.md` and `.json` beside them. Changes nothing else.
Each recommendation is given with the arithmetic behind it, so it can be checked
rather than trusted, and where the evidence is too thin there is no number at all.

- **chunk_size** trades a restart's fixed cost `R` — killing Fusion, starting it,
  signing in, and walking the selection again, which every run repeats — against
  degradation. If each Design takes `b` seconds longer per Design the process has
  already opened, the cost per Design is least at `n = √(2R/b)`. Memory bounds it
  separately: growth of `m` bytes per Design from a base `M₀` reaches 60% of physical
  memory after `(0.6·RAM − M₀)/m`. The smaller wins, rounded down, within 10–500, and
  never more than twice the longest Fusion process actually measured. Both slopes
  are Theil–Sen estimates — the median of pairwise slopes within each Fusion
  process — because Design sizes vary by orders of magnitude, and a least-squares
  fit would follow the largest few. No recommendation under 30 Designs across two
  processes.
- **stall_timeout_minutes** covers the ordinary silence on the first attempt and
  the longest only on a retry: at least three times the 99th-percentile silence,
  and at least 1.5 times the longest within the doubled allowance a retry after a
  stall gets (§10.3) — and never under five minutes. A silence is an export or a
  download, since neither can beat a heartbeat. After any stall it is never
  *lowered*: a stalled Design's real duration is unknown, and if it was large rather
  than hung, a shorter timeout makes things worse.

  *Revised after the first real run.* The rule was three times the longest silence.
  On the real Hub that asked for 47 minutes, for one Design of 15.5 minutes. But a
  hung Design is tried twice before it is given up on, the second time with double
  the allowance, so it costs three timeouts: 141 minutes at 47, against 36 at 12.
  The one long Design, at 12, costs a wasted allowance and a restart once.
- **systemic_failure_threshold** is twice the longest run of failures that a run
  survived, never under five; the current value is kept while it already has that
  margin. A run the threshold itself stopped is not evidence either way, and is
  listed for a person to judge.

The same report records what §14.6 asked to be captured if it manifests, and judges
PLAN.md's M7 exit criterion: the latest supervision finished complete, its last run
completed with nothing left unreached, and every Fusion Project in the Hub was
selected. Failed Items do not count against it; they are outcomes, each with its
reason.

*What feeds it.* The Run Report's JSON (schema 2, §11.3) carries a sample per Design
and per download: its time, Fusion's private bytes afterwards, its position in the
**Fusion process's lifetime** — not the run's, since degradation accumulates per
process and an interactive user may run several exports in one session — and what
the environment was doing (§14.6). The report's measurements add physical memory,
the time spent walking and planning, and how many projects the Hub has. The
supervisor's journal (§10.5) adds start-up and exit times per launch.

---

## 6. Scope of an Export Run

### 6.1 Selection

The dialog lists accessible Hubs; one is chosen. It then lists that Hub's Fusion
Projects, which are ticked individually, with "select all" available. Project
enumeration is cheap; walking their contents is not (§3.2), so the dialog appears
promptly.

Rejected alternatives: exporting everything in every Hub unconditionally (commits
every run to the longest possible duration, and makes re-exporting one Fusion Project
impossible); deriving scope from Fusion's "active hub" (makes export scope depend on
implicit state set elsewhere); folder-level selection (the dialog would have to walk
folder trees to populate itself, which is the slow operation).

**Every project in the Hub takes part in naming, selected or not** (M5). Project
directories sit side by side at the Export Target root, so whether `Gearbox` needs a
collision suffix must not depend on whether `gearbox` happens to be selected this
run — or selecting one more project would rename an existing tree, re-export it
under the new name and orphan the old one. This is §8.5's "every sibling counts" rule
applied at the root; listing a Hub's projects is cheap.

### 6.2 Traversal

Each selected Fusion Project is walked from its root folder, depth-first, recursing
into Fusion Folders and visiting every Item.

A Child Design is an ordinary Item in its own Fusion Folder, so traversal meets it
on its own terms and exports it **once, at its own location**. The output is a mirror
of the Fusion folder tree, not an assembly tree. Designs are never duplicated beside
their parents, and a Child Design is never skipped merely because something
references it.

A folder whose contents cannot be read is waited for, not skipped: the read is
retried after 2, 5, 10, 20, 30 and 60 s (about two minutes), each retry logged.
Observed 2026-12-06: some 20 s into an unattended start — Fusion ready, the Hub
visible — reading the first folder's files failed with `InternalValidationError :
status.isOk() && files`; the same projects had read cleanly interactively, so
Fusion's data layer was evidently still loading. A folder that still cannot be
read ends the run, naming the folder; unattended, that is retryable with a fresh
Fusion (§10), within the supervisor's limit on fruitless launches. Skipping it
instead would make every Item in it look deleted.

### 6.3 Versions

The **latest version** of each Design only. The version number is recorded in the
manifest and the Run Report, and is the basis of the incremental decision (§9.2). It
does **not** appear in filenames, so re-runs overwrite cleanly instead of
accumulating `Lid_v11`, `Lid_v12` side by side.

---

## 7. Per-Item processing

### 7.1 Classification

An Item's kind is determined before opening it, from its extension and its reference
flags (§3.6). Non-Designs never cause a document open. Linked Designs are detectable
before opening, so §7.3 costs nothing.

### 7.2 Inspection before export

Once a Design's document is open, and before exporting STEP, the tool checks for the
conditions in §3.7 that make a STEP export untrustworthy or dangerous:

| Condition | Action |
|---|---|
| Hidden components present | export anyway; Outcome **Exported With Warning**, naming the omitted components |
| Only mesh bodies — no solid or surface bodies | **do not** attempt STEP; Outcome **Exported With Warning**, with the Fusion Archive alone |
| No solid bodies, but surface bodies or nothing at all | export anyway; Outcome **Exported With Warning**, stating the STEP File is empty of solids |
| T-Spline body with timeline disabled | **do not** attempt STEP; Outcome **Failed** with that reason |

The last converts a run-killing modal stall into one recorded failure, and is the
most valuable check of the four.

**Why a mesh-only Design gets no STEP export at all** (decided 2026-12-05). Autodesk
documents both that STEP cannot carry a triangle mesh — so the file would contain no
bodies — and that converting a complex mesh can hang the export indefinitely, with
no error and no return (§3.7). Attempting it buys an empty file at the risk of a
stall. A Design counts as mesh-only only when it is *known* to have no B-Rep bodies
and has at least one mesh; an unreadable body count is never treated as zero.

Two neighbouring cases are deliberately left exporting. A Design with **surface
bodies** but no solids is not mesh-only: surfaces are valid STEP geometry, so its
STEP File has content, and it is warned about as having no solids. A Design with
**solids and meshes** is exported for the sake of its solids, which means the hang
risk of a complex mesh remains there; that is the watchdog's to catch (§10.3).

A skipped STEP is a warning, not a failure, unlike a refused one: nothing is missing
that a fixed Design would produce. The T-Spline refusal is checked first and takes
precedence, since T-Splines are geometry that *would* export once the timeline is
switched back on.

**A STEP File the Design can no longer produce is moved aside** (added after review,
2026-12-05). When STEP is refused or skipped, any STEP File an earlier run left at
that path describes the Design as it *was*, and nothing will refresh it until the
Design changes. Left in place it looks current. So it is moved to
`_fusion-exporter\superseded\`, at the same relative path, numbered if an earlier
copy is already there, and the Item's detail says where it went. It is moved, not
deleted (§1.1).

This applies only when STEP is *not attempted*. When an export is attempted and
fails, the previous file is left where it is: the failure may be transient, the old
file is the last good copy, and the Item is recorded Failed and retried.

Nothing is mutated and nothing is ever saved. If `force_visibility` is enabled,
hidden components are switched on before export and the document is still discarded
unsaved; the default is off, because hidden state is usually deliberate —
construction bodies, rejected variants, reference imports — and silently adding
geometry the designer switched off is worse than reporting that some was. A forced
export is recorded as clean, with the components it revealed named in the detail.

**Only the STEP File is affected.** The Fusion Archive keeps hidden components and
does not raise the T-Spline dialog, so it is always attempted, and it is exported
*before* any components are revealed, so it carries the designer's own visibility.
A Design whose STEP is refused therefore still gets its archive. It is recorded
**Failed** nonetheless, which is deliberate: a Failed Item is retried on the next
run (§9.2), and the missing STEP File is a real gap that should keep being retried
until the Design is fixed.

**Facts that cannot be read are handled conservatively, and always reported.** A
fact the tool could not gather is recorded as unknown — never as zero, since an
unreadable body list must not produce a false "no solid bodies" warning — and every
unknown is named in the Item's detail. Two unknowns are treated asymmetrically, on
purpose:

- An **unknown design type** with known T-Spline bodies refuses STEP. That costs one
  Design's STEP File, retried next run; a stall costs a whole restart cycle.
- An **unknown T-Spline count** does not. Refusing there would turn a detection gap
  into the loss of the STEP File of every direct-modelling Design for as long as the
  gap lasts. The watchdog (§10.3) exists for the residual case.

Whether T-Spline bodies are reliably detectable in exactly the case that raises the
dialog is not yet verified (§14.7).

### 7.3 Linked Designs

The Fusion Archive is written, despite §3.4, so that the rule "every Design yields
both formats" holds without exception. Three things accompany it:

1. Outcome **Exported With Warning**, stating that the archive contains references
   only.
2. An entry in the Reference Graph naming each Child Design and the path it was
   written to — the information actually needed to rebuild the assembly.
3. A single note file in the Format Folder holding the archive, naming which archives
   there are references-only and what is missing. The caveat must travel with the
   files, because a Run Report will eventually be separated from the tree it
   describes.

No geometry is lost by this when everything goes well: every Child Design is
exported at its own location (§6.2), and the Linked Design's STEP File carries the
fully resolved geometry. The note exists for the cases where it does not go well.

**The note.** `READ-ME-links-only.txt`, plain text, in each `f3d\` folder holding at
least one references-only archive. It opens by saying plainly that these files are
not self-contained backups, then lists each archive with:

- the path of the STEP File beside it, which carries the complete geometry — or a
  statement that none was written;
- each referenced design, with the path its own archive was written to, or why it
  is missing: not exported in this run (with the reason), not reached because the
  run stopped, or not part of this export because it lives outside the selected
  Fusion Projects. A reference that is itself a Linked Design is marked as such.

Paths are relative to the Export Target, so the note stays correct if the tree is
moved. Entries are ordered by name, so an unchanged run rewrites an identical note.

**When it is written.** At the end of the run, from the run's own results, because a
Child Design may come later in the traversal than the design referencing it, and
where it ended up is not known until it has been processed. A run that stops early
still writes its notes: a references-only archive is no less misleading because the
run that wrote it was cut short. A Linked Design whose archive failed gets no note,
since nothing misleading was left on disk. Notes are written atomically, like the
manifest, so a reader never meets half of one.

**Under incremental runs (M4).** A note is rewritten for its whole folder, so it is
rendered from every Linked Design in scope — those exported this run and those
carried forward unchanged from earlier runs — not from this run's exports alone,
which would silently drop the archives an earlier run wrote. A note from an earlier
run whose folder no longer holds any references-only archive is moved to
`_fusion-exporter\superseded\` rather than left describing archives that have gone.
It is the tool's own file, but it is moved, not deleted, like everything else.

**How references are matched.** Each referenced design is matched to its export by
Fusion item id. If Fusion reported references under ids different from the ones the
traversal saw, every reference would read "not part of this export" — a visible
failure, never a silently wrong path. The fixture's Linked Design confirms the ids
agree.

If Fusion cannot list a design's references at all, the note says so, rather than
implying there were none.

**A note that cannot be written is recorded against the Items it should have
covered**, not only logged. The note's path is checked against the path limit
before writing — the note's filename is longer than most archive names, so it can
exceed the limit in a folder where the archives themselves fit — and any failure is
appended to the detail of every affected Linked Design. The archive is then on disk
without its warning, and the record must say so.

### 7.4 Untranslated Uploads

Copied byte-for-byte into an `original\` Format Folder, using the download path that
is documented to work for non-Fusion data (§3.1). No document is opened, so these are
the cheapest Items in a run. The copy is exact, which is the strongest form of
fidelity available anywhere in this tool.

**Downloads are synchronous.** `DataFile.download` takes an optional event handler;
without one the call returns only once the file is complete. Parallel downloads
would be faster, but would bring asynchronous completion into a loop that Fusion's
threading rules already make fragile (§11.5), for Items that are already the cheapest
in the run.

**Every download is staged, then moved into place.** It lands first in a fresh area
under `_fusion-exporter\staging\` — on the same volume as the output, so the final
move is a single atomic rename. A download interrupted by a crash or a watchdog kill
therefore never leaves a half-written file at its final path, where the next run
would take it for a complete one. Anything left in the staging area by an earlier
run is cleared when a run starts.

**Staging also absorbs a gap in the documentation.** It does not say whether the
path given to `download` names the file to write or the folder to write into
(§14.8). The tool tries a file path first and, if that does not succeed, the staging
area itself as a folder; either way it takes the one file that appeared.

**What counts as a successful download** (tightened after review, 2026-12-05): the
call returned True, did not raise, and exactly one non-empty file appeared. A call
that raised or returned False may have left a partial file behind — a transfer cut
off part-way — so whatever it left is discarded before the second form is tried,
and is never promoted. The return value is untrusted in one direction only here: a
True with no file is still a failure, but a False with a file is not a success. More
than one file, or an empty one, is a failure rather than a guess. When both forms
fail, both reasons are recorded.

**Staging names.** A file is staged under its real name when that fits, and under a
short name otherwise. The staging area can sit deeper than a shallow destination —
an upload at a Fusion Project's root, say — so a path that fits at its destination
may not fit while staged. The real name is preferred because a STEP File records its
own filename in its header (§7.6 stages exports the same way), and staging must not
change what is written.

**Names.** The filename is the upload's name with its own extension. If the name
already ends in that extension it is not doubled, so `bracket.step` is written as
`bracket.step`, not `bracket.step.step`. Collisions follow §8.5, except that two
uploads clash only when stem *and* extension match: `bracket.step` and `bracket.igs`
sit side by side, while `bracket.step` and `Bracket.STEP` are both decorated.

A failed download is recorded **Failed** with its reason and retried on the next run.

### 7.5 Drawings and electronics documents

Skipped, with Outcome **Skipped** and the reason recorded. See §1.1 and §14.

### 7.6 Verification

After each export the tool inspects the filesystem: the expected path exists, is
non-empty, and has the expected extension. The export call's own return value is
treated as advisory only (§3.8). A file that did not appear, or appeared under a
different name than requested, makes that export **Failed** regardless of what the
call returned.

**Exports are staged, like downloads** (corrected after review, 2026-12-05). The
exporter is handed a path in a fresh staging area, the file is found and checked
there, and only then moved to its final path with one atomic rename. An earlier
draft wrote straight to the final path and checked that a file existed there —
which, on any run after the first, would let the *previous* run's file verify an
export that silently wrote nothing, the exact failure §3.8 warns about. Staging also
means an export cut off by a crash never leaves half a file at its final path. When
an attempted export fails, the previous file at the final path is left untouched
(§7.2).

The expected name is not always the requested one: each exporter appends its own
extension when handed a path that does not already end in one it recognises (§14.2).
The tool always passes the full intended path, so the two coincide — but
verification derives the expected name by applying the exporter's rule rather than
assuming they are the same.

---

## 8. The output tree

### 8.1 Shape

Format Folders sit at the **leaf** level: inside each Mirror Folder, beside that
folder's own child Mirror Folders.

```
<Export Target>\
├── _fusion-exporter\                  (§9, §11 — metadata, not a project)
├── Gearbox\                           Fusion Project
│   ├── f3d\
│   │   └── Frame.f3d
│   ├── step\
│   │   └── Frame.step
│   ├── original\
│   │   └── supplier-bracket.step
│   └── Housing\                       Fusion Folder
│       ├── f3d\
│       │   └── Lid.f3d
│       └── step\
│           └── Lid.step
└── Fixtures\                          Fusion Project
    └── ...
```

Rejected alternatives: splitting by format at the Fusion Project level or at the
Export Target root. Both make "give me every STEP File" a single directory copy, but
both split one part's two representations across two trees, and the top-level variant
abandons "a directory per Fusion Project" at the top level, which §1 requires.

### 8.2 Mirror Folder creation

A directory is created only when a file is about to be written into it; parents are
created implicitly as needed. The tree therefore contains **no dead ends** — every
directory leads to files.

A Fusion Folder with nothing exportable beneath it leaves no trace in the tree. It is
not silently forgotten: it appears in the Run Report, which is the authoritative
record of folders that existed in Fusion and produced nothing.

### 8.3 Format Folder names and extensions

`f3d\`, `step\`, `original\` — lowercase, short, no spaces, matching the extensions
and easy to script against.

STEP Files are written with the configured extension, default `.step`.

### 8.4 STEP format settings

**Correction, 2026-12-05.** An earlier draft of this section offered AP214, AP242
and AP203 as configurable, with a tolerance setting. That was wrong: those are
options of Autodesk's *cloud* Model Derivative service, not of the desktop exporter,
and this tool uses the desktop exporter (ADR 0001). The in-app `STEPExportOptions`
object exposes exactly three members — `filename`, `geometry` and `wantTempIds`.
There is **no protocol setting and no tolerance setting**.

**What Fusion actually writes is AP214**, verified by reading the `FILE_SCHEMA`
header of a produced file:

```
FILE_SCHEMA (('AUTOMOTIVE_DESIGN { 1 0 10303 214 3 1 1 }'));
```

The same file carried `STYLED_ITEM` and
`MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION` entities, so colour is
present as AP214 allows. This is the protocol the archive gets, and it happens to be
the one the earlier draft would have chosen anyway — universally readable, with
colour and assembly structure. Nothing is lost by having no choice.

**`wantTempIds`** is the one genuine option, and it is off by default. It embeds
Fusion's internal face and edge identifiers in the STEP file so that outside tools
can refer back to specific entities. That is useful for a round-trip integration and
useless for an archive, so the tool leaves it off and exposes it in configuration.
The exported file was checked to contain no such identifiers, confirming the default.

### 8.5 Filenames

The filename is the Design's name, with:

- characters Windows forbids (`\ / : * ? " < > |`) replaced by `_`
- Windows reserved device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`,
  `LPT1`–`LPT9`) given a distinguishing suffix
- trailing dots and spaces removed

**Collisions.** Sanitising can collapse two distinct Designs onto one name (`A/B` and
`A:B` both become `A_B`), and Fusion distinguishes names that Windows does not
(`Lid` and `lid`). When two Designs in one output folder want the same filename,
**every member of the clash** receives a short suffix derived from its Fusion item
identifier:

```
A_B [a7f3c1].f3d
A_B [4e21b8].f3d
```

Applying it to all members, rather than to the second one encountered, makes the
result independent of traversal order and therefore stable across runs. A numeric
`(2)` suffix was rejected for exactly that reason: which Design received it would
depend on walk order, so a re-run could silently swap two parts.

Non-clashing names are never decorated.

**Fusion Folder and Fusion Project names take the same treatment.** They are as
free as Design names and each becomes a path component, so every segment of a
Mirror Folder's path is sanitised by the rule above. Folder collisions are resolved
the same way: if two Fusion Folders in one parent would produce the same directory
name, **both** receive the id-derived suffix. Merging them silently would mix two
folders' contents into one directory with no record of it having happened.

Four further rules make that hold:

- **Folders are told apart by id, never by name.** Two sibling Fusion Folders can
  share a name exactly. The traversal carries each folder's id alongside its name,
  and everything that decides where a file goes is keyed on the ids; names are kept
  for reports.
- **Every sibling counts, empty ones included.** A Fusion Folder that produces no
  files gets no directory (§8.2), but it still takes part in resolution. Otherwise
  `Housing` would be undecorated today and become `Housing [a7f3c1]` the day its
  empty sibling `housing` gained a Design — moving an existing tree and orphaning
  everything already in it.
- **The tool's own directory names are reserved.** Inside every Mirror Folder the
  Format Folders `f3d`, `step` and `original` already exist, so a Fusion Folder
  named `step` — in any case — would share a directory with the STEP Format Folder
  beside it, mixing a subfolder's contents into an export folder. It is decorated
  even with no sibling to clash with. At the Export Target root, `_fusion-exporter`
  is reserved the same way. Format Folder names are not reserved at the root, which
  holds no Format Folders, so a Fusion Project called `step` is left alone.
- **A decorated name never lands on an existing one.** A Fusion Folder literally
  named `Lid [a7f3c1]` is possible. If a discriminator would produce a name already
  taken, it widens for that clash only. The outcome is independent of the order the
  folders were seen in.

**Extensions are always passed, never omitted.** Measured behaviour (§14.2): an
exporter handed a path ending in an extension it recognises writes exactly that
path; handed anything else, it appends its own default. The archive exporter
recognises `.f3d` only. The STEP exporter recognises both `.step` and `.stp`, and
its default is **`.stp`** — so passing a bare stem would silently produce `.stp`
files regardless of configuration. Passing the full path is therefore the only way
to honour §8.3's configured extension, and an extension neither exporter recognises
is refused when the run is configured rather than discovered in the output.

**Over-long paths.** A path exceeding the Windows limit makes that single Design
**Failed**, with the full intended path in the reason. Names are never truncated: a
truncated filename is a file that cannot be traced back to a part. The limit is
MAX_PATH, 260, which counts the terminating NUL, so the longest usable path is 259
characters.

**The Design-to-filename mapping is always recorded** in the Run Report, for every
Design, whether decorated or not.

---

## 9. Incremental runs

### 9.1 The manifest

A state file at `<Export Target>\_fusion-exporter\manifest.json`, holding, per
Design: its Fusion identifier, its Fusion path, the version number exported, the
Outcome, and the files written with their verification result. It also holds the
in-progress flag that gates auto-resume (§4.1, §10.2).

It lives inside the Export Target because it describes that tree specifically and
must travel with it.

**As built (M4, 2026-12-05).** Each entry holds the Item's whole last result —
outcome, warnings, detail, files — rather than a summary of it. A run that skips an
unchanged Item therefore carries it forward exactly as it was last exported, and the
links-only notes and the Run Report treat it like any other. Alongside the result an
entry keeps the files believed to be on disk for the Item, the export options that
change what an export contains, and, for a Linked Design, its references. The
manifest also holds the current orphans (§9.3) and the links-only notes the last run
wrote (§7.3).

Every path in it is **relative to the Export Target**, so a moved or copied tree is
still described correctly by its own manifest.

The in-progress flag is set and saved before anything else happens, and cleared only
when a run completes. A run that crashed, was killed or stopped early is therefore
still marked in progress. The manifest is saved after every Item exported or
downloaded — it is also the supervisor's heartbeat (§10.3) — and a run killed at any
point resumes by being run again: whatever it finished is up to date by §9.2.

A manifest that is newer than the tool understands, or unreadable, **stops the run
untouched**. Starting afresh in its place would make every file look new and forget
every orphan the target has ever had; the error says to move it aside to do that
deliberately.

### 9.2 The decision to re-export

By default a Design is re-exported only if:

- its current version number differs from the recorded one, **or**
- the recorded Outcome was **Failed** or **Skipped**, **or**
- an option that changes what an export contains differs from the one it was
  exported with (`want_temp_ids`, `force_visibility`), **or**
- an expected output file is missing or fails verification.

**Changed in M4 (2026-12-05), and confirmed as the intended rule: a warned export counts as up to date.** An earlier
draft also re-exported anything not *cleanly* Exported, on the grounds that retrying
a warned export makes it "self-healing once the Design is fixed". But fixing a
Design saves a new version, which the first rule already catches, and re-exporting
the *same* version reproduces the same warnings — they are properties of the Design,
not accidents of the export. Meanwhile a Linked Design is Exported With Warning on
every run by its nature, and so is a mesh-only Design, so the old rule reopened them
on every run for ever and made a cheap second run impossible for any project with
an assembly. Failed and Skipped Items are still retried, since failures can be
transient — with one exception added in M6: an Item that Fusion has died on twice
while exporting the same version is Failed as `stalled`, and is not retried until it
has a new version or a full re-export is requested (§10.3).

**"Files intact"** means every file the last export produced is still there, at a
path this run would write, with the size recorded. The path check is what notices a
Design renamed or moved in Fusion, or a name changed by a new collision (§8.5): the
old files are not where they would be written now, so the Design is exported under
its new name and the old files become orphans (§9.3). The size check notices a file
replaced or truncated by hand.

**A full re-export is resumable.** Requesting one raises a generation number in the
manifest; every entry records the generation it was written in. An entry from an
earlier generation is due for re-export, and one written since is not. A run killed
half-way through a full re-export therefore resumes where it stopped instead of
starting over — which matters once the supervisor restarts Fusion every
`chunk_size` Designs.

The decision for every Item is made in a planning pass before any export: local file
checks and pure logic only, so it is quick, and the run can say at the start how many
Designs will actually be exported and how long that should take.

A second run over an unchanged selection therefore costs only the traversal — minutes
rather than hours (§3.2). `full_reexport` forces everything.

Rejected alternatives: unconditional overwrite every run (pays the full multi-hour
cost each time, and an interrupted run leaves a tree indistinguishable from a
complete one); skipping anything already present (wrong in precisely the case that
matters, since a Design edited yesterday is the one it would skip, and it cannot
distinguish a complete file from a half-written one left by a crash).

### 9.3 Orphans

Files in the Export Target corresponding to Designs that no longer exist in Fusion,
or that have been renamed, are **left in place** and listed in the Run Report as
orphans. The tool never deletes anything (§1.1); the target is therefore an
accumulating superset rather than a strict mirror, and the report is what makes that
visible.

**As built (M4).** Orphans are tracked in the manifest, one per file, so a file
found by two routes is one orphan. A file becomes an orphan in two ways:

- **renamed or moved** — the Item still exists, but under a name or in a place where
  this file is no longer the one it would write;
- **deleted in Fusion** — the Item is gone. Only Items in the Fusion Projects this run
  walked are considered: a project not selected this time has not been deleted,
  merely not looked at.

A Design that reappears — restored in Fusion — reclaims its old paths, and they stop
being orphans. An orphan is remembered from run to run until its file is gone, by
the person's hand or because the tool moved it aside, and then quietly forgotten.
When an export fails, the previous file at the same path is not an orphan: it is the
last good copy, kept on record so that it is reported if the Design is later
deleted.

---

## 10. The supervisor

### 10.1 Why it exists

§3.5 and §3.7.3: a long run is expected to crash, and an indefinitely hung mesh
conversion cannot be detected or interrupted from inside Fusion. Killing the process
is the only available remedy, and nothing inside Fusion can kill Fusion.

### 10.2 Lifecycle

1. Assert keep-awake for the run's duration (§10.4).
2. Launch Fusion.
3. The add-in starts, sees the in-progress flag in the manifest for this target, and
   resumes.
4. The add-in exports up to `chunk_size` Designs, writing progress to the manifest
   after each one, then stops cleanly.
5. The supervisor kills Fusion and returns to step 2, until the manifest shows the
   run complete.

Auto-resume is gated strictly on the in-progress flag. Starting Fusion for ordinary
work must never begin an export.

**As built (M6, 2026-12-05) — the gate is an explicit request, not the flag.** The
in-progress flag alone cannot tell a supervised relaunch from an ordinary start-up
after an interactive run that crashed: both find the flag set, and the second must
not start exporting. So before every launch the supervisor writes a **run request**
beside the configuration (`%APPDATA%\FusionExporter
un-request.json`), holding a
random token. When the add-in loads, it looks for one; finding none — as on every
ordinary start-up — it does nothing. A request is consumed when read, and one older
than 15 minutes is ignored and removed, since whoever wrote it is no longer watching.
The in-progress flag keeps its other job: telling the supervisor whether there is
more to do.

The add-in reports through a **status file** beside the request: starting, running,
chunk done, complete, stopped, blocked, error. While it works it rewrites the status
as a heartbeat, at most every five seconds, including during the walk, which can take
minutes before any export happens. Every status carries the request's token, and the
supervisor ignores any status whose token is not the current launch's: a Fusion being
killed can finish writing its last status after the next launch has begun, and taking
that stale "complete" for the new launch would end supervision with the export
unfinished.

With a request, the add-in waits for Fusion to finish starting and for the configured
Hub to become visible — an add-in loads before sign-in has completed — then runs one
chunk with no dialogs of any kind. In an unattended run a modal dialog is a stall.

**The chunk limit counts documents opened**, and is checked before opening the next
Design, not after the last one. Work that opens no document — an Untranslated Upload —
carries on, rather than costing a whole Fusion restart for one download.

**A Fusion that is not ready is retried, not final** (review, 2026-12-05). If the Hub
does not become visible within five minutes of an unattended start, the add-in
reports `retry`: the round ends and the supervisor relaunches. An earlier draft
reported it as an error, which ended the whole supervision — one slow sign-in on the
twelfth relaunch would have stopped an overnight export that a single retry would
have rescued. The limit on fruitless launches still stops it if it keeps happening.

**Ready means the projects are listed, too** (observed 2026-12-06). Some 24 s into an
unattended start, with startup complete and the Hub visible, the Hub listed none of
its 38 Fusion Projects; the run took every selected one for deleted and ended in an
error. Worse than that error would have been a *partly* loaded list: projects
silently skipped, and the Mirror Folder names of same-named projects decided
without all of them (§8.5). So the add-in also waits until every selected project
is listed — or, if some really are gone, until a non-empty list has stayed the same
for 60 s — within the same five minutes, and the log says how many projects the Hub
listed.

**A killed Fusion is waited for.** After killing Fusion, the supervisor waits until
the main process has actually gone, killing again as it waits, before the next
launch. A Fusion still dying when the launcher runs can take that launch over — the
launcher hands off to the old instance — and no add-in ever sees the new request. A
Fusion that will not exit within two minutes ends the supervision with an error
rather than a second Fusion being launched on top of it.

**Each request says how the previous launch ended**, so an Item in flight when the
watchdog fired is recorded as possibly just slow (§10.3), not only as a crash.

**The supervisor gives up** when three launches in a row record nothing in the
manifest — the add-in not installed, Fusion unable to sign in, anything relaunching
cannot fix — rather than relaunching for ever. Progress is measured by a counter the
manifest raises on every record, so a launch that only marked an Item in flight does
not count as progress. Nor does re-recording what never changes: a Skipped drawing
is recorded only when its entry differs, so a launch that only re-confirmed the
drawings is fruitless too.

### 10.3 The stall watchdog

The manifest's per-Design progress writes are the heartbeat. If no progress is
recorded for `stall_timeout`, the supervisor kills Fusion and relaunches. The Design
in flight at the time is recorded as **Failed** with a stall reason on the next
start, so a single pathological Design cannot cause an infinite restart loop.

**As built (M6).** The heartbeat is the status file (§10.2). Before the add-in starts
on the walk, it has a separate, longer allowance: `startup` covers Fusion starting,
signing in and the Hub appearing, 15 minutes by default.

*Recording the stall as Failed was not enough on its own*: §9.2 retries Failed Items,
so the same Design would hang Fusion on the next run, and the next. So the manifest
records the Item in flight before every export, and a run that starts and finds one
knows Fusion died on it. One death is forgiven — it may have been bad luck, or the
supervisor's own timing — and the Item is tried once more. A second death on the
**same version** records it as Failed with the reason `stalled`, and §9.2 does not
retry a stalled Item until it has a new version or a full re-export is requested. The
run then continues past it. The Design's earlier files, if it had any, are kept on
record and left in place.

**A death records where it happened and what was already written** (observed
2026-12-06). Each format is promoted into place as soon as it is verified (§7.6), so
a Design whose STEP export hangs has a finished Fusion Archive on disk before Fusion
is killed. On the first real Hub, FreeRoaming / nty2's 178 MB archive was in place
when its STEP hung; the give-up record listed no files, so the Run Report did not
mention it and the manifest did not know it — not a tracked file, and never to become
an orphan either. So the Item in flight now records, saved before and after each
format, which format is being exported and every file it has put in place. A
give-up keeps those files on record (if they are still there, and across both
deaths), says so in its reason, and says which export each death happened in —
"each time in the STEP export" points to the STEP conversion hang of §3.7 rather
than a large Design. These saves are heartbeats too. The outcome stays Failed, as
it is when a STEP export fails outright after a good archive (§11.1).

This is tested end to end against a fake Fusion: a Design that hangs Fusion every
time is killed by the watchdog twice, given up on, and the run completes past it; a
later run does not try it again; a new version of it is tried.

**A slow export is not the same as a hang, but looks like one** (review,
2026-12-05). No heartbeat is possible during a single export call, so a very large
assembly whose STEP export takes longer than `stall_timeout` would be killed twice and
given up on for ever, although nothing is wrong with it. So after a round ends in a
stall, the next round's allowance doubles — up to four times `stall_timeout` — and
returns to normal once a round makes progress. A Design that needs fifteen minutes
is killed at ten, then gets twenty and finishes. The price is that a real hang takes
longer to give up on: ten minutes, then twenty. (Measured in M7, the default is now
12 minutes; §5.1.) When an Item is given up after
watchdog kills, its recorded reason says it may simply be very large, and that
raising `stall_timeout_minutes` and requesting a full re-export lets it through.

### 10.4 Keep-awake

The supervisor asserts the standard Windows "do not sleep, do not blank the display"
state for the run.

This addresses a documented hazard: an Autodesk QA engineer reproduced a Fusion
freeze on unlocking a workstation and traced it to the DirectX 9 graphics setting,
with community reports of freezes lasting 30–45 minutes or requiring a force-quit.

**Stated limit:** this prevents timeout-driven sleep, blanking and locking. It cannot
prevent a deliberate lock by the user. The hazard is reduced, not removed, and the
documentation must say so plainly.

*As built (M6):* `SetThreadExecutionState` with the system- and display-required
flags, held for the whole supervision and released on exit, however it exits.

### 10.5 Running the supervisor

```
python -m fusion_exporter.supervisor [--config PATH] [--fusion LAUNCHER] [--check]
```

From the repository root, with ordinary Python — it never imports Fusion's API.
`--check` runs the checks of §12, names the launcher it would start, and launches
nothing. Fusion's launcher is found under `%LOCALAPPDATA%\Autodesk\webdeploy\production\`
unless given with `--fusion`: the `FusionLauncher.exe` with its `FusionLauncher.exe.ini`
beside it (the newest such), which is what Fusion's own shortcut starts. Exit status is
0 when the export completed, 1 when it stopped or gave up, 2 when it could not start.

*`--config` reaches the add-in* (fixed 2026-12-06). The add-in has no command line,
so it can look for a run request in one place only: beside the default
configuration. The supervisor always writes its request and reads the status there,
and the request names the configuration to use, which the add-in then loads — and
clears a one-off full re-export in. An earlier build wrote the request beside
whatever `--config` named: in another folder the add-in never saw it, and the
supervisor gave up after three start-up timeouts; beside the default under another
name, the add-in silently exported the default configuration instead.

*The supervisor's record* (revised in M7). Each supervision writes a pair to
`_fusion-exporter\`, named by when it started and never overwritten:
`supervisor-YYYYMMDD-HHMMSS.txt`, the log a person reads, and `.jsonl`, one JSON
event per line — `start` (the watchdog's settings), `config` (the run's tunable
values), one `round` per launch of Fusion, and `finished`. A round records when
Fusion was launched, how long it took to start the run, how the launch ended, the
stall allowance it was given, whether it had to be killed and how long it took to
exit, and the manifest's record count before and after. Both files are appended as
things happen, so a supervision that is itself killed still leaves its record up to
that point; a line cut short by a crash is skipped when read. An earlier build wrote
one `supervisor-log.txt` at the end, overwriting the last — losing both the history
and, on a crash, everything. Lines from the checks are held until it is known there
is somewhere to write them, so `--check` and a refused start write nothing.

Fusion is started through its launcher and killed by image name — `Fusion360.exe`
and `FusionLauncher.exe` — since the launcher hands over to the main process and the
supervisor never holds its process id. Both names, and the launcher's location, were
confirmed on a real installation. Killing by name is also why the supervisor refuses
to start while Fusion is already running: it would close the user's own session.

Whether Fusion is *alive* is judged by `Fusion360.exe` alone. The launcher was
observed to stay running beside it, and would outlive a crash — which would then be
noticed only by the stall watchdog, minutes later. Both are still killed, and either
one running still blocks the supervisor from starting.

`--check` changes nothing on disk: the Export Target's writability is tested on the
target if it exists, otherwise on its nearest existing parent, without creating it.
Creating it would turn a mistyped path into a real folder just by checking.

---

## 11. Outcomes, failures and reporting

### 11.1 Outcomes

Every Item processed receives exactly one Outcome:

| Outcome | Meaning |
|---|---|
| **Exported** | File(s) written and verified |
| **Exported With Warning** | Written, but something is off: no solid bodies in the STEP File; hidden components omitted; archive is references-only; STEP skipped for a mesh-only Design |
| **Skipped** | Not a Design — Drawing, electronics document |
| **Failed** | With a reason |

The distinction between **Exported** and **Exported With Warning** exists because
several of the platform's failure modes (§3.7, §3.4) produce a "successful" export
that should not be trusted. Counting those as wins would make the report a liar.

### 11.2 Failure policy

Per-Item failures never stop a run; they are recorded and the run continues.

A run stops immediately, stating the reason, on a **systemic** failure — one meaning
nothing further will succeed:

- `systemic_failure_threshold` consecutive failures
- the Export Target becoming unwritable, or the volume filling
- loss of Fusion sign-in

Rejected alternatives: aborting on the first failure (one bad mesh in the third
Fusion Project discards everything after it, after an hour of work); always
continuing (a sign-out at Design 50 of 2000 would produce 1950 further failures
before reporting anything).

**Downloads are watched separately from Designs** (added after review, 2026-12-05).
A run of failed downloads proves that downloads are failing, not that everything
is — the download path's behaviour is still partly unverified (§14.8), so a
deterministic failure affecting every upload is plausible. Counting uploads against
the shared threshold would let one folder of uploaded STEP files stop every Design
export after it. So downloads have their own consecutive-failure count: when it
trips, the remaining uploads are recorded Failed as not attempted, with the reason,
and Designs carry on. A genuinely dead session fails Designs too, and that is what
stops the run.

**Stated limit:** a modal dialog raised by Fusion is not a failure the add-in can
catch — no code is running. §7.2 pre-empts the one predictable case; the rest is
§10.3's business.

### 11.3 The Run Report

Written at the end of each run (and on a stop) to
`<Export Target>\_fusion-exporter\`, named by timestamp, as a **pair**: Markdown for
reading, JSON carrying the same facts for scripting. The JSON is near-free to emit,
since the data is already structured for the manifest.

Contents:

- the run's configuration: Hub, Fusion Projects, Export Target, options, start and
  end times
- every Item with its Outcome and, where applicable, its reason
- the Design-to-filename mapping, for every Design (§8.5)
- the Reference Graph: each Linked Design, its Child Designs, and where each was
  written (§7.3)
- links-only archives, called out explicitly
- Fusion Folders that existed but produced nothing (§8.2)
- orphans (§9.3)
- whether the run used invisible or visible document opens, and why (§13)
- restart and stall events from the supervisor

Reports accumulate; they are never overwritten. The run that actually built most of
the archive remains explicable later. The leading underscore in `_fusion-exporter\`
sorts it above the Fusion Project directories, so the Export Target's top level
reads as "my projects, plus one obviously-not-a-project folder".

A report that can only be read through the tool that wrote it would be useless in the
scenario this archive exists for, which is why Markdown is produced alongside the
JSON.

**As built (M3, 2026-12-05).**

*Files.* `run-YYYYMMDD-HHMMSS.md` and `.json`, from the run's start time — sortable,
and free of the colons Windows forbids. If a pair with that name already exists, a
numeric suffix (`_02`, `_03`) is added rather than overwriting it — an underscore,
because it sorts after the `.` of the first name, so same-second reports still list
in the order they were written. Both are written atomically, on
every exit path including an early stop. A report that cannot be written is logged
and does not fail the run: the exports it describes are already on disk.

*The Markdown*, in order: whether the run completed or why it stopped; a header table
(start, finish and duration, Hub, Fusion Projects, Export Target, document-open mode,
whether downloads were stopped); outcome counts; the Failed Items with reasons; the
Items Exported With Warning, with their warnings; the Reference Graph, giving each
Linked Design's archive, STEP File and links-only note — or why the note is missing —
and where each referenced design ended up; the folders that produced nothing, with
what they contain; the Skipped Items; every Item with the files it produced (the
Design-to-filename mapping); what is not yet reported; measurements; options.

*Readable as plain text.* The Markdown has to read well in Notepad, not only once
rendered, so only characters that act as syntax inside a table cell are escaped, and
ordinary punctuation is left alone. Paths are given relative to the Export Target, so
the report stays correct if the tree is moved, and are set in code spans, where
Windows backslashes stay literal. Enum values appear as words ("no file produced");
the JSON keeps the raw codes.

*Shared folder names.* Two sibling Fusion Folders can share a name (§8.5), so a
location alone may not say which folder is meant. Where it does not, the report adds
the tail of the folder's id.

*A folder is never called empty on a run that did not finish with it* (first real
run, 2026-12-06). Cancelled while still reading 38 Fusion Projects, the first run
reported all 68 folders it had read as producing nothing — nothing had been
planned, so nothing could be found in them. A run stopped while reading now says
how far it got ("68 folders in 23 of 38 Fusion Projects had been read") and does not
judge folders at all; the JSON's `empty_folders` is `null`, with `walk_complete`
false. A run stopped later, or ending its chunk, leaves out every folder that holds
an Item it did not reach, since that folder may yet produce files.

*Unchanged is not the same as not reached* (review, 2026-12-05). A run that stops
early, or ends with its chunk full, still lists every Item it did not reach — carried
forward as last exported, so the notes and the report describe the whole tree — but
only an Item the planning pass found up to date is called unchanged. One that needed
work is reported as **not reached**, with the version it was last exported at, and a
new Item never exported is listed by name, under "Not reached in this run". An earlier
draft called them all unchanged, so a chunk's report read as if the tree were current
while hundreds of Designs waited. A run that ended because its chunk was full says
**Chunk finished**, not Completed.

*What it cannot say yet is stated, not omitted.* Orphans need the manifest (M4) and
supervisor events need the supervisor (M6). Until then the report names both under
"Not yet in this report", and the JSON lists them in `not_yet_tracked`, so an absent
section is never read as "there were none".

*Schema 2 (M7)* adds `samples` and `downloads` to the JSON: one entry per Design
exported and per Upload downloaded, with its time, memory, outcome, position in the
Fusion process's lifetime and environment readings (§5.2). JSON only — a row per
Design in the Markdown would bury the summary, which stays under Measurements.

*The JSON* carries the same facts as data: counts by outcome and by kind, every Item
with its folder ids and relative file paths, the Reference Graph with each reference's
status as a code (`exported`, `not_exported`, `not_reached`, `outside_export`), the
empty folders by id, the options and the measurements. A reference list that could
not be read is `null`, never an empty list.

### 11.4 Progress and cancellation

Progress and Outcomes are written to the manifest and a run log **after every
Design**. This on-disk channel is authoritative: it is also the supervisor's
heartbeat (§10.3), so it is load-bearing rather than cosmetic.

An in-Fusion progress dialog is shown for interactive runs, with its cancel button
explicitly enabled (it is hidden by default), no show-delay (the delay argument has
an unresolved bug that can leave the dialog permanently visible), and the
cancellation flag checked between Designs.

Under the supervisor the dialog is **off by default**. A reported, unresolved issue
has the progress dialog wedging after the first file when combined with asynchronous
cloud operations — which is all this loop does — so the one component with a known
wedging bug is kept out of the long unattended run, where the supervisor is the thing
watching anyway.

Cancellation is honoured from either the dialog's button or a stop flag the
supervisor can set, and always takes effect **at a Design boundary**, never
mid-export, so the manifest never describes a half-written file.

**As built (M5).**

*The dialog.* Fusion's progress dialog, with its cancel button switched on (it is
hidden by default) and labelled "Stop after this Item", shown with a delay of 0. While
the Fusion Projects are being read the amount of work is unknown, so the dialog shows
which folder is being read; once every Item is planned it counts the Items that need
work. A percent sign in a Design's name is shown as a full-width sign, since the
dialog reads `%v`, `%m` and `%p` as placeholders. A progress display that fails never
stops an export.

*Cancelling while reading.* A cancellation can also land while the projects are still
being read. Nothing is exported then, and — importantly — nothing is taken for
deleted: an incomplete walk proves nothing about which Items still exist, so orphan
detection (§9.3) is skipped for that run.

*The stop flag.* A file named `STOP` in `_fusion-exporter\` asks a running export to
stop at the next Item boundary, for the supervisor and for anyone running without the
dialog. It is a request, honoured once: the run that honours it removes it, and a
stale one found when a run starts is removed rather than stopping that run.

*A cancelled run is a stopped run.* It keeps the in-progress flag, writes its report,
and resumes where it stopped when it is run again.

### 11.5 Handing control back to Fusion

Fusion is single-threaded for API work, so a run holds the application for its whole
duration unless it explicitly yields. Autodesk documents a call for this and warns,
on the same page, that using it "in a long term loop… will likely result in Fusion
crashing at some point". The recommended alternative — a worker thread raising
events — is ruled out by the same page forbidding Fusion API calls from worker
threads, and every step of this loop is a Fusion API call. There is no supported
pattern for the loop this tool needs.

The tool therefore yields, because the alternative is an application that looks hung
for hours, and yields as rarely as the work allows: **once per Fusion Folder while
walking, and once per Design while exporting**, never inside a tighter loop. On a
large project the walk is the longer freeze, which is why it yields too.

Two things make this defensible rather than reckless. It is **switchable**, since it
is the one call Autodesk predicts will eventually crash — and off means never called,
not called and ignored. And the supervisor's restart cycle (§10) is what makes an
eventual crash survivable: this is the same risk chunking already exists to contain.

The number of yields a run made is recorded in the Run Report, so the run's exposure
to that documented risk is visible rather than invisible.

---

## 12. Preflight

A run **refuses to start** if:

- Fusion is not signed in
- the Export Target does not exist or is not writable
- free space on the target volume is clearly insufficient for the queue
- the configuration is incomplete

A run **warns and proceeds** if:

- the graphics driver setting is DirectX 9 (§10.4)
- a screen-saver or lock timeout is active (§10.4's limit)
- the account's personal-use licence limits would be exceeded by the selection —
  which the API exposes, and which would otherwise cause failures that nothing in the
  export loop could explain

**As built (M6).** The rules are pure (`core/preflight.py`); the facts come from
whoever can see them.

*The supervisor, before launching anything,* blocks on: an unusable configuration;
an Export Target it cannot write to; less than 1 GB free; and **Fusion already
running** — not in the original list, but the supervisor kills Fusion by name, and
would close the user's own session. It warns when a screen saver locks the session,
read from the registry.

*The run itself, once it knows the work,* estimates the space the Designs it is about
to export will need — the median size of a Design's exports as the manifest records
them, or 20 MB each with no history — and stops before exporting anything if that
clearly exceeds the free space, warning when it is within a factor of two. This is
where "clearly insufficient for the queue" can actually be judged: the queue is not
known until the projects have been read.

*Signed in* is checked indirectly: an unattended start waits for the configured Hub
to become visible, and reports "is Fusion signed in?" if it never does.

*Personal-use limits* are read when the API offers them, and logged as a warning; the
API reports that limits exist, not how close a selection comes to them.

*DirectX 9 is not checked, and says so.* The setting lives in a Fusion preferences file
whose location and format are undocumented, so every check run ends with a reminder
rather than a guess.

---

## 13. Document visibility

Documents are opened **invisibly**, verified per run.

Opening invisibly should avoid the focus-stealing that makes existing third-party
exporters unusable to work alongside ("each time it opens one, Fusion makes itself
the active window"), and plausibly runs faster and leaner since nothing is rendered.

Invisible export is **confirmed working** (§14.1). It is nonetheless verified once
per run, because the failure mode would be the worst available: not a crash, but
empty or short files across an entire archive, given that the export call's return
value cannot be trusted (§3.8).

At the start of every run the tool exports one Design **both** invisibly and visibly
and compares the results. If they match, the run proceeds invisibly; if they do not,
it falls back to visible opens for the whole run and records that choice in the Run
Report. The cost is one extra export per run — seconds.

**What the comparison may and may not look at.** Not bytes: both formats embed
per-export identifiers, so two correct exports are never byte-identical. Not the
Fusion Archive's size either — measurement showed an invisible archive is reliably
**smaller**, by 24% on the design tested, and the whole difference is viewport
artefacts: the OGS graphics cache and the browser's model-tree state, which an
invisible document has no reason to build. Its geometry and design-data streams
matched the visible archive's to the byte in length (§14.1).

So the comparison is: both files exist and are non-empty, and the STEP File's
geometric entity counts are equal. The entity counts are the part that carries
meaning — a file of plausible size containing no solid bodies is exactly the failure
§3.7.2 describes. Comparing archive sizes would make every run fall back to visible
opens and leave the invisible path dead code.

---

## 14. Assumptions, settled and open

The two prerequisites are now **answered by measurement** (§14.1, §14.2). The rest
remain unconfirmed by any primary source; each has a test that would settle it.

Probes live in [`spikes/`](./spikes/README.md). They share no code with the tool.

### 14.1 ANSWERED — export works on an invisibly-opened document

Measured on 2026-12-05 with
[`spikes/invisible_export_probe`](./spikes/invisible_export_probe), on a real cloud
design with one solid body.

**STEP: identical.** Both exports reported success and produced equal entity counts
— 1 `MANIFOLD_SOLID_BREP`, 39 `ADVANCED_FACE`, 1786 `CARTESIAN_POINT` — with the two
files two bytes apart in size.

**Fusion Archive: 24% smaller when invisible** (254,590 vs 336,610 bytes), which
looks alarming and is not. A Fusion Archive is a zip container; both held the same 28
entries, and comparing them category by category placed the entire difference in
viewport artefacts:

| Stream | Visible | Invisible |
|---|---|---|
| BREP geometry blobs | 268,365 + 426,815 B | **same lengths** |
| Design data and history | 314,251 + 73,712 B | **same lengths** |
| Appearances | 14,434 B | 14,389 B |
| OGS graphics cache | 188,684 + 290,893 B | 8,236 + 265,310 B |
| Browser model-tree state | 4,740 + 5,106 B | 370 + 1,230 B |

OGS is Autodesk's graphics system; neither it nor the browser tree has anything to
cache for a document that was never drawn. Every geometry and design-data stream
matched in length, differing only in CRC — the signature of an embedded per-export
identifier rather than of different content.

**Consequences:** documents are opened invisibly (§13); the per-run comparison must
**not** compare archive sizes, or every run would fall back to visible opens.

**Confirmed functionally.** Structural evidence left two residuals — equal stream
lengths with differing CRCs is not proof, and the appearance streams differed by 45
bytes, outside the viewport categories and so unexplained. Both are now closed by
[`spikes/archive_content_probe`](./spikes/archive_content_probe), which imported both
archives and compared what Fusion reconstructed:

| Measure | Visible | Invisible |
|---|---|---|
| Components / occurrences | 1 / 0 | 1 / 0 |
| Bodies / solid bodies | 4 / 4 | 4 / 4 |
| Timeline features | 39 | 39 |
| Volume | 42.982473 cm³ | 42.982473 cm³ |
| Surface area | 160.041594 cm² | 160.041594 cm² |
| Appearances | `ABS (White)` | `ABS (White)` |

Identical throughout, appearance names included, so the 45-byte difference was an
embedded identifier and not lost material.

**The sample's limit, stated rather than glossed:** the design was a single
component with four bodies and one appearance. It did not exercise an assembly, an
occurrence tree, or a multi-material model. M2's fixture project contains a Linked
Design with children and several appearances, so re-running this probe against the
fixture is a cheap re-confirmation at the point where it would matter most. §13 keeps
its per-run check regardless, for the same reason.

### 14.2 ANSWERED — each exporter appends its own extension, conditionally

Measured on 2026-12-05 with
[`spikes/archive_extension_probe`](./spikes/archive_extension_probe). The suspicion
from third-party rename fix-ups was right in substance but wrong in shape: the
exporters do not append unconditionally.

| Requested | Written |
|---|---|
| `probe-archive.f3d` | `probe-archive.f3d` |
| `probe-archive.f3z` | `probe-archive.f3z.f3d` |
| `probe-archive-noext` | `probe-archive-noext.f3d` |
| `probe-step.step` | `probe-step.step` |
| `probe-step.stp` | `probe-step.stp` |
| `probe-step-noext` | `probe-step-noext.stp` |

The rule: a path already ending in an extension the exporter recognises is used
verbatim; anything else gets the exporter's default appended. The archive exporter
recognises `.f3d` only — naming an `.f3z` does not persuade it to write one, which
independently confirms §3.4. The STEP exporter recognises `.step` and `.stp`, and its
default is **`.stp`**.

**Consequences:** always pass the full intended path, since that is the only way to
choose between `.step` and `.stp` (§8.5); derive the expected filename by applying
this rule rather than assuming it equals the requested one (§7.6); refuse a
configured extension neither exporter recognises, which would otherwise yield
`Lid.stepnc.stp`.

All six rows are encoded as unit tests, so a future Fusion that changes this
behaviour makes the probe and the tests disagree in the same place.

**Incidental:** across all six exports the return value agreed with the filesystem.
That is one sample and no refutation of §3.8, so verification still ignores it.

### 14.3 Do enterprise Hubs appear in the Hub list?

The API documents personal and team Hub types and is silent on enterprise Hubs. Test
against a real enterprise account. If they are invisible, §6.1's dialog needs to say
so rather than appear to offer a complete list.

`spikes/environment_probe` lists every Hub the API returns, with its type and
project count, for comparison with the Data Panel.

*Probed 2026-12-06, Fusion 2707.1.23.* The API's `HubTypes` enumeration has exactly
two members, `PersonalHubType` (0) and `TeamHubType` (1); there is no enterprise
type at all. The account probed returned one Team Hub with 38 Fusion Projects, and
`hubType` read without error. The Data Panel on the same account lists that Hub and
no other, so the API hid nothing there. Still open: whether an enterprise Hub, where one
exists, is returned under one of those two types or not returned at all. The probe
cannot answer that on an account without one.

### 14.4 Does a linked Manufacture machine degrade the archive?

Autodesk documents that a linked Manufacture machine forces `.f3z` in the UI, exactly
as linked components do, but nothing states whether the API's `.f3d` output is
degraded in that case. If it is, §7.3's detection must cover it, and the pre-open
reference flags may not be sufficient to detect it.

### 14.5 Does the progress dialog survive this loop?

§11.4 already assumes it may not, and defaults it off under the supervisor. Worth
measuring so the interactive default can be confirmed rather than hoped for.

### 14.6 Lesser unknowns, recorded for completeness

No in-app API rate limit or quota is documented — which is not the same as there
being none. Whether Fusion throttles work while minimised, whether sign-in tokens
expire during a multi-hour run, and how Fusion behaves on an RDP disconnect are all
unconfirmed. None changes the design; all are candidates for the Run Report to
capture if they manifest.

*Captured as of M7.* After every Design the add-in records whether Fusion's window
was minimised, whether `currentUser` is set, `isOffLine`, and whether the session is
remote; the tuning report (§5.2) compares export times minimised and not, reports
the first reading signed out, and searches failure text for signs of rate limiting.
Each is reported as observed, not observed, or **not measured** — a reading that
could not be taken is never counted as a clean one. They are recorded, not acted on:
nothing yet shows the readings are reliable enough to stop a run on.

*First readings, 2026-12-06* (one supervised run, 2.4 hours, 384 Designs measured):
not signed out, not offline and not remote at any reading; no failure text mentions
rate limiting. Throttling while minimised is *not comparable* — Fusion was never
minimised — so it stays unknown, as do a token expiring over a longer run and an RDP
disconnect.

### 14.7 Can the inspection checks see what they need to?

Two questions §7.2 rests on, both settled by the fixture project rather than by
any source found so far:

- **Are T-Spline bodies visible to the API in a direct-modelling Design?** The
  inspection counts `Component.tSplineBodies`. Autodesk's own sample notes that Form
  features, which contain T-Spline bodies, are timeline features — so whether that
  collection still reports anything once the timeline is switched off is exactly
  what is in doubt, and exactly the case that raises the blocking dialog. If it
  reports nothing there, the check is silently ineffective and the watchdog becomes
  the only defence. The fixture's T-Spline Design, with the timeline off, answers it:
  it must come out **Failed** with the T-Spline reason, not stall.
- **Does STEP export omit hidden *bodies*, as it does hidden components?** The
  official article covers components. Bodies switched off inside a visible component
  are not mentioned, and the inspection does not check for them. If they are omitted
  too, §7.2 needs a fourth condition. A fixture Design with one body switched off,
  exported and compared against its own entity count, answers it.

### 14.8 What does `DataFile.download` do with its path?

The reference gives the signature as `download(path, handler)` and does not say
whether `path` is the file to create or the folder to create it in. §7.4 is built not
to care — it tries both, in a staging area, and takes the one file that appears — so
this is no longer a correctness question. It is worth settling anyway, because the
fallback costs a second network round-trip for every upload if the first form is the
wrong one. Running the fixture's Untranslated Upload settles it: if every upload
needs the fallback, swap the order; if none does, delete it.

*Recorded as of M7.* Which form worked is counted per run in the Run Report's
measurements (`download_forms`) and shown in the upload's log line, and the tuning
report (§5.2) states the verdict across a whole export. An earlier build discarded
the answer the moment a download succeeded, so a real run could not have settled it.

A related unknown, not settled by any primary source: one community report says
`.f2d` Drawings cannot be downloaded but `.f3d` files can, which contradicts the
documentation's statement that Fusion designs fail. Neither affects this tool, which
downloads neither, but the report is a reason not to over-trust the documented split
between Fusion and non-Fusion data.

### 14.9 ANSWERED — a custom event fired from the dialog runs after the command ends

§4.2 depends on it. The dialog's OK handler fires a custom event and returns, and the
export runs in that event's handler, on the understanding that Fusion delivers a
custom event only once the current command has terminated — so that closing
documents, which every export does, is allowed. This is the documented pattern for
deferring work, but nothing here has verified the ordering. If the event were
delivered while the command is still active, every document close would fail. The
first run of the add-in settles it: an export that completes and leaves no documents
open answers it.

*First real export, 2026-12-06* (Fusion 2707.1.23, one project, one Design): the run
started from the dialog's custom event, opened the Design invisibly, and wrote both
files, verified on disk — a 28-entry Fusion Archive and a complete AP214 STEP File
whose header carries its real name. Half of the question is therefore answered:
the deferred run works. The other half — whether the close succeeded — the run
could not say, because a failed close was swallowed, and an invisibly-opened
document has no tab to see. Every run now counts the documents it could not close
(`documents_not_closed` in the report's measurements, and a log line for each), so
the next run answers it; 0 means the ordering assumption holds.

*Answered, 2026-12-06.* The next run — the same Design, re-exported on a one-off
full re-export request — reported `documents_not_closed` 0: the document opened and
closed inside the custom event's handler, with no command active. §4.2's pattern
holds on Fusion 2707.1.23. The same run confirmed that the dialog's "Re-export
everything" reaches the run and is not saved: the log names the reason "full
reexport", and the saved configuration still reads false afterwards. Its export
took 4.0 s, against 6.4 s for the first open of that Design.

More generally, the add-in's dialog is the one part of the tool with no automated
test at all. Its validation, the run it starts and the progress display it drives are
tested elsewhere; the wiring between them — command inputs, the folder picker, the
custom event — is tested only by using it.

### 14.10 What the supervisor assumes about Fusion

Settled on a real installation, 2026-12-05: the process names `Fusion360.exe` and
`FusionLauncher.exe`, and the launcher's location under
`%LOCALAPPDATA%\Autodesk\webdeploy\production\`. The launcher stays running beside
the main process, which is why both are killed.

Corrected 2026-12-06: the *newest* `FusionLauncher.exe` there is not necessarily the
right one. After an update, the version folder (beside `Fusion360.exe`) held a newer
launcher with no `.ini`; started, it only showed "Configuration file …
FusionLauncher.exe.ini is missing or incomplete", and every supervised launch died.
The shortcut's launcher sits in a folder of its own, beside the `.ini` that names the
current `Fusion360.exe`. The supervisor now takes the launcher that has its `.ini`.

Settled by `spikes/environment_probe`, 2026-12-06, on Fusion 2707.1.23:
`Application.isStartupComplete` exists, and reads True once Fusion is up. The
unattended start's primary readiness check therefore works as designed; the
fallback for its absence stays, for other Fusion versions. The probe also confirmed
that the readings the M7 instrumentation takes are sane on a signed-in, online
Fusion: `currentUser` is set and `isOffLine` is False.

*Both settled by the first supervised run, 2026-12-06* (six launches, Fusion
2707.1.23): every launch's add-in received its request, so the custom event fires
during start-up; and Fusion was killed five times — twice by the watchdog with a
Design open mid-export — and each following launch started its run 25 s later with
no prompt in the way. The questions as they stood:

- **Does killing Fusion leave a prompt on the next start?** Fusion may offer to
  recover documents after an unclean exit. Every document the exporter opens is
  closed before a chunk ends, so there should be nothing to recover — but if a modal
  prompt appears anyway, the next launch stalls until the start-up timeout, every
  time. The supervisor would then give up after three launches, and say so.
- **Does the add-in's custom event fire during start-up?** The unattended start is
  deferred through one, like the dialog's run (§14.9). If it never fires at start-up,
  the supervisor sees a start-up timeout on every launch and gives up with a message
  naming the add-in.

---

## 15. Future extensions

Named, so that their absence is a decision rather than an omission.

- **Drawings to PDF.** A `pdf\` Format Folder, one file per Drawing. Requires opening
  each Drawing (the slow path) and rests on an API documented only as Preview, so it
  needs verification before it is specified.
- **Real `.f3z` for Linked Designs**, via the cloud download endpoint, which is the
  only route that produces a self-contained archive (§3.4). Cost: an application
  registration, a client secret, interactive three-legged sign-in, and a second
  complete data path to maintain for a minority of files.
- **Unattended server-side operation**, via the supported cloud automation API. A
  different tool from this one: billed per processing hour, capped at one hour per
  work item, and likely a different language binding.

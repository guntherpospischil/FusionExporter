# Fusion Exporter — Development Plan

Status: **M0–M7 done.** M0–M6 built against a fake Fusion; M7 exported a whole real
Hub unattended and replaced §5.1's defaults with measured values (see
[docs/m7-trial.md](./docs/m7-trial.md))
Date: 2026-12-05, updated 2026-12-06

How [SPEC.md](./SPEC.md) gets built. Section references throughout point at the spec.

---

## 1. How to read this plan

Eight milestones, **M0** to **M7**. Each one ends in something that can be run and
judged, and each has an **exit criterion** that is a demonstration rather than an
opinion — a run that produced a particular result, not "the code is done".

The order is driven by **risk, not by layering**. The platform is the dangerous part
of this project, not the logic: §3 lists eleven verified constraints, two prerequisite
unknowns (§14.1, §14.2) and six lesser ones (§14.6). So the earliest milestones
deliberately attack the parts most likely to invalidate the design, and the pleasant
work — dialogs, configuration, reporting — comes later, when it is known to be worth
building.

**Sizes are relative, not dates.** `S` is a sitting, `M` is a few, `L` is the biggest
thing here. I have no information about available time, so converting these into a
calendar is yours to do.

### 1.1 The one hard sequencing rule

M0 settles whether output paths must be built with or without their extension
(§14.2), and whether documents can be opened invisibly at all (§14.1). Both answers
are used by nearly every later milestone. **Nothing after M1 should be built on a
guess about either.**

---

## 2. Shape of the codebase

One architectural requirement, which exists because of a platform constraint rather
than taste.

**There is no headless Fusion (§3.3).** Nothing that touches the Fusion API can run in
CI, on a build server, or in a test loop faster than Fusion's own start-up. If the
logic and the API calls are interleaved, then *nothing* in this project is testable
without a human, a licence and a GUI — and the parts most likely to be subtly wrong
are precisely the decidable ones.

So the code is split at a seam, and the seam is load-bearing:

**Pure side — no Fusion imports, fully unit-testable outside Fusion:**

- filename sanitising, reserved-name handling, collision resolution (§8.5)
- output path construction for the whole tree (§8.1)
- Item classification from an extension plus reference flags (§7.1)
- the incremental re-export decision (§9.2)
- manifest read, write and migration (§9.1)
- Run Report rendering, both formats (§11.3)
- systemic-failure detection (§11.2)
- preflight evaluation, given facts about the machine (§12)

**Fusion side — thin, dumb, and as small as it can be made:**

- Hub, Fusion Project and Fusion Folder traversal
- document open and close
- export calls and their verification
- pre-export inspection of a Design (§7.2)
- the dialog and the progress dialog

The Fusion side should contain no decisions worth testing. Every branch worth
arguing about belongs on the pure side. Practically: the traversal yields plain
records describing Items, and the pure side decides what to do with them.

This is the difference between a project with a test suite and a project tested by
exporting a hub and looking at it.

---

## 3. The fixture project

M2 onward needs a Fusion Project built specifically to be nasty. This is a real task
with real effort, not a footnote, and it is the only way to exercise §7.2, §7.3,
§8.5 and §11.1 deliberately rather than by waiting to be surprised.

It must contain, at minimum:

| Fixture | Exercises |
|---|---|
| A Linked Design with two Child Designs in a different Fusion Folder | §7.3, §6.2, Reference Graph |
| A Design with hidden components | §3.7.1, §7.2 |
| A mesh-only Design | §3.7.2, §7.2 — must get an archive and no STEP, with a warning |
| A T-Spline Design with the timeline disabled | §3.7.3, §7.2 — the stall case; also settles §14.7 |
| A Design with one body switched off inside a visible component | §14.7 — are hidden bodies omitted? |
| Two Designs whose names differ only by case | §8.5 collisions |
| Two Designs whose names collide after sanitising (`A/B`, `A:B`) | §8.5 collisions |
| A Design named `CON` or `NUL` | §8.5 reserved names |
| Two sibling Fusion Folders differing only by case | §8.5 folder collisions |
| A Fusion Folder named `step` beside designs | §8.5 reserved Format Folder names |
| Deeply nested Fusion Folders with a long Design name | §8.5 over-long paths |
| A Fusion Folder containing only a Drawing | §8.2 folders that produce nothing |
| An Untranslated Upload (`.step`, `.sldprt`) | §7.4 passthrough |
| An electronics document, if the licence allows | §7.5 skip |
| An empty Fusion Folder | §8.2 |

Build it once, keep it, and treat it as part of the project.

---

## 4. Milestones

### M0 — Settle the prerequisites · `S`

**Goal:** stop guessing about the two unknowns that change the design.

- Run both probes in [`spikes/`](./spikes/README.md) against a real design.
- Record the answers in SPEC §14.1 and §14.2, and strike or rewrite whatever they
  invalidate — in particular §13 (visibility) and §8.5 plus §7.6 (path handling).
- Note whether either probe showed the export call's return value disagreeing with
  the filesystem, which is the first direct evidence for §3.8.
- Build the fixture project (§3 above). It is needed from M2 but takes wall-clock
  time, so start it here.

**Exit:** SPEC §14.1 and §14.2 contain answers rather than questions, and the
fixture project exists in Fusion.

**Progress:** both prerequisites are answered and closed (SPEC §14.1, §14.2).
Invisible export works, confirmed structurally and then functionally. The exporters
append their own extension only when handed a path they do not recognise, which sent
the path rule the opposite way from the probe's first printed verdict; it is now
encoded in `paths.py` with the probe's six observations as tests.

Two corrections came out of M0 beyond its own questions: SPEC §8.4 had attributed
Model Derivative's cloud STEP options to the desktop exporter, which exposes no
protocol or tolerance setting at all (AP214 is simply what Fusion writes, verified
from a file header), and SPEC §8.5 was silent on Fusion Folder names.

Still to do in M0: the fixture project.

**Risk retired:** the two prerequisites — the top two entries in §5's register.

---

### M1 — Walking skeleton · `M`

**Goal:** one real Fusion Project exported end-to-end, by the shortest path that
touches every dangerous platform behaviour.

Deliberately omitted here: dialog, configuration file, manifest, supervisor,
reporting, collision handling, inspection. Hardcode the project and the target.

- The seam from §2: traversal yielding plain Item records, pure path construction.
- Traverse one Fusion Project; classify Items; skip non-Designs.
- Open each Design, export both formats, verify on disk (§7.6), close without
  saving (§3.9).
- Write the leaf-level tree (§8.1, §8.2).
- **Instrument from the first run:** seconds per Design, peak memory, and whether
  per-Design time climbs across the run.

**Exit:** a real Fusion Project of at least 50 Designs exported, with the tree
correct by inspection, plus a recorded measurement of per-Design time and memory
growth.

**Progress:** built, not yet run. `fusion_exporter/core/` is the pure side and
`fusion_exporter/fusion/` the Fusion-facing side (traversal, documents, exporting,
instrumentation, runner), with `M1_walking_skeleton/` as the entry Script. 112 tests
under `tests/`, run with `python -m unittest discover -s tests -t .` from the repo
root; no dependencies, any Python 3.9+, Fusion's own interpreter included.

A read-back review of the Fusion side found four defects, all fixed: an exception
from the document open aborted the whole run instead of failing one Item
(contradicting SPEC §11.2); an Untranslated Upload was recorded as an unknown kind
when it is merely unimplemented; the memory figure was working set where the
published figures it must be compared against are private bytes; and the memory call
lacked ctypes argument types, so it failed silently and reported "unavailable".

Three tests guard the seam rather than merely documenting it: one fails if anything
in `core/` imports `adsk`, one fails if nothing in `fusion/` does (a seam in the
wrong place is as bad as no seam), and one parses every Fusion-side module and
script, since none of them can be imported outside Fusion.

Collision resolution was picked up here rather than in M2: the pure side already had
it, tested, and leaving it out would mean knowingly writing one Design over another.

The UI yield (SPEC §11.5) was added here rather than left to M5: without it Fusion
appears hung for the whole run, including the traversal, which on a large project is
the longer freeze. It yields once per Fusion Folder and once per Design, is
switchable, and counts itself so a run can report its exposure to the crash risk
Autodesk documents.

**Remaining before the exit criterion:** run it against a real Fusion Project of 50+
Designs and record the figures it prints.

**Risk retired:** the big platform assumptions — §3.1 (opening is required), §3.2
(how slow it really is), §3.5 (how fast memory and time degrade). These measurements
are also what the §5.1 defaults are supposed to be derived from, and right now those
four numbers are reasoned guesses. M1 turns them into observations.

---

### M2 — Correct output · `L`

**Goal:** everything the spec says about *what ends up on disk* and *what each Item's
Outcome is*, proven against the fixture project.

- Filenames: sanitising, reserved names, trailing characters (§8.5).
- Collisions: the stable id-derived suffix on every member of a clash; confirm the
  result is independent of traversal order by exporting the fixture twice.
- ~~Folder collisions (SPEC section 8.5).~~ **Built**: `core/folders.py` decides
  every Mirror Folder's name from the whole tree, keyed on folder ids, with the
  Format Folder names and `_fusion-exporter` reserved. The traversal now carries
  ids and the runner places files through the plan. Unit-tested; still needs a
  fixture pair (`Housing`/`housing`, and a Fusion Folder named `step`) to prove it
  in Fusion.
- Over-long paths fail individually with the intended path in the reason.
- ~~Pre-export inspection (§7.2).~~ **Built**: `core/inspection.py` decides,
  `fusion/facts.py` gathers, and outcome composition moved from the runner into
  `core/verdict.py` so the precedence rules are tested rather than hoped for.
  Unverified until the fixture runs: whether T-Spline bodies are detectable at all in
  a direct-modelling Design (SPEC §14.7) — the check is only as good as that.
- ~~Linked Designs: archive written, warning Outcome, note file in the Format Folder
  (§7.3).~~ **Built**: `core/linknotes.py` renders one note per folder at the end of
  the run, from the run's results, naming each archive's STEP and where every
  referenced design ended up. The runner now has a single exit path, so a run that
  stops early still writes its notes. Matching references by item id is unverified
  until the fixture's Linked Design runs; a mismatch shows up as every reference
  reading "not part of this export", never as a wrong path.
- ~~Untranslated Upload passthrough to `original\` (§7.4).~~ **Built**: synchronous
  `DataFile.download` into a staging area, then one atomic move into place, so an
  interrupted download never sits at its final path. Built to work whichever way
  Fusion reads the download path, since the documentation does not say (SPEC
  §14.8); the fake-DataFile tests cover both readings. The fixture's upload settles
  which one is real, after which the fallback can go.
- The four Outcomes (§11.1) and the failure policy (§11.2), including systemic-failure
  detection.

**Exit:** the fixture project exports with every Outcome in the table correct, and
the T-Spline fixture produces a recorded failure instead of a hung Fusion.

**Risk retired:** the stall case in §3.7.3 — if the pre-check doesn't prevent it,
every later milestone inherits a run-killer.

---

**Review, 2026-12-05.** A high-effort review of the M2 code found nine issues, all
fixed: a failed download could promote its partial file; a refused or skipped STEP
left the previous run's STEP looking current; failing uploads could stop every Design
export; a long name could exceed the limit only while staged; exports wrote straight
to their final path, so a previous run's file could verify a silent failure; the
path limit was off by one; an invalid escape would stop the package importing on a
future Python; an unwritable links-only note was only logged; and a failed download
kept only its second error. The common thread was that every test ran once against
an empty target. Tests now cover second runs against a populated one, including the
exact silent-failure-over-a-stale-file case.

### M3 — Reporting · `M`

**Goal:** a run explains itself.

- Markdown and JSON pair, timestamped, in `_fusion-exporter\` (§11.3).
- Design-to-filename mapping for every Design.
- Reference Graph: each Linked Design, its Child Designs, where each was written.
- Links-only archives called out; Fusion Folders that produced nothing; orphans
  deferred to M4, since they need the manifest.

**Exit:** the report of an M2 fixture run is accurate in every row, and legible to
someone who has not read the spec.

**Progress:** built, not yet run in Fusion. `core/report.py` renders the pair from a
`RunRecord` the runner assembles at the end of every run, including an early stop.
To tell which folders produced nothing, results now carry their folder ids, since
names can repeat; the report adds an id tail wherever a shared name would otherwise
be ambiguous. Child status in the Reference Graph is now data
(`linknotes.child_status`), shared by the note's wording and the JSON. Orphans and
supervisor events are stated as not yet reported rather than left out.

Rendering the sample report and reading it raw turned up two problems that the
assertions alone had passed. Escaping every punctuation character was valid but made
the file unreadable in a text editor, so escaping was narrowed to characters that act
as syntax inside a table cell. And a shared folder name left the reader unable to
tell which folder was meant.

Placed before the manifest on purpose: the report is how every later milestone is
inspected. Building it now makes M4 to M7 observable rather than guesswork.

---

### M4 — State and resumption · `M`

**Goal:** a second run is cheap, and an interrupted run is not lost.

- The manifest (§9.1): identifier, path, version exported, Outcome, files written
  and their verification result, plus the in-progress flag.
- The incremental decision (§9.2) and the `full_reexport` override.
- Orphan detection and reporting (§9.3) — never deletion.
- Links-only notes under incremental runs. In M2 every run exports everything, so
  each note is rendered from a complete set of results. Once unchanged Designs are
  skipped, a note must be rendered from the manifest's state, not just from what
  this run happened to touch, or it will forget archives exported on earlier runs.
  Decided in M4: a note whose folder no longer holds any references-only archive
  is moved to the superseded area, not deleted and not left in place.
- Resume: a run killed mid-way continues without re-exporting completed Designs.

**Exit:** a second run over an unchanged fixture project costs only the traversal;
a run killed at the halfway point and restarted produces the same final tree as an
uninterrupted one.

**Progress:** built, and the exit criterion met against a fake Fusion; not yet run
in the real one. The manifest now carries each Item's whole last result, with paths
relative to the Export Target; the runner plans every Item before exporting any,
carries unchanged ones forward, records and saves after each export, finds orphans,
renders notes from the whole state and retires notes no longer needed.

The exit criterion is tested, not argued. `tests/fakefusion.py` fakes the *shape* of
the Fusion API — just the objects and properties the Fusion-side modules touch —
with an exporter that writes real files naming the Design and version. The real
runner then runs against a real folder: a second run over the unchanged project
opens no documents and downloads nothing; a run killed on its third export call and
started again reopens only what it had not finished and ends with a tree identical,
byte for byte, to an uninterrupted run. This is the first time the runner itself has
been tested at all.

Decided along the way, and recorded in SPEC §9.2: a warned export of an unchanged
version counts as up to date. The spec's earlier rule would have reopened every
assembly on every run, making this exit criterion unreachable for any project with
one. Also decided, the question left open above: a note whose folder no longer holds
any references-only archive is moved to the superseded area. The end-to-end tests
also caught that same-second report names sorted in the wrong order.

**Risk retired:** correctness of the incremental rule. The failure mode here is
silent — an archive that quietly stops tracking changes — so the exit criterion is a
comparison of trees, not an inspection of behaviour.

---

### M5 — Configuration and the dialog · `M`

**Goal:** a run can be defined and started by someone who has not read the spec.

- The configuration file as the single definition of a run (§5).
- The dialog as its editor: Hub list, Fusion Project multi-select with "select all",
  Export Target via Fusion's folder picker, live lists so no identifier is typed.
- The Utilities-tab button, with the export loop starting **after** the command
  terminates (§4.2) — the one constraint that will bite if left to the end.
- Progress dialog with its cancel button explicitly enabled, no show-delay, flag
  checked between Designs; on-disk progress written regardless (§11.4).
- Cancellation at a Design boundary only.

**Exit:** a full run configured and started from the UI, cancelled part-way, and
resumed from the manifest — with the configuration file showing the same run the
dialog described.

**Progress:** built; the exit criterion needs Fusion. `core/config.py` defines the
file and refuses anything it cannot make sense of; `runner.run(app, config, ...)`
exports several projects, reports progress and honours cancellation;
`fusion/progress.py` drives Fusion's progress dialog; `FusionExporterAddIn/` is the
button, the dialog and the deferred start. Cancellation between Items and during
reading, the STOP file, several projects, and resuming after a cancel are all tested
end to end against the fake Fusion. The dialog wiring itself has no automated test
(SPEC §14.9).

Two decisions made here that the spec had not anticipated. **Every project in the
Hub takes part in naming**, selected or not, so selecting one more project can never
rename an existing project's directory. And **`full_reexport` became a one-off
request**: left as a standing setting, it would have made every supervised restart in
M6 start the whole export over. The manifest now records it as a generation, so a
full re-export killed half-way resumes; the add-in clears the setting as soon as the
manifest has it.

**To try it:** Utilities → Scripts and Add-Ins → Add-Ins → + → Add-in from folder →
`FusionExporterAddIn`. The button appears in the Utilities tab's Add-Ins panel. The
M1 entry script still works for scripted runs.

---

### M6 — The supervisor · `L`

**Goal:** a run that outlives Fusion.

- Chunking to `chunk_size`, with a clean stop and manifest write at the boundary.
- Launch, kill and relaunch; auto-resume gated strictly on the in-progress flag
  (§10.2) — verify that starting Fusion for ordinary work does nothing at all.
- The heartbeat watchdog (§10.3), including the rule that the Design in flight at a
  stall is recorded as Failed so a pathological Design cannot cause an infinite
  restart loop.
- Keep-awake for the run's duration (§10.4).
- Preflight: block on the four hard preconditions, warn on the soft ones (§12).

**Exit:** a run spanning at least three deliberate Fusion kills completes unattended
and produces the same tree as an uninterrupted run; the T-Spline or a deliberately
complex mesh triggers the watchdog and the run continues past it.

**Progress:** built, and the exit criterion met against a fake Fusion. The
supervisor is `python -m fusion_exporter.supervisor`: a watch loop with the clock and
the process handed in (`supervisor/loop.py`), Windows control and keep-awake
(`supervisor/windows.py`), and checks that refuse to start on a blocking problem.
Inside Fusion, `fusion/unattended.py` runs one chunk when, and only when, the
supervisor has left a fresh request; the two talk through request and status files
in `core/handshake.py`.

`tests/test_supervised.py` runs the real supervisor loop driving the real unattended
start, the real runner and real files, with a fake Fusion process whose "launch" runs
the add-in's start-up. In chunks of one Design, the export completes across six
launches, every one ending in a kill, and the tree matches an uninterrupted run byte
for byte. A Design that hangs Fusion every time is killed by the watchdog twice, given
up on, and the run completes past it; later runs leave it alone; a new version of it
is tried. Ordinary start-ups do nothing, even with a run left in progress.

Found and fixed along the way:

- **The spec's own stall rule could not stop a loop.** Recording the stalled Design
  as Failed did nothing, because Failed Items are retried. The manifest now records
  the Item in flight and gives up on a version after a second death (SPEC §10.3).
- **The spec's start-up gate could not tell an ordinary start-up from a supervised
  one.** An interactive run that crashed also leaves the in-progress flag set. The
  gate is now an explicit, fresh, token-carrying request from the supervisor.
- **A latent bug from M4:** a run that stopped early rendered the links-only notes
  from only the Items it reached, retiring notes in folders it never got to. Chunking
  would have triggered it on every run. Unreached Items are now carried forward from
  the manifest before the notes are written.
- **The chunk limit was checked after a Design rather than before the next one**, so
  a chunk ending with only an upload left cost a whole Fusion restart for one
  download. Caught by a test that expected otherwise.
- **The supervisor's token test passed without testing anything**: the supervisor
  rewrites the status file before each launch, overwriting the stale status the test
  planted. It now plants the stale status during the launch, where it could actually
  be read, and was checked by removing the token comparison and watching it fail.

Confirmed on the real machine while building this: Fusion's process names and the
launcher's location. Still open (SPEC §14.10): whether killing Fusion leaves a
recovery prompt, and whether the add-in's start-up event fires at start-up.

**Second review, 2026-12-05.** A high-effort review of the M3–M6 code found nine
issues, all fixed with tests: two runs could overlap in one Fusion; the supervisor
relaunched before a killed Fusion had exited; a slow sign-in on one relaunch ended the
whole export; a large but healthy export was indistinguishable from a hang and given
up on for ever; the dialog could leave a one-off full re-export saved; a chunk's
report called unreached Items unchanged; re-recorded drawings defeated the
no-progress guard; a lingering launcher hid a crashed Fusion; and `--check` created
the folder it checked.

Each new test was then checked by disabling the fix it guards and watching it fail.
One did not: a helper in the supervisor tests let a killed Fusion's scheduled events
fire during the next launch, so the stall-allowance test passed whatever the
allowance. Fixed, and re-checked.

**Risk retired:** §3.5 — the documented expectation that a long loop crashes. This is
the milestone that makes a multi-hour export possible at all, which is why it is
large and why nothing depends on it except M7.

---

### M7 — Scale and tuning · `M`

**Goal:** a real hub, unattended, with the numbers written down.

- A full-hub run.
- Tune `chunk_size`, `stall_timeout` and `systemic_failure_threshold` against what
  M1 and M6 measured, and replace the reasoned defaults in §5.1 with observed ones.
- Record any of the §14.6 unknowns that actually manifested: throttling while
  minimised, sign-in expiry across a long run, undocumented rate limiting.
- Settle §14.3 (enterprise Hub visibility) and §14.4 (linked Manufacture machines) if
  an account and a design are available; otherwise leave them as recorded unknowns
  rather than quietly assuming.

**Exit:** a complete hub exported in one unattended run, with its Run Report as the
evidence, and §5.1 containing measured values.

**Done, 2026-12-06.** The exit criterion is met — see "The supervised run" below —
and §5.1 holds measured values. What follows is the milestone's record.

**Progress, 2026-12-06: the tooling is built.** Everything
in this milestone's goal needs real Fusion and a real Hub, which only the user has.
What could be built without them has been, so that one evening's run produces every
number and observation the milestone asks for, with no hand analysis.
[docs/m7-trial.md](./docs/m7-trial.md) is the procedure.

- **Measurements worth tuning from.** The Run Report's JSON (schema 2) now carries
  a sample per Design and per download: time, memory, outcome, environment, and its
  position in the *Fusion process's* lifetime rather than the run's. Degradation
  accumulates per process, so this is the x-axis chunk_size has to be judged on.
  Reports also record physical memory, walking time, and how many projects the Hub
  has.
- **A supervisor journal.** The supervisor's log was written once, at the end,
  overwriting the last one: a supervision that crashed left nothing, and history was
  lost. It is now a pair per supervision, appended as things happen, with one JSON
  event per launch: start-up time, how it ended, the stall allowance, exit time.
- **`python -m fusion_exporter.tune <Export Target>`** reads all of it and writes a
  tuning report: the recommended `chunk_size`, `stall_timeout_minutes` and
  `systemic_failure_threshold`, each with its arithmetic (SPEC §5.2); the §14.6
  observations; the §14.8 verdict; and whether this milestone's exit criterion is
  met. Thin evidence produces no number rather than a guess.
- **`spikes/environment_probe`** lists the Hubs the API sees, for §14.3, and records
  whether `isStartupComplete` exists, for §14.10. **Run 2026-12-06:**
  `isStartupComplete` exists (one §14.10 question closed); the API knows only
  personal and team Hub types, and the account has one Team Hub of 38 projects —
  the same single Hub the Data Panel shows, so nothing was hidden. §14.3 stays open
  only for want of an enterprise account.

Found along the way:

- **§14.8 could never have been settled by a real run.** The download fallback
  discarded which form worked as soon as one did. It is now counted, logged and
  judged.
- **The first draft of the stall-timeout rule would have lowered the timeout after
  stalls.** It saw only the Designs that finished, all fast, and recommended five
  minutes — in the very run where a Design had stalled at ten. A stalled Design's
  real duration is never measured, so stalls now forbid lowering it. Caught by
  reading a tuning report generated from a fake run, not by a test; there is now a
  test.

**First interactive run, 2026-12-06.** With all 38 projects selected, the run
spent four minutes reading 23 of them (68 folders, about 2.8 s a folder) and was
cancelled before exporting anything. Not a fault — every run reads its whole
selection first (SPEC §3.2) — but the runbook had said a minute was enough. It
exposed three real ones, all fixed with tests:

- **The report called all 68 folders "empty".** Nothing had been planned, so
  nothing could be found in them. A run stopped while reading now says how far it
  got and does not judge folders; a run stopped later leaves out folders still
  holding unreached Items.
- **The dialog gave no sense of progress while reading**, only a folder name. It now
  says "Reading Fusion Project 23 of 38 (68 folders so far)", and the log gets a
  line per project with its folders, items and seconds — the first real
  measurement of how long a whole Hub takes to read.
- **The supervisor's `--config` never reached the add-in.** Found while rewriting
  the runbook to keep the full-Hub selection in its own file. The request now
  names the configuration.

**First real export, 2026-12-06.** One project, one Design: exported in 6.4 s
(against the ~5 s published), both files verified, reading the project took 2.6 s,
and Fusion's private bytes stood at 3.05 GB afterwards on a 68.6 GB machine. It
showed one more gap, fixed with tests: a document that failed to close was
swallowed silently, so §14.9 — whose failure mode is exactly that every close
fails — could not be answered by any run. Failed closes are now counted, logged
and reported. Also: the log's time estimate said "roughly 0 minutes" for one
Design; it now says "under a minute".

A second run of the same Design, with "Re-export everything", reported
`documents_not_closed` 0: **§14.9 is answered** — the deferred run can close the
documents it opens. The one-off re-export request reached the run and was not
saved.

The first supervised start died three launches in a row in 6 s each: the supervisor
picked the newest `FusionLauncher.exe`, which after Fusion's update was a copy in the
version folder without its `.ini` ("Configuration file … is missing or incomplete").
It now takes the launcher with its `.ini` beside it — the shortcut's — and `--check`
names the launcher it would start, so this shows before a launch.

The next start launched Fusion properly, but the run ended in an error 20 s later:
reading the first project's root folder failed with `InternalValidationError :
status.isOk() && files`, with Fusion ready and the Hub visible — evidently its data
layer still loading. A failed folder read is now retried for about two minutes,
keeping Fusion's event loop turning and the heartbeat going; a folder still
unreadable ends the run with its path named, and unattended it is retryable with a
fresh Fusion rather than final (SPEC §6.2).

The start after that met the same loading one level up: the Hub was visible but
listed none of its 38 projects, so all were "no longer exists" and the run ended in
an error. Readiness now also waits for every selected project to be listed (or a
list unchanged for 60 s, should some really be gone), and the log says how many the
Hub listed (SPEC §10.2).

Every new test was checked by disabling the behaviour it guards and watching it
fail.

**The supervised run, 2026-12-06: exit criterion met.** All 38 Fusion Projects of
3DPrintingAquarium, 437 Items, exported unattended in one supervision: 6 launches
over 2.4 hours, `tune` reporting the criterion met. 382 exported, 52 exported with
warning, 2 skipped (drawings), 1 failed: FreeRoaming / nty2, given up after stalling
twice (10 and 20 minutes). On disk 435 f3d, 431 STEP and 12 links-only notes, 2.5 GB.
Measured: median 6.4 s per Design (p95 10.6 s; Sprintervan3 15.5 min); no slowdown
with position in a process (Theil–Sen −0.002 s per Design), memory +7.7 MB per
Design from 2.06 GB, peak private bytes 11.5 GB of 68.6 GB; a restart costs 8.7 min,
almost all of it walking (8.2 min for 104 folders). `tune` recommends chunk_size
200 (capped at twice the longest lifetime measured), stall_timeout_minutes 47
(three times Sprintervan3's silence) and systemic_failure_threshold 10. §14.10's
last two questions are answered and §14.6 has first readings (SPEC); §14.8 stays
unmeasured — the Hub holds no Uploads.

Two things the run showed, both since fixed:

- **A stalled Design's finished archive is untracked.** nty2's Fusion Archive (178
  MB) was written and moved into place at 17:59; its STEP export then hung and
  Fusion was killed. The give-up record lists no files, so the Run Report says
  nothing about a good archive on disk, and the manifest does not know it — 878
  files on disk against 877 on record, and it would never become an orphan. The
  in-flight record does not say which format the death happened in either, which is
  exactly what tells a hang (STEP conversion, §3.7) from a large Design.
- **The stall rule over-reaches.** Three times the longest silence ignores that a
  stall retry already doubles the allowance (10, 20, 40 minutes). 47 minutes would
  let Sprintervan3 through first time, but every genuine hang like nty2 would then
  cost 47 + 94 minutes instead of 10 + 20.

**Closing M7.** Both fixed, with tests, each checked by disabling the fix:

- The Item in flight now records, saved before and after each format, which format
  is being exported and each file it has put in place. A give-up keeps those files
  on record, names them in its reason, and says which export each death happened in
  (SPEC §10.3). Tested end to end: a Design whose STEP hangs after its archive is
  written is given up on with the archive on record and in the Run Report. The
  manifest already holding nty2's give-up is not rewritten: its archive stays on
  disk, untracked, until nty2 changes or a full re-export is requested.
- `tune`'s stall rule now covers the ordinary silence on the first attempt (three
  times the 99th percentile) and the longest only within a retry's doubled
  allowance (1.5 times over). On the real run it recommends 12 minutes, not 47
  (SPEC §5.2).

§5.1's defaults are now the measured ones: `chunk_size` 200, `stall_timeout_minutes`
12, `systemic_failure_threshold` 10 (SPEC §5.1 gives the evidence). `tune`'s own
notion of "the defaults" now reads them from the configuration rather than keeping a
copy. Configuration files saved earlier keep the values they were saved with.

Left as recorded unknowns, as the goal allows: §14.3 (enterprise Hubs — no
enterprise account), §14.4 (no Design with a linked Manufacture machine), §14.8 (the
Hub holds no Uploads), and §14.6's throttling while minimised (never minimised).

---

## 5. Risk register

Ordered by what would hurt most, with the milestone that kills each.

| Risk | If it bites | Killed by |
|---|---|---|
| ~~Invisible export silently produces bad files~~ | — | **retired in M0**: works; archive size gap is viewport cache |
| ~~Paths get an extension appended~~ | — | **retired in M0**: conditional rule, now encoded and tested |
| Memory and slowdown worse than reported | Chunk size must shrink; a hub may be impractical in one night | **M1** |
| The T-Spline stall is not preventable by inspection | Every long run can be killed by one design | **M2** |
| ~~The incremental rule is subtly wrong~~ | — | **retired in M4** against a fake Fusion: second run opens nothing; killed run resumes to an identical tree |
| ~~Auto-resume fires when it shouldn't~~ | — | **retired in M6**: gated on an explicit supervisor request; tested with a run left in progress |
| The progress dialog wedges the loop (§11.4) | Already mitigated by defaulting it off under the supervisor | **M5** |
| Enterprise Hubs are invisible to the API | The dialog appears to offer a complete list and does not | **M7** |

Two of the top four were retired in M0, at the cost of a sitting. That is the whole
argument for the ordering — and the second one came back with the opposite answer to
the one the design assumed, which would have been expensive to discover later.

---

## 6. Deliberately not scheduled

- Everything in SPEC §15: drawings to PDF, real `.f3z` via the cloud route,
  unattended server-side operation. Each would be its own project, and the second
  carries the application registration and second data path that
  [ADR 0001](./docs/adr/0001-in-app-add-in-over-cloud-routes.md) rejected.
- Any CI pipeline that exercises the Fusion side. There is no headless Fusion (§3.3);
  CI covers the pure side only (§2), and the Fusion side is verified by the fixture
  project and the milestone exit criteria.
- Packaging and distribution beyond "install it from a folder". Worth doing if anyone
  else ever runs this; not before M7 proves it works.

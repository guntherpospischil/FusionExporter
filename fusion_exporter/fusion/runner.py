"""One Fusion Project exported end-to-end (PLAN.md M1 to M4).

Began as the M1 walking skeleton -- the shortest path through every dangerous
platform behaviour -- and has since gained pre-export inspection, Untranslated
Upload passthrough, folder collision resolution (M2), the Run Report (M3) and
incremental runs with orphan tracking (M4).

Still absent: the dialog and configuration file (M5), the supervisor (M6), and
the per-run visibility check (SPEC.md section 13).

Traversal runs to completion before any export, for three reasons: collisions can
only be resolved once a folder's whole contents are known, the incremental decision
for every Item can then be made up front, and the walk is a single slow pass either
way (SPEC.md section 3.2).

Tested end to end against a fake Fusion in tests/test_runner.py.
"""

import dataclasses
import os
import shutil
import time
from collections import OrderedDict
from datetime import datetime

from ..core import (
    files, inspection, linknotes, manifest as manifest_module, naming, preflight,
    report, staging, verdict)
from ..core.config import ProjectRef, RunConfig
from ..core.failure import SystemicFailureDetector
from ..core.folders import DirectoryPlan, FolderNode
from ..core.items import (
    PASSTHROUGH_KINDS, ItemKind, classify, requires_document_open)
from ..core.outcomes import Failure, ItemResult, Outcome, SkipReason
from ..core.paths import OutputFormat, OutputLayout
from . import documents, exporting, facts, passthrough, traversal
from .instrumentation import Instrumentation, observe, sample_to_dict
from .responsiveness import YieldCounter

SKIP_REASONS = {
    ItemKind.DRAWING: SkipReason.DRAWING,
    ItemKind.ELECTRONICS: SkipReason.ELECTRONICS,
    ItemKind.UNKNOWN: SkipReason.UNKNOWN_KIND,
}

EXPORT_FORMATS = (OutputFormat.FUSION_ARCHIVE, OutputFormat.STEP)


def _group_by_folder(walked):
    """Preserve walk order, grouped by containing Fusion Folder.

    Keyed on the id chain, never the name chain: two sibling Fusion Folders can
    share a name, and grouping them by name would merge their Designs before any
    collision rule had a chance to keep them apart.
    """
    grouped = OrderedDict()
    for item in walked:
        grouped.setdefault(item.record.location_ids, []).append(item)
    return grouped


def _original_stems_for(items):
    """Final stems for the Untranslated Uploads in one folder."""
    return naming.resolve_original_stems(
        (item.record.item_id, item.record.name, item.record.extension)
        for item in items if classify(item.record) in PASSTHROUGH_KINDS)


def _copy_one(walked_item, segments, stem, layout):
    """Download one Untranslated Upload into ``original``.

    Returns ``(ItemResult, form)``: ``form`` is which reading of the download path
    worked (SPEC.md section 14.8), or None.
    """
    record = walked_item.record
    identity = dict(item_id=record.item_id, name=record.name,
                    fusion_path=record.fusion_path,
                    version_number=record.version_number,
                    location_ids=record.location_ids)

    intended = layout.expected_path(segments, OutputFormat.ORIGINAL, stem,
                                    original_extension=record.extension)
    if layout.is_too_long(intended):
        return ItemResult(
            outcome=Outcome.FAILED, failure=Failure.PATH_TOO_LONG,
            detail='intended path: {}'.format(intended),
            kind=ItemKind.UNTRANSLATED_UPLOAD.value, **identity), None

    attempt = passthrough.download(
        walked_item.data_file, layout, segments, stem, record.extension)
    return (verdict.compose_passthrough(attempt, **identity),
            passthrough.form_used(attempt))


def _write_link_notes(linked, results, walked, layout, log, previous_notes):
    """Render and write every links-only note; retire notes no longer needed.

    ``linked`` covers every Linked Design in scope -- exported this run or carried
    forward unchanged from an earlier one -- because a note is rewritten for its
    whole folder, and one rendered from this run's exports alone would silently
    drop the archives an earlier run wrote (SPEC.md section 7.3).

    A note from an earlier run whose folder no longer holds any references-only
    archive is moved to the superseded area rather than left describing archives
    that have gone. It is the tool's own file, but it is still moved, not deleted.

    Returns ``(problems_by_item_id, written_note_paths)``. A note that cannot be
    written is never fatal; its problem is recorded against the Items it covers.
    """
    rendered = {}
    if linked:
        rendered = linknotes.notes_for(
            linked,
            results_by_id={result.item_id: result for result in results},
            walked_ids={item.record.item_id for item in walked},
            layout=layout,
            written_at=datetime.now().replace(microsecond=0).isoformat(sep=' '))

    problems = {}
    for path, text in rendered.items():
        if layout.is_too_long(path):
            problems[path] = 'the note path would exceed the path limit'
            continue
        try:
            files.write_text_atomically(path, text)
        except OSError as error:
            problems[path] = str(error)

    written = [path for path in rendered if path not in problems]
    log('wrote {} links-only note{}'.format(len(written), '' if len(written) == 1 else 's'))
    for path, problem in problems.items():
        log('could not write {}: {}'.format(path, problem))

    for relative_path in previous_notes:
        path = manifest_module.absolute_in(relative_path, layout.export_target)
        if path in rendered:
            continue
        note = staging.retire_if_present(
            path, layout.export_target, layout.superseded_root())
        if note:
            log('retired a links-only note: ' + note)

    by_item = {
        entry.result.item_id: problems[linknotes.note_path_for(entry.result, layout)]
        for entry in linked
        if linknotes.note_path_for(entry.result, layout) in problems
    }
    return by_item, written


def _write_report(record, layout, log):
    """Write the Markdown and JSON pair. Returns the Markdown path, or None."""
    markdown_path, json_path = report.report_paths(
        layout.metadata_dir(), record.started_at)
    try:
        files.write_text_atomically(json_path, report.render_json(record) + '\n')
        files.write_text_atomically(markdown_path, report.render_markdown(record))
    except (OSError, ValueError) as error:
        log('could not write the Run Report: {}'.format(error))
        return None
    log('Run Report: {}'.format(markdown_path))
    return markdown_path


def _record_if_changed(state, result, **kwargs):
    """Record a result that produced no files, unless it is exactly what the
    manifest already holds.

    A Skipped drawing is Skipped again on every run. Re-recording it would raise
    the manifest's record counter, which the supervisor reads as progress -- and a
    launch that only re-recorded what never changes would then never count as
    fruitless, defeating the guard against relaunching for ever.
    """
    entry = state.entry_for(result.item_id)
    if entry is not None and not result.files and entry.result == result:
        return False
    state.record(result, **kwargs)
    return True


def _planned_paths(record, kind, segments, stem, layout):
    """Every path this run would write for an Item under its current name."""
    if kind in PASSTHROUGH_KINDS:
        return (layout.expected_path(segments, OutputFormat.ORIGINAL, stem,
                                     original_extension=record.extension),)
    if requires_document_open(kind):
        return tuple(layout.expected_path(segments, output_format, stem)
                     for output_format in EXPORT_FORMATS)
    return ()


def _stems_for(items):
    """Final filename stems for the exportable Designs in one folder."""
    entries = [(item.record.item_id, naming.sanitise(item.record.name))
               for item in items
               if requires_document_open(classify(item.record))]
    return naming.resolve_collisions(entries)


def _export_one(app, walked_item, segments, stem, layout, want_temp_ids,
                visible, force_visibility, close_failures=None, on_export=None):
    """Open, inspect, export, verify, close. Returns an ItemResult.

    A document that will not close is appended to ``close_failures`` as
    ``(name, why)``: the Item's files are unaffected, but the run must say so.

    ``on_export(output_format, written_file)`` is called as each format starts
    (``written_file`` None) and again once it has put a file in place, so that if
    Fusion dies part-way the manifest knows where, and what is already on disk.

    The Fusion Archive is always attempted; the STEP export only if inspection
    allows it (SPEC.md section 7.2). Turning the attempts into an Outcome is
    core.verdict's job, not this function's.
    """
    record = walked_item.record
    kind = classify(record)
    identity = dict(item_id=record.item_id, name=record.name,
                    fusion_path=record.fusion_path,
                    version_number=record.version_number,
                    location_ids=record.location_ids)
    common = dict(identity, kind=kind.value)

    intended = [layout.expected_path(segments, output_format, stem)
                for output_format in EXPORT_FORMATS]
    too_long = [path for path in intended if layout.is_too_long(path)]
    if too_long:
        return ItemResult(outcome=Outcome.FAILED, failure=Failure.PATH_TOO_LONG,
                          detail='intended path: {}'.format(too_long[0]), **common)

    document = None
    try:
        try:
            document, design = documents.open_design(
                app, walked_item.data_file, visible=visible)
        except Exception as error:
            # SPEC.md section 11.2: this must fail the Item, not the run.
            return ItemResult(outcome=Outcome.FAILED,
                              failure=Failure.OPEN_FAILED,
                              detail='{}: {}'.format(
                                  type(error).__name__, error), **common)
        if document is None:
            return ItemResult(outcome=Outcome.FAILED,
                              failure=Failure.OPEN_FAILED,
                              detail='Documents.open returned nothing', **common)
        if design is None:
            return ItemResult(outcome=Outcome.FAILED,
                              failure=Failure.OPEN_FAILED,
                              detail='document exposed no Design product', **common)

        observed, hidden_occurrences = facts.gather(design)
        decision = inspection.inspect(observed, force_visibility=force_visibility)

        def export(output_format):
            if on_export is not None:
                on_export(output_format, None)
            attempt = exporting.export(design, layout, segments, stem, output_format,
                                       want_temp_ids=want_temp_ids)
            if on_export is not None and attempt.written_file is not None:
                on_export(output_format, attempt.written_file)
            return attempt

        attempts = [export(OutputFormat.FUSION_ARCHIVE)]

        if decision.export_step:
            # After the archive, so the archive keeps the designer's visibility;
            # the document is discarded unsaved either way (SPEC.md 3.9).
            if decision.reveal_hidden:
                facts.reveal(hidden_occurrences)
            attempts.append(export(OutputFormat.STEP))
    finally:
        why = documents.close_quietly(document)
        if why and close_failures is not None:
            close_failures.append((record.name, why))

    if not decision.export_step:
        # Refused or skipped: whatever STEP an earlier run left here no longer
        # matches the Design, and will not be refreshed until the Design changes.
        # Moved aside, never deleted (SPEC.md section 7.2, 1.1).
        note = staging.retire_if_present(
            layout.expected_path(segments, OutputFormat.STEP, stem),
            layout.export_target, layout.superseded_root())
        if note:
            decision = dataclasses.replace(decision, notes=decision.notes + (note,))

    return verdict.compose(kind, decision, attempts, **identity)


class _Cancelled(Exception):
    """Raised inside the traversal to abandon a walk the user cancelled."""


class AlreadyRunning(RuntimeError):
    """An export is already running in this Fusion."""


#: Set while ``run`` is active. The runner yields to Fusion's UI between Items, so
#: a second run could otherwise start inside the first -- someone pressing Export
#: during an unattended chunk -- and the two would interleave their writes to the
#: same manifest. One process, one run.
_active = False


def run_skeleton(app, project_name, export_target, hub_name=None, log=print,
                 want_temp_ids=False, visible=False, threshold=10,
                 yield_to_ui=True, force_visibility=False, full_reexport=False):
    """Export one Fusion Project chosen by name. Kept for the M1 entry script and
    the end-to-end tests; the add-in calls ``run`` with a configuration."""
    hub_info, project_info = traversal.find_project(app, project_name, hub_name)
    if project_info is None:
        raise LookupError('no Fusion Project named {!r}{}'.format(
            project_name,
            ' in hub {!r}'.format(hub_name) if hub_name else ''))
    config = RunConfig(
        export_target=export_target, hub_id=hub_info.id, hub_name=hub_info.name,
        projects=(ProjectRef(project_info.id, project_info.name),),
        step_want_temp_ids=bool(want_temp_ids), force_visibility=bool(force_visibility),
        full_reexport=bool(full_reexport), open_visibly=bool(visible),
        systemic_failure_threshold=threshold)
    return run(app, config, log=log, yield_to_ui=yield_to_ui)


def _free_bytes(path):
    """Free space on the volume holding ``path``, which may not exist yet."""
    probe = path
    while probe and not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            return None
        probe = parent
    try:
        return shutil.disk_usage(probe).free
    except OSError:
        return None


def run(app, config, log=print, progress=None, should_cancel=None,
        yield_to_ui=True, on_started=None, chunk_size=None, heartbeat=None,
        disk_free=_free_bytes, previous_ending=None):
    """Carry out one Export Run; see ``_run``. Refuses to start inside another."""
    global _active
    if _active:
        raise AlreadyRunning('an export is already running in this Fusion; wait '
                             'for it to finish')
    _active = True
    try:
        return _run(app, config, log, progress, should_cancel, yield_to_ui,
                    on_started, chunk_size, heartbeat, disk_free, previous_ending)
    finally:
        _active = False


def is_running():
    return _active


def _run(app, config, log, progress, should_cancel, yield_to_ui, on_started,
         chunk_size, heartbeat, disk_free, previous_ending):
    """Carry out one Export Run as ``config`` defines it. Returns
    ``(results, summary)``.

    Incremental (SPEC.md section 9): an Item whose version, output-affecting
    options and files are unchanged since its last export is carried forward from
    the manifest instead of being exported again. A run killed part-way resumes
    simply by running again.

    ``progress(done, total, message)`` is called as the run advances; ``total`` is
    None while the projects are being walked, since the amount of work is not
    known until then. ``should_cancel()`` is asked at every Fusion Folder while
    walking and before every Item that needs work, so a cancellation takes effect
    at an Item boundary, never part-way through an export (SPEC.md section 11.4).
    A STOP file in the metadata folder does the same.

    ``on_started()`` is called once the manifest has recorded the run -- the point
    from which a full re-export request is safe to clear from the configuration.
    Clearing it any later would let a crash leave it standing, and the next run
    would start the whole export over.

    ``previous_ending`` is how the supervisor's last launch ended -- 'stalled' when
    its watchdog killed Fusion -- so that an Item in flight at the time is blamed
    with the right explanation.

    ``chunk_size`` stops the run cleanly after that many Designs have been opened,
    leaving it marked in progress if work remains -- the supervisor's way of
    restarting Fusion before its memory and speed degrade (SPEC.md section 10.2).
    ``heartbeat()`` is called whenever the run makes progress, including while
    walking, which can take minutes before any export happens.
    """
    config = config.validated()
    started_at = datetime.now().replace(microsecond=0)
    clock_started = time.time()
    walk_seconds = None
    layout = OutputLayout(config.export_target, step_extension=config.step_extension)
    threshold = config.systemic_failure_threshold
    detector = SystemicFailureDetector(threshold=threshold)
    # Uploads are watched separately (SPEC.md section 11.2). A run of failed
    # downloads proves that downloads are failing, not that everything is: it
    # stops further downloads but leaves Designs exporting. A dead session fails
    # Designs too, and that is what stops the run.
    upload_detector = SystemicFailureDetector(threshold=threshold)
    instrumentation = Instrumentation()
    give_way = YieldCounter(enabled=yield_to_ui)
    want_temp_ids = config.step_want_temp_ids
    force_visibility = config.force_visibility
    visible = config.open_visibly
    design_options = {'want_temp_ids': bool(want_temp_ids),
                      'force_visibility': bool(force_visibility)}

    def report_progress(done, total, message):
        if progress is not None:
            try:
                progress(done, total, message)
            except Exception:
                pass  # a broken progress display must never stop an export

    def beat():
        if heartbeat is not None:
            try:
                heartbeat()
            except Exception:
                pass  # nor must a broken heartbeat

    # -- what to export ----------------------------------------------------
    hub_info = next((h for h in traversal.list_hubs(app) if h.id == config.hub_id),
                    None)
    if hub_info is None:
        raise LookupError(
            'the Hub {!r} (id {}) is not among the Hubs this account can reach'
            .format(config.hub_name, config.hub_id))
    hub_projects = traversal.list_projects(hub_info)
    wanted = {project.id for project in config.projects}
    selected = [project for project in hub_projects if project.id in wanted]
    missing = [project for project in config.projects
               if project.id not in {p.id for p in hub_projects}]
    for project in missing:
        log('the Fusion Project {!r} (id {}) no longer exists in {}; skipped'.format(
            project.name, project.id, hub_info.name))
    if not selected:
        raise LookupError('none of the selected Fusion Projects exist in {}'.format(
            hub_info.name))
    log('hub: {} ({} Fusion Projects listed) / projects: {}'.format(
        hub_info.name, len(hub_projects),
        ', '.join(project.name for project in selected)))

    # -- the manifest --------------------------------------------------------
    # A newer or unreadable one stops the run rather than being replaced:
    # starting from nothing would make every file look new and forget every
    # orphan this target has ever had.
    manifest_path = layout.manifest_path()
    try:
        state = manifest_module.Manifest.load_path(manifest_path)
    except (manifest_module.ManifestVersionError, ValueError) as error:
        raise RuntimeError(
            'the manifest at {} cannot be used ({}). Move it aside to start this '
            'Export Target afresh.'.format(manifest_path, error))
    state.export_target = layout.export_target
    state.hub_id = hub_info.id
    state.run_in_progress = True
    died = state.resolve_in_flight(cause=previous_ending)
    if died:
        name, count, gave_up, phase = died
        log('Fusion stopped while exporting {} last time, {} ({} time{}){}'.format(
            name, manifest_module.phase_text(phase), count, '' if count == 1 else 's',
            '; it will not be tried again until it changes' if gave_up
            else '; trying it once more'))

    def exporting_step(output_format, written_file):
        """Each format's start and finish, saved: also a heartbeat (SPEC 10.3)."""
        if written_file is None:
            state.note_exporting(output_format.folder_name)
        else:
            state.note_written(output_format.folder_name, written_file)
        state.save_path(manifest_path)
        beat()
    if config.full_reexport:
        # Recorded as a request, so a run killed part-way through it resumes
        # instead of starting the whole export over (SPEC.md section 9.2).
        state.request_full_reexport()
        log('full re-export requested: everything recorded so far will be '
            'exported again')
    state.save_path(manifest_path)
    if on_started is not None:
        on_started()

    leftovers = staging.clear(layout.staging_root())
    if leftovers:
        log('cleared {} unfinished download{} left by an earlier run'.format(
            leftovers, '' if leftovers == 1 else 's'))

    stop_path = layout.stop_flag_path()
    if os.path.exists(stop_path):
        try:
            os.unlink(stop_path)
            log('removed a stop request left by an earlier run')
        except OSError:
            pass

    def cancel_reason():
        if should_cancel is not None:
            try:
                if should_cancel():
                    return 'cancelled by the user'
            except Exception:
                pass
        if os.path.exists(stop_path):
            try:
                os.unlink(stop_path)  # a request, honoured once
            except OSError:
                pass
            return 'stop requested by a STOP file'
        return None

    # -- walking ---------------------------------------------------------------
    log('walking (this is the slow part -- every property read is a network call)')
    visited_folders = []
    folder_nodes = []
    walking = {'project': 0}

    def entering(node, fusion_path, location_ids):
        folder_nodes.append(node)
        visited_folders.append(report.FolderVisit(location_ids, fusion_path))
        # Reading the projects can take many minutes before anything is
        # exported, so say how far it has got: a bare folder name looked stuck.
        report_progress(len(visited_folders), None,
                        'Reading Fusion Project {} of {} ({} folders so far): {}'
                        .format(walking['project'], len(selected),
                                len(visited_folders), ' / '.join(fusion_path)))
        beat()
        give_way()
        reason = cancel_reason()
        if reason:
            raise _Cancelled(reason)

    def retrying(fusion_path, error, wait_seconds):
        log('  could not read {} yet ({}); trying again in {} s'.format(
            ' / '.join(fusion_path), error, wait_seconds))
        beat()  # waiting, not stalled

    walked = []
    walk_complete = True
    stop_reason = None
    try:
        for project_info in selected:
            walking['project'] += 1
            folders_before, items_before = len(visited_folders), len(walked)
            project_started = time.time()
            walked.extend(traversal.walk(project_info, on_folder=entering,
                                         on_retry=retrying))
            log('  read {} ({}/{}): {} folders, {} items, {:.0f} s'.format(
                project_info.name, walking['project'], len(selected),
                len(visited_folders) - folders_before, len(walked) - items_before,
                time.time() - project_started))
    except _Cancelled as cancelled:
        walk_complete = False
        stop_reason = '{} while reading the Fusion Projects'.format(cancelled)

    # -- planning ----------------------------------------------------------------
    planned = OrderedDict()
    if walk_complete:
        grouped = _group_by_folder(walked)

        # Every project in the Hub is a root node, selected or not, so a
        # project's directory name never changes with what else is selected
        # this run (SPEC.md section 8.5).
        nodes = [FolderNode(node_id=p.id, name=p.name, parent_id=None)
                 for p in hub_projects]
        nodes.extend(node for node in folder_nodes if node.parent_id is not None)
        plan = DirectoryPlan(nodes)

        # Names, paths and the incremental decision for every Item: local file
        # checks and pure logic only, so it is quick, and it lets the run say up
        # front how much work there actually is.
        for location_ids, folder_items in grouped.items():
            stems = _stems_for(folder_items)
            original_stems = _original_stems_for(folder_items)
            segments = plan.segments_for(location_ids)
            for walked_item in folder_items:
                record = walked_item.record
                kind = classify(record)
                stem = (original_stems.get(record.item_id)
                        if kind in PASSTHROUGH_KINDS else stems.get(record.item_id))
                paths = _planned_paths(record, kind, segments, stem, layout)
                decision = None
                if paths:
                    entry = state.entry_for(record.item_id)
                    options = {} if kind in PASSTHROUGH_KINDS else design_options
                    decision = manifest_module.decide(
                        entry, record.version_number,
                        files_present=(entry is not None
                                       and manifest_module.files_intact(
                                           entry, paths, layout.export_target)),
                        full_reexport=state.predates_full_reexport(entry),
                        current_options=options)
                planned[record.item_id] = (walked_item, kind, segments, stem, paths,
                                           decision)

    work = [p for p in planned.values() if p[5] is not None and p[5].export]
    to_export = [p for p in work if requires_document_open(p[1])]
    to_download = [p for p in work if p[1] in PASSTHROUGH_KINDS]
    unchanged_count = sum(1 for p in planned.values()
                          if p[5] is not None and not p[5].export)
    if walk_complete:
        log('{} items; {} Designs to export, {} uploads to copy, {} unchanged since '
            'an earlier run'.format(len(walked), len(to_export), len(to_download),
                                    unchanged_count))
        minutes = len(to_export) * 5 / 60.0
        log('at a reported ~5 s per Design that is roughly {}'.format(
            'under a minute' if minutes < 1 else '{:.0f} minutes'.format(minutes)))
    # Free space, now that the amount of work is known (SPEC.md section 12).
    if walk_complete and to_export:
        needed = preflight.estimate_needed_bytes(state.entries.values(), len(to_export))
        for finding in preflight.judge_space(needed, disk_free(layout.export_target)):
            log(('STOP: ' if finding.level == preflight.BLOCK else 'warning: ')
                + finding.message)
            if finding.level == preflight.BLOCK:
                stop_reason = finding.message

    report_progress(0, len(work), 'Starting')
    # Walking and planning are repeated by every run, so under the supervisor by
    # every chunk: part of what a restart costs, and so of what chunk_size trades.
    walk_seconds = round(time.time() - clock_started, 1) if walk_complete else None

    # -- exporting -----------------------------------------------------------------
    results = []
    linked = []          # Linked Designs in scope and their references, for notes
    unchanged = set()
    download_forms = {}  # SPEC.md 14.8: which reading of the path worked
    close_failures = []  # SPEC.md 14.9: documents the run could not close
    done = 0
    worked = 0
    chunk_reached = False
    for walked_item, kind, segments, stem, paths, decision in planned.values():
        if stop_reason:
            break
        record = walked_item.record

        if decision is not None and not decision.export:
            # Carried forward exactly as last exported, warnings and all.
            entry = state.entry_for(record.item_id)
            result = entry.result_in(layout.export_target)
            results.append(result)
            unchanged.add(record.item_id)
            if kind is ItemKind.LINKED_DESIGN:
                linked.append(linknotes.LinkedArchive(result, entry.children))
            continue

        if not requires_document_open(kind) and kind not in PASSTHROUGH_KINDS:
            result = ItemResult(
                item_id=record.item_id, name=record.name,
                fusion_path=record.fusion_path, kind=kind.value,
                version_number=record.version_number,
                location_ids=record.location_ids,
                outcome=Outcome.SKIPPED,
                skip_reason=SKIP_REASONS.get(kind, SkipReason.UNKNOWN_KIND),
                detail='{} is not exported (SPEC.md section 7.5)'.format(
                    kind.value.replace('_', ' ')))
            results.append(result)
            _record_if_changed(state, result)
            continue

        # An Item that needs work: the boundary at which a cancellation lands.
        reason = cancel_reason()
        if reason:
            stop_reason = reason
            break
        report_progress(worked, len(work), record.name)

        if kind in PASSTHROUGH_KINDS:
            worked += 1
            if upload_detector.tripped:
                result = ItemResult(
                    item_id=record.item_id, name=record.name,
                    fusion_path=record.fusion_path,
                    kind=ItemKind.UNTRANSLATED_UPLOAD.value,
                    version_number=record.version_number,
                    location_ids=record.location_ids,
                    outcome=Outcome.FAILED, failure=Failure.DOWNLOAD_FAILED,
                    detail='not attempted: downloads stopped after {}'.format(
                        upload_detector.reason))
                results.append(result)
                _record_if_changed(state, result, planned=paths)
                continue
            state.mark_in_flight(record, kind.value)
            state.save_path(manifest_path)
            beat()
            instrumentation.start(record.name, item_id=record.item_id)
            result, form = _copy_one(walked_item, segments, stem, layout)
            if form:
                download_forms[form] = download_forms.get(form, 0) + 1
            instrumentation.finish(outcome=result.outcome.value, opened_document=False)
            results.append(result)
            state.record(result, planned=paths, export_options={})
            state.save_path(manifest_path)
            upload_detector.note_outcome(result.outcome)
            log('[upload] {:<40} {:<22} ({}{}){}'.format(
                record.name[:40], result.outcome.value,
                decision.reason.value.replace('_', ' '),
                ', as a {}'.format(form) if form else '',
                '  <- {}'.format(result.detail) if result.detail else ''))
            give_way()
            if upload_detector.tripped:
                log('downloads stopped ({}); Designs continue'.format(
                    upload_detector.reason))
            continue

        # The chunk limit is about Fusion's lifetime -- documents opened -- so it
        # is checked before opening the next Design, not after the last one. Work
        # that opens nothing, an upload, carries on rather than costing a whole
        # Fusion restart.
        if chunk_size and done >= chunk_size:
            chunk_reached = True
            break

        done += 1
        worked += 1
        state.mark_in_flight(record, kind.value)
        state.save_path(manifest_path)
        beat()
        instrumentation.start(record.name, item_id=record.item_id)
        failed_closes = len(close_failures)
        result = _export_one(app, walked_item, segments, stem, layout,
                             want_temp_ids, visible, force_visibility,
                             close_failures=close_failures, on_export=exporting_step)
        sample = instrumentation.finish(outcome=result.outcome.value,
                                        observe=lambda: observe(app))
        results.append(result)
        detector.note_outcome(result.outcome)

        children = None
        if kind is ItemKind.LINKED_DESIGN:
            children, error = facts.child_references(walked_item.data_file)
            if error:
                log('  could not list the references of {}: {}'.format(
                    record.name, error))
            linked.append(linknotes.LinkedArchive(result, children))

        state.record(result, planned=paths, export_options=design_options,
                     children=children)
        state.save_path(manifest_path)  # also the supervisor's heartbeat

        log('[{}/{}] {:<40} {:<22} {:.1f}s ({}){}'.format(
            done, len(to_export), record.name[:40], result.outcome.value,
            sample.seconds if sample else 0.0,
            decision.reason.value.replace('_', ' '),
            '  <- {}'.format(result.detail) if result.detail else ''))

        if len(close_failures) > failed_closes:
            log('  could not close {}: {}'.format(*close_failures[-1]))
        beat()
        give_way()

        if detector.tripped:
            stop_reason = detector.reason
            break

    chunk_done = chunk_reached and stop_reason is None
    if chunk_done:
        log('chunk of {} Designs done; {} Items still to do'.format(
            done, len(work) - worked))

    # Items the run did not reach -- it stopped, or finished a chunk -- are carried
    # forward from the manifest as they last were. Without them the links-only
    # notes would be rewritten from part of the tree, and notes in folders the run
    # never reached would be retired as if their archives had gone.
    #
    # But the report must not call them unchanged. Only an Item the planning pass
    # found up to date, or one that is never exported, is; one that needed work is
    # "not reached", shown as it was last exported. A new Item never exported has
    # nothing to carry forward and is listed by name.
    reached = {result.item_id for result in results}
    not_reached = set()
    not_reached_new = []
    pending_locations = set()  # folders that may yet produce files
    for walked_item, kind, segments, stem, paths, decision in planned.values():
        record = walked_item.record
        if record.item_id in reached:
            continue
        needed_work = decision is not None and decision.export
        if needed_work:
            pending_locations.add(tuple(record.location_ids))
        entry = state.entry_for(record.item_id)
        if entry is None:
            if needed_work:
                not_reached_new.append(
                    (record.item_id, record.name, tuple(record.fusion_path)))
            continue
        result = entry.result_in(layout.export_target)
        results.append(result)
        (not_reached if needed_work else unchanged).add(record.item_id)
        if kind is ItemKind.LINKED_DESIGN:
            linked.append(linknotes.LinkedArchive(result, entry.children))

    report_progress(worked, len(work), 'Writing the Run Report')

    # One exit path. A run that stops early still records what it learned and
    # writes its notes and report.
    if stop_reason:
        log('STOPPING: {}'.format(stop_reason))

    if walk_complete:
        # The walk finished before any export, so the walked set is the whole of
        # what exists in these Fusion Projects even when the run stopped early. A
        # walk that was itself cut short proves nothing about what was deleted.
        gone = state.detect_deleted(
            live_item_ids={item.record.item_id for item in walked},
            project_ids={project.id for project in selected})
        if gone:
            log('{} Item{} gone from Fusion since the last run; their files are '
                'reported as orphans'.format(len(gone), '' if len(gone) == 1 else 's'))
    state.refresh_orphans(lambda relative_path: os.path.exists(
        manifest_module.absolute_in(relative_path, layout.export_target)))

    note_failures, written_notes = {}, []
    if walk_complete:
        note_failures, written_notes = _write_link_notes(
            linked, results, walked, layout, log, state.notes)
        state.notes = tuple(sorted(state.relative(path) for path in written_notes))
    if note_failures:
        results = [result.with_detail(
                       'links-only note not written: {}'.format(
                           note_failures[result.item_id]))
                   if result.item_id in note_failures else result
                   for result in results]

    state.run_in_progress = stop_reason is not None or chunk_done
    state.save_path(manifest_path)

    summary = instrumentation.summary()
    summary['ui_yields'] = give_way.count
    summary['walk_seconds'] = walk_seconds
    summary['download_forms'] = dict(download_forms)
    summary['documents_not_closed'] = len(close_failures)
    # Whether this was the whole Hub: the M7 exit criterion is a complete Hub.
    summary['hub_projects'] = len(hub_projects)
    summary['selected_projects'] = len(selected)

    # The Run Report (SPEC.md section 11.3), written on every exit path. A report
    # that cannot be written is logged and returned, never fatal: the exports it
    # describes are already on disk.
    run_record = report.RunRecord(
        started_at=started_at,
        finished_at=datetime.now().replace(microsecond=0),
        hub_name=hub_info.name, hub_id=hub_info.id,
        projects=tuple((project.name, project.id) for project in selected),
        layout=layout,
        results=tuple(results),
        linked=tuple(linked),
        walked_ids=frozenset(item.record.item_id for item in walked),
        folders=tuple(visited_folders),
        note_problems=dict(note_failures),
        options={'visible': visible, 'want_temp_ids': want_temp_ids,
                 'force_visibility': force_visibility, 'yield_to_ui': yield_to_ui,
                 'systemic_failure_threshold': threshold,
                 'step_extension': layout.step_extension,
                 'full_reexport': config.full_reexport,
                 'chunk_size': chunk_size,
                 'stall_timeout_minutes': config.stall_timeout_minutes},
        metrics=dict(summary),
        samples=tuple(sample_to_dict(s) for s in instrumentation.samples),
        downloads=tuple(sample_to_dict(s) for s in instrumentation.downloads),
        stopped=stop_reason,
        downloads_stopped=(upload_detector.reason if upload_detector.tripped
                           else None),
        unchanged_ids=frozenset(unchanged),
        orphans=tuple(sorted(state.orphans.values(), key=lambda o: o.path)),
        not_reached_ids=frozenset(not_reached),
        not_reached_new=tuple(not_reached_new),
        chunk_done=chunk_done,
        walk_complete=walk_complete,
        pending_locations=frozenset(pending_locations),
        projects_read=walking['project'],
    )
    summary['report'] = _write_report(run_record, layout, log)

    summary['stopped'] = stop_reason
    summary['downloads_stopped'] = run_record.downloads_stopped
    summary['unchanged'] = len(unchanged)
    summary['not_reached'] = len(not_reached) + len(not_reached_new)
    summary['orphans'] = len(state.orphans)
    summary['exported'] = done
    summary['chunk_done'] = chunk_done
    log('')
    log('seconds per Design: {}'.format(
        '{:.2f}'.format(summary['seconds_per_design'])
        if summary['seconds_per_design'] else 'n/a'))
    log('slowdown last-5 vs first-5: {}'.format(
        '{:.2f}x'.format(summary['degradation_ratio'])
        if summary['degradation_ratio'] else 'not enough samples'))
    log('peak memory: {}'.format(
        '{:.2f} GB'.format(summary['peak_memory_bytes'] / 1e9)
        if summary['peak_memory_bytes'] else 'unavailable'))
    return results, summary

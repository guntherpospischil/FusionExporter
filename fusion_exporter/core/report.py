"""The Run Report: what a run did, for people and for scripts (SPEC.md 11.3).

Written at the end of every run, including one that stopped early, as a pair: a
Markdown file for reading and a JSON file carrying the same facts for scripting.
Both are named by the run's start time and never overwritten, so the run that
built most of an archive stays explicable long after.

The Markdown has to survive being read years later without this tool, in whatever
viewer is to hand. Fusion names may contain any character Markdown treats as
syntax, so names are escaped character by character, and paths go in code spans,
where Windows backslashes stay literal.

Pure: the caller supplies a RunRecord; nothing here touches Fusion or the disk.
"""

import json
import os
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, Optional, Tuple

from .items import ItemKind
from .linknotes import ChildStatus, child_status, note_path_for
from .outcomes import Outcome

#: 2 (M7): adds ``samples`` and ``downloads``, the per-Design measurements
#: ``python -m fusion_exporter.tune`` analyses. Readers of version 1 lose nothing.
SCHEMA_VERSION = 2

#: SPEC.md 11.3 items this build cannot report yet, and what they wait for. Stated
#: in every report so that an absence is never mistaken for "there were none".
NOT_YET_TRACKED = (
    ('supervisor_events', 'Supervisor restarts and stalls (SPEC.md 10)',
     'recorded in the supervisor-*.txt log and supervisor-*.jsonl events beside '
     'this report, not here, since one supervised export spans many runs'),
)

OUTCOME_LABELS = OrderedDict([
    (Outcome.EXPORTED, 'Exported'),
    (Outcome.EXPORTED_WITH_WARNING, 'Exported With Warning'),
    (Outcome.SKIPPED, 'Skipped'),
    (Outcome.FAILED, 'Failed'),
])

#: Singular and plural, for "2 drawings, 1 upload".
KIND_NOUNS = {
    ItemKind.DESIGN.value: ('design', 'designs'),
    ItemKind.LINKED_DESIGN.value: ('linked design', 'linked designs'),
    ItemKind.DRAWING.value: ('drawing', 'drawings'),
    ItemKind.ELECTRONICS.value: ('electronics document', 'electronics documents'),
    ItemKind.UNTRANSLATED_UPLOAD.value: ('upload', 'uploads'),
    ItemKind.UNKNOWN.value: ('unrecognised item', 'unrecognised items'),
}


@dataclass(frozen=True)
class FolderVisit:
    """One Fusion Project or Fusion Folder the traversal entered."""

    location_ids: Tuple[str, ...]
    fusion_path: Tuple[str, ...]


@dataclass(frozen=True)
class RunRecord:
    """Everything a Run Report says, gathered by the runner at the end of a run."""

    started_at: object  # datetime
    finished_at: object  # datetime
    hub_name: str
    hub_id: str
    projects: Tuple[Tuple[str, str], ...]  # (name, id)
    layout: object  # OutputLayout -- for relative paths; not itself reported
    results: Tuple[object, ...]  # ItemResult
    linked: Tuple[object, ...] = field(default_factory=tuple)  # LinkedArchive
    walked_ids: FrozenSet[str] = frozenset()
    folders: Tuple[FolderVisit, ...] = field(default_factory=tuple)
    note_problems: Dict[str, str] = field(default_factory=dict)  # item_id -> why
    options: Dict[str, object] = field(default_factory=dict)
    metrics: Dict[str, object] = field(default_factory=dict)
    stopped: Optional[str] = None
    downloads_stopped: Optional[str] = None
    #: Items carried forward from the manifest rather than exported by this run
    #: (SPEC.md 9.2). Their results are reported like any other, and marked.
    unchanged_ids: FrozenSet[str] = frozenset()
    #: Files no current Item claims (SPEC.md 9.3), as the manifest holds them.
    orphans: Tuple[object, ...] = field(default_factory=tuple)
    #: Items that needed work but that the run ended before reaching; their
    #: results are their last exports, and are reported as such -- never as
    #: unchanged.
    not_reached_ids: FrozenSet[str] = frozenset()
    #: New Items the run ended before reaching: (item_id, name, fusion_path).
    not_reached_new: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = field(
        default_factory=tuple)
    #: The run ended because its chunk was full (SPEC.md 10.2), not by stopping.
    chunk_done: bool = False
    #: False when the run stopped while still reading the Fusion Projects. Then
    #: nothing was planned, and no folder can be said to have produced nothing.
    walk_complete: bool = True
    #: Folders, by id chain, holding Items the run ended before reaching. They
    #: may yet produce files, so they are not reported as producing nothing.
    pending_locations: FrozenSet[Tuple[str, ...]] = frozenset()
    #: How many Fusion Projects the walk had entered, for a stop while reading.
    projects_read: int = 0
    #: Per-Design measurements as plain dicts (instrumentation.sample_to_dict),
    #: in the order the Designs were exported. JSON only: the Markdown gives the
    #: summary in Measurements, and a row per Design would bury it.
    samples: Tuple[Dict[str, object], ...] = field(default_factory=tuple)
    #: The same for downloads of Untranslated Uploads.
    downloads: Tuple[Dict[str, object], ...] = field(default_factory=tuple)

    @property
    def export_target(self):
        return self.layout.export_target


# -- facts derived from the record ---------------------------------------------

def relative(path, export_target):
    """A path relative to the Export Target, so the report survives a move."""
    try:
        return os.path.relpath(path, export_target)
    except ValueError:  # another drive: leave it absolute rather than fail
        return path


def counts(results):
    by_outcome = Counter(result.outcome for result in results)
    by_kind = Counter(result.kind for result in results)
    return by_outcome, by_kind


def _order(results):
    return sorted(results, key=lambda r: (
        tuple(part.casefold() for part in r.fusion_path), r.name.casefold(),
        r.item_id))


def empty_folders(folders, results, pending=frozenset()):
    """Folders that left no trace in the output (SPEC.md section 8.2).

    A folder produced something if any written file sits at or beneath it --
    including the archive of a Design whose STEP was refused. Decided on folder
    ids, not names, since two folders may share a name. Returns
    ``(visit, direct_kinds, has_subfolders)`` per folder, ordered by path.

    ``pending`` holds the folders of Items a run ended before reaching. They and
    the folders above them are not judged: they may well produce files in the
    next run, and calling them empty would be a claim the run cannot make.
    """
    produced = set()
    for result in results:
        if result.files:
            ids = tuple(result.location_ids)
            for depth in range(1, len(ids) + 1):
                produced.add(ids[:depth])
    for ids in pending:
        ids = tuple(ids)
        for depth in range(1, len(ids) + 1):
            produced.add(ids[:depth])

    direct = {}
    for result in results:
        direct.setdefault(tuple(result.location_ids), Counter())[result.kind] += 1

    all_ids = [tuple(folder.location_ids) for folder in folders]

    found = []
    for folder in folders:
        ids = tuple(folder.location_ids)
        if ids in produced:
            continue
        has_subfolders = any(
            len(other) > len(ids) and other[:len(ids)] == ids for other in all_ids)
        found.append((folder, direct.get(ids, Counter()), has_subfolders))
    found.sort(key=lambda entry: tuple(p.casefold() for p in entry[0].fusion_path))
    return found


def shared_names(folders):
    """Fusion locations that more than one visited folder answers to.

    Two sibling folders can share a name, so a location alone does not say which
    one is meant. Returns the set of case-folded paths that are ambiguous.
    """
    seen = Counter(tuple(p.casefold() for p in f.fusion_path) for f in folders)
    return {path for path, number in seen.items() if number > 1}


def disambiguated(visit, ambiguous):
    """A folder's location, with its id's tail when the name alone is ambiguous."""
    location = ' / '.join(visit.fusion_path)
    if tuple(p.casefold() for p in visit.fusion_path) in ambiguous:
        location += ' (one of several folders with this name; id ...{})'.format(
            visit.location_ids[-1][-8:])
    return location


def describe_contents(direct_kinds, has_subfolders):
    """'2 drawings, 1 upload', or why there is nothing to describe."""
    if direct_kinds:
        parts = []
        for kind, number in sorted(direct_kinds.items()):
            singular, plural = KIND_NOUNS.get(kind, (kind, kind))
            parts.append('{} {}'.format(number, singular if number == 1 else plural))
        return ', '.join(parts)
    if has_subfolders:
        return 'no Items, and its subfolders produced nothing either'
    return 'empty'


def report_basename(started_at):
    """``run-20261205-213000``: sortable, and legal on Windows (no colons)."""
    return 'run-{:%Y%m%d-%H%M%S}'.format(started_at)


def report_paths(metadata_dir, started_at, exists=os.path.exists):
    """The Markdown and JSON paths for a run, never reusing an existing pair.

    A second run starting in the same second gets ``_02``, then ``_03``. The
    underscore matters: it sorts after the ``.`` of the first run's name, so the
    reports still list in the order they were written. A hyphen would sort
    before it and put the second report first.
    """
    base = os.path.join(metadata_dir, report_basename(started_at))
    candidate, number = base, 2
    while exists(candidate + '.md') or exists(candidate + '.json'):
        candidate = '{}_{:02d}'.format(base, number)
        number += 1
    return candidate + '.md', candidate + '.json'


# -- Markdown -------------------------------------------------------------------

#: Characters that act as syntax inside a table cell. Escaping every punctuation
#: character would also be valid CommonMark, but the raw file must stay readable in
#: a plain text editor -- that is the point of writing Markdown at all -- and an
#: escaped slash in every Fusion location is not. Block syntax (#, -, 1.) cannot
#: start a cell, so only inline syntax needs escaping.
_MARKDOWN_SYNTAX = frozenset('\\`*_[]<>|~&')


def _text(value):
    """Free text for a cell: inline syntax escaped, newlines flattened."""
    value = ' '.join(str(value).split())  # no newlines inside a table cell
    return ''.join('\\' + ch if ch in _MARKDOWN_SYNTAX else ch for ch in value)


def _human(code):
    """An enum value as plain words: 'no_file_produced' -> 'no file produced'.
    The JSON keeps the raw value; the Markdown is for reading."""
    return _text(str(code).replace('_', ' '))


def _code(value):
    """A code span: backslashes literal, pipes escaped for tables, fenced with
    more backticks than the value itself contains."""
    value = ' '.join(str(value).split()).replace('|', '\\|')
    longest = run = 0
    for ch in value:
        run = run + 1 if ch == '`' else 0
        longest = max(longest, run)
    fence = '`' * (longest + 1)
    padding = ' ' if value.startswith('`') or value.endswith('`') else ''
    return '{0}{1}{2}{1}{0}'.format(fence, padding, value)


def _location(result_or_visit):
    return _text(' / '.join(result_or_visit.fusion_path))


def _table(header, rows):
    lines = ['| ' + ' | '.join(header) + ' |',
             '|' + '|'.join('---' for _ in header) + '|']
    lines.extend('| ' + ' | '.join(row) + ' |' for row in rows)
    return lines


def _duration(record):
    seconds = int((record.finished_at - record.started_at).total_seconds())
    return '{}:{:02d}:{:02d}'.format(seconds // 3600, seconds // 60 % 60, seconds % 60)


def _opens_text(options):
    visible = options.get('visible')
    if visible is None:
        return 'not recorded'
    how = 'visible' if visible else 'invisible'
    return ('{}, as configured. The per-run check of SPEC.md 13 is not implemented '
            'yet.'.format(how))


def render_markdown(record):
    """The human half of the pair."""
    target = record.export_target
    by_outcome, _by_kind = counts(record.results)
    ordered = _order(record.results)
    lines = ['# Fusion Exporter — Run Report', '']

    if record.stopped:
        lines += ['**Stopped early:** {}'.format(_text(record.stopped)), '']
        if not record.walk_complete:
            lines += ['It stopped while still reading the Fusion Projects, which '
                      'every run does in full before exporting anything (SPEC.md '
                      '3.2): {} folder{} in {} of {} Fusion Projects had been read. '
                      'Nothing was exported.'.format(
                          len(record.folders), '' if len(record.folders) == 1
                          else 's', record.projects_read, len(record.projects)),
                      '']
    elif record.chunk_done:
        lines += ['**Chunk finished.** This run stopped after its chunk of Designs, '
                  'as the supervisor runs it; the rest follow in the next chunk.', '']
    else:
        lines += ['**Completed.**', '']

    lines += _table(['', ''], [
        ['Started', '{:%Y-%m-%d %H:%M:%S}'.format(record.started_at)],
        ['Finished', '{:%Y-%m-%d %H:%M:%S} (took {})'.format(
            record.finished_at, _duration(record))],
        ['Hub', _text(record.hub_name)],
        ['Fusion Projects', ', '.join(_text(name) for name, _ in record.projects)],
        ['Export Target', _code(target)],
        ['Document opens', _text(_opens_text(record.options))],
        ['Downloads', _text('stopped: ' + record.downloads_stopped)
         if record.downloads_stopped else 'all attempted'],
    ])
    lines.append('')

    lines += ['## Summary', '']
    lines += _table(['Outcome', 'Items'], [
        [label, str(by_outcome.get(outcome, 0))]
        for outcome, label in OUTCOME_LABELS.items()
    ] + [['**Total**', '**{}**'.format(len(record.results))]])
    lines += ['',
              '{} of these were unchanged since an earlier run and carried forward '
              'rather than exported again (SPEC.md 9.2). {} needed work but were not '
              'reached before the run ended, and are shown as they were last '
              'exported; {} new Item{} not reached at all. {} orphaned file{} in '
              'the Export Target.'.format(
                  len(record.unchanged_ids), len(record.not_reached_ids),
                  len(record.not_reached_new),
                  ' was' if len(record.not_reached_new) == 1 else 's were',
                  len(record.orphans), '' if len(record.orphans) == 1 else 's'),
              '']

    failed = [r for r in ordered if r.outcome is Outcome.FAILED]
    lines += ['## Failed ({})'.format(len(failed)), '']
    if failed:
        lines += _table(['Fusion location', 'Name', 'Kind', 'Reason', 'Detail'], [
            [_location(r), _text(r.name), _human(r.kind),
             _human(r.failure.value) if r.failure else '', _text(r.detail)]
            for r in failed])
    else:
        lines.append('None.')
    lines.append('')

    warned = [r for r in ordered if r.outcome is Outcome.EXPORTED_WITH_WARNING]
    lines += ['## Exported with warning ({})'.format(len(warned)), '',
              'Written, but not to be trusted without reading the warning.', '']
    if warned:
        lines += _table(['Fusion location', 'Name', 'Warnings', 'Detail'], [
            [_location(r), _text(r.name),
             ', '.join(_human(w.value) for w in r.warnings), _text(r.detail)]
            for r in warned])
    else:
        lines.append('None.')
    lines.append('')

    lines += _render_reference_graph(record)

    ambiguous = shared_names(record.folders)
    if not record.walk_complete:
        # The run never planned anything, so every folder it read would look
        # empty -- the first real run reported 68 folders that way.
        lines += ['## Folders that produced nothing', '',
                  'Not judged: the run stopped before it had read every folder, so '
                  'it never planned what any folder should produce.', '']
    else:
        nothing = empty_folders(record.folders, record.results,
                                record.pending_locations)
        lines += ['## Folders that produced nothing ({})'.format(len(nothing)), '',
                  'These Fusion Folders exist but left no trace in the output '
                  '(SPEC.md 8.2).', '']
        if nothing:
            lines += _table(['Fusion location', 'Contents'], [
                [_text(disambiguated(visit, ambiguous)),
                 _text(describe_contents(kinds, subfolders))]
                for visit, kinds, subfolders in nothing])
        else:
            lines.append('None.')
        lines.append('')

    skipped = [r for r in ordered if r.outcome is Outcome.SKIPPED]
    lines += ['## Skipped ({})'.format(len(skipped)), '']
    if skipped:
        lines += _table(['Fusion location', 'Name', 'Kind', 'Reason'], [
            [_location(r), _text(r.name), _human(r.kind),
             _human(r.skip_reason.value) if r.skip_reason else '']
            for r in skipped])
    else:
        lines.append('None.')
    lines.append('')

    lines += _render_not_reached(record, ordered)
    lines += _render_orphans(record)

    lines += ['## Every Item and where it went', '',
              'The Design-to-filename mapping (SPEC.md 8.5). Paths are relative to '
              'the Export Target. "Earlier run" means the Item was unchanged and its '
              'files were left as they were.', '']
    lines += _table(['Fusion location', 'Name', 'Kind', 'Outcome', 'When', 'Files'], [
        [_location(r), _text(r.name), _human(r.kind), OUTCOME_LABELS[r.outcome],
         _when(record, r.item_id),
         '<br>'.join(_code(relative(f.path, target)) for f in r.files) or '—']
        for r in ordered])
    lines.append('')

    lines += ['## Not yet in this report', '',
              'Part of SPEC.md 11.3, but not reported by this build. An absent '
              'section here does not mean there was nothing to report.', '']
    lines += ['- {}: {}.'.format(label, why) for _key, label, why in NOT_YET_TRACKED]
    lines.append('')

    lines += ['## Measurements', '']
    lines += _table(['Measure', 'Value'], [
        [_code(key), _text(_format_metric(value))]
        for key, value in sorted(record.metrics.items())])
    lines.append('')

    lines += ['## Options', '']
    lines += _table(['Option', 'Value'], [
        [_code(key), _text(value)] for key, value in sorted(record.options.items())])
    lines.append('')
    return '\n'.join(lines)


def _when(record, item_id):
    if item_id in record.not_reached_ids:
        return 'not reached'
    if item_id in record.unchanged_ids:
        return 'earlier run'
    return 'this run'


def _render_not_reached(record, ordered):
    known = [r for r in ordered if r.item_id in record.not_reached_ids]
    total = len(known) + len(record.not_reached_new)
    lines = ['## Not reached in this run ({})'.format(total), '',
             'These needed work, but the run ended first. They are exported by the '
             'next run.', '']
    if not total:
        return lines + ['None.', '']
    rows = [[_location(r), _text(r.name),
             'last exported at version {}'.format(r.version_number)] for r in known]
    rows += [[_text(' / '.join(path)), _text(name), 'never exported']
             for _item_id, name, path in sorted(
                 record.not_reached_new,
                 key=lambda n: (tuple(p.casefold() for p in n[2]), n[1].casefold()))]
    return lines + _table(['Fusion location', 'Name', 'State on disk'], rows) + ['']


def _render_orphans(record):
    lines = ['## Orphans ({})'.format(len(record.orphans)), '',
             'Files in the Export Target that no current Item claims: the Design '
             'was deleted, renamed or moved in Fusion. Left in place, never deleted '
             '(SPEC.md 9.3). Delete them yourself once you no longer need them.', '']
    if not record.orphans:
        return lines + ['None.', '']
    lines += _table(['File', 'Was', 'Why', 'Since'], [
        [_code(orphan.path), _text(orphan.name), _human(orphan.reason),
         _text(orphan.since)]
        for orphan in sorted(record.orphans, key=lambda o: o.path.casefold())])
    return lines + ['']


def _format_metric(value):
    if isinstance(value, float):
        return '{:.3f}'.format(value)
    if isinstance(value, dict):  # e.g. download_forms: "file 3, folder 1"
        return ', '.join('{} {}'.format(k, v) for k, v in sorted(value.items())) \
            or 'none'
    return 'n/a' if value is None else str(value)


def _render_reference_graph(record):
    target = record.export_target
    results_by_id = {r.item_id: r for r in record.results}
    linked = sorted(record.linked, key=lambda e: (
        tuple(p.casefold() for p in e.result.fusion_path), e.result.name.casefold()))

    lines = ['## Reference Graph ({})'.format(len(linked)), '',
             'Linked Designs reference other designs instead of containing their '
             'geometry, so their Fusion Archives hold references only (SPEC.md 7.3). '
             'Each is listed with where its referenced designs ended up.', '']
    if not linked:
        return lines + ['None.', '']

    for entry in linked:
        result = entry.result
        lines.append('### {} / {}'.format(_location(result), _text(result.name)))
        lines.append('')
        archive = next((f for f in result.files if f.path.lower().endswith(
            record.layout.archive_extension.lower())), None)
        step = next((f for f in result.files if f.path.lower().endswith(
            record.layout.step_extension.lower())), None)
        lines.append('- Archive (references only): {}'.format(
            _code(relative(archive.path, target)) if archive else 'not written'))
        lines.append('- Complete geometry (STEP): {}'.format(
            _code(relative(step.path, target)) if step else 'not written'))
        note = note_path_for(result, record.layout)
        if note is None:
            lines.append('- Links-only note: none needed, no archive was written')
        elif result.item_id in record.note_problems:
            lines.append('- Links-only note: **not written** — {}'.format(
                _text(record.note_problems[result.item_id])))
        else:
            lines.append('- Links-only note: {}'.format(_code(relative(note, target))))
        lines.append('')

        if entry.children is None:
            lines += ['References could not be listed.', '']
            continue
        if not entry.children:
            lines += ['No references reported by Fusion.', '']
            continue
        rows = []
        for child in sorted(entry.children, key=lambda c: (c.name.casefold(), c.item_id)):
            status, path, reason, is_linked = child_status(
                child, results_by_id, record.walked_ids, record.layout)
            if status == ChildStatus.EXPORTED:
                where = _code(path) + (' (itself references-only)' if is_linked else '')
            elif status == ChildStatus.NOT_EXPORTED:
                where = 'not exported: {}'.format(_human(reason))
            elif status == ChildStatus.NOT_REACHED:
                where = 'not reached in this run'
            else:
                where = 'not part of this export'
            rows.append([_text(child.name), where])
        lines += _table(['Referenced design', 'Where it is'], rows)
        lines.append('')
    return lines


# -- JSON -----------------------------------------------------------------------

def to_data(record):
    """The machine half of the pair, as plain data. Same facts, no prose."""
    target = record.export_target
    by_outcome, by_kind = counts(record.results)
    results_by_id = {r.item_id: r for r in record.results}

    items = []
    for result in _order(record.results):
        item = result.to_dict()
        item['files'] = [dict(f, path=relative(f['path'], target))
                         for f in item['files']]
        item['unchanged'] = result.item_id in record.unchanged_ids
        item['not_reached'] = result.item_id in record.not_reached_ids
        items.append(item)

    graph = []
    for entry in record.linked:
        result = entry.result
        note = note_path_for(result, record.layout)
        children = None
        if entry.children is not None:
            children = []
            for child in entry.children:
                status, path, reason, is_linked = child_status(
                    child, results_by_id, record.walked_ids, record.layout)
                children.append({'item_id': child.item_id, 'name': child.name,
                                 'status': status, 'path': path, 'reason': reason,
                                 'is_linked': is_linked})
        graph.append({
            'item_id': result.item_id, 'name': result.name,
            'fusion_path': list(result.fusion_path),
            'files': [relative(f.path, target) for f in result.files],
            'note': relative(note, target) if note else None,
            'note_problem': record.note_problems.get(result.item_id),
            'children': children,
        })

    return {
        'schema': SCHEMA_VERSION,
        'started_at': record.started_at.isoformat(),
        'finished_at': record.finished_at.isoformat(),
        'duration_seconds': (record.finished_at - record.started_at).total_seconds(),
        'completed': record.stopped is None and not record.chunk_done,
        'chunk_done': record.chunk_done,
        'not_reached_new': [{'item_id': item_id, 'name': name,
                             'fusion_path': list(path)}
                            for item_id, name, path in record.not_reached_new],
        'stopped': record.stopped,
        'downloads_stopped': record.downloads_stopped,
        'hub': {'name': record.hub_name, 'id': record.hub_id},
        'projects': [{'name': name, 'id': pid} for name, pid in record.projects],
        'export_target': target,
        'options': dict(record.options),
        'metrics': dict(record.metrics),
        'counts': {
            'by_outcome': {o.value: by_outcome.get(o, 0) for o in OUTCOME_LABELS},
            'by_kind': dict(sorted(by_kind.items())),
            'total': len(record.results),
            'unchanged': len(record.unchanged_ids),
            'not_reached': len(record.not_reached_ids) + len(record.not_reached_new),
        },
        'items': items,
        'reference_graph': graph,
        'walk_complete': record.walk_complete,
        'folders_read': len(record.folders),
        'projects_read': record.projects_read,
        # null when the walk was cut short: unknown, never an empty list.
        'empty_folders': None if not record.walk_complete else [
            {'fusion_path': list(visit.fusion_path),
             'location_ids': list(visit.location_ids),
             'direct_items': dict(sorted(kinds.items())),
             'has_subfolders': subfolders}
            for visit, kinds, subfolders in empty_folders(
                record.folders, record.results, record.pending_locations)
        ],
        'orphans': [o.to_dict() for o in sorted(record.orphans, key=lambda o: o.path)],
        'not_yet_tracked': [key for key, _label, _why in NOT_YET_TRACKED],
        'samples': [dict(sample) for sample in record.samples],
        'downloads': [dict(sample) for sample in record.downloads],
    }


def render_json(record):
    return json.dumps(to_data(record), indent=2, ensure_ascii=False)

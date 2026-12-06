"""The note that travels with a references-only archive (SPEC.md section 7.3).

A Linked Design's Fusion Archive holds references to other designs, not their
geometry (section 3.4). It looks exactly like a backup and is not one. The Run
Report says so, but a Run Report gets separated from the tree it describes; a note
in the same folder as the archive does not. So every Format Folder holding such an
archive gets one plain-text note naming each one and saying where its geometry
actually is.

"Where its geometry is" depends on how the referenced designs fared, and a child
can come later in the traversal than its parent. Notes are therefore rendered
once, at the end of a run, from the run's own results.

Children are matched to their exports by item id. If Fusion were to report child
ids that differ from the ids the traversal saw, every child would read "not part of
this export" -- a visible failure, never a silently wrong path.
"""

import os
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from .items import ItemKind
from .paths import LINKS_ONLY_NOTE_FILENAME

RULE = '-' * 78

#: Child names are padded to align their paths, up to this width.
MAX_NAME_COLUMN = 40

HEADER = """\
REFERENCES-ONLY FUSION ARCHIVES IN THIS FOLDER

The .f3d files listed below belong to Linked Designs: assemblies that reference
other designs instead of containing their geometry. Fusion can only export such a
design as an archive of the references, not of the referenced geometry, so these
files are NOT self-contained backups. Opened on their own, they cannot rebuild the
assembly.

The geometry is not necessarily lost. Each referenced design is exported in its
own right wherever it can be, and the list under each archive says where each one
ended up -- or why it is missing. Where a STEP file was written beside an archive,
it carries the complete assembly.

Paths are relative to the export root. The record of the run that wrote this note
is in the _fusion-exporter folder at the export root.
"""


@dataclass(frozen=True)
class ChildReference:
    """One design a Linked Design references, as Fusion reported it."""

    item_id: str
    name: str


@dataclass(frozen=True)
class LinkedArchive:
    """A Linked Design's result, and the children it references.

    ``children`` is None when Fusion could not list them, which the note says
    rather than pretending there were none.
    """

    result: object  # ItemResult
    children: Optional[Tuple[ChildReference, ...]]


def _file_with_extension(result, extension):
    if result is None:
        return None
    for written in result.files:
        if written.path.lower().endswith(extension.lower()):
            return written
    return None


class ChildStatus:
    """Where a referenced design ended up. Plain strings, so they serialise as-is."""

    EXPORTED = 'exported'
    NOT_EXPORTED = 'not_exported'
    NOT_REACHED = 'not_reached'
    OUTSIDE_EXPORT = 'outside_export'


def child_status(child, results_by_id, walked_ids, layout):
    """Return ``(status, path, reason, is_linked)`` for one referenced design.

    ``path`` is the child's archive relative to the Export Target when it was
    exported. ``reason`` explains a NOT_EXPORTED child. Shared by the links-only
    note, which words it, and the Run Report, which records it as data.
    """
    result = results_by_id.get(child.item_id)
    if result is None:
        status = (ChildStatus.NOT_REACHED if child.item_id in walked_ids
                  else ChildStatus.OUTSIDE_EXPORT)
        return status, None, None, False

    is_linked = result.kind == ItemKind.LINKED_DESIGN.value
    archive = _file_with_extension(result, layout.archive_extension)
    if archive is None:
        reason = result.failure.value if result.failure else result.outcome.value
        return ChildStatus.NOT_EXPORTED, None, reason, is_linked
    return (ChildStatus.EXPORTED,
            os.path.relpath(archive.path, layout.export_target), None, is_linked)


def describe_child(child, results_by_id, walked_ids, layout):
    """Where a referenced design's geometry ended up, in words."""
    status, path, reason, is_linked = child_status(
        child, results_by_id, walked_ids, layout)
    if status == ChildStatus.NOT_REACHED:
        return 'not reached in this run'
    if status == ChildStatus.OUTSIDE_EXPORT:
        return 'not part of this export (outside the selected Fusion Projects)'
    if status == ChildStatus.NOT_EXPORTED:
        return 'not exported in this run ({}) -- see the run record'.format(
            reason.replace('_', ' '))
    return path + ('  (itself references-only)' if is_linked else '')


def _render_archive(entry, archive, results_by_id, walked_ids, layout):
    lines = [os.path.basename(archive.path)]

    step = _file_with_extension(entry.result, layout.step_extension)
    if step is not None:
        lines.append('  complete geometry: {}'.format(
            os.path.relpath(step.path, layout.export_target)))
    else:
        lines.append('  complete geometry: no STEP file was written for this '
                     'design -- see the run record')

    if entry.children is None:
        lines.append('  references: could not be listed -- see the run record')
    elif not entry.children:
        lines.append('  references: none reported by Fusion')
    else:
        lines.append('  references:')
        ordered = sorted(entry.children, key=lambda c: (c.name.casefold(), c.item_id))
        width = min(max(len(c.name) for c in ordered), MAX_NAME_COLUMN)
        for child in ordered:
            lines.append('    {:<{width}}  {}'.format(
                child.name, describe_child(child, results_by_id, walked_ids, layout),
                width=width))
    return lines


def note_path_for(result, layout):
    """Where the note for this Linked Design's archive goes, or None if no
    archive was written."""
    archive = _file_with_extension(result, layout.archive_extension)
    if archive is None:
        return None
    return os.path.join(os.path.dirname(archive.path), LINKS_ONLY_NOTE_FILENAME)


def notes_for(linked, results_by_id, walked_ids, layout, written_at):
    """Render every note a run should write. Returns ``{note_path: text}``.

    Only archives that were actually written get a note: a Linked Design whose
    export failed left no misleading file behind, so there is nothing to warn
    about. Notes are grouped by the folder holding the archives, and their
    contents are ordered by name so a re-run writes an identical note.
    """
    by_folder = {}  # type: Dict[str, list]
    for entry in linked:
        archive = _file_with_extension(entry.result, layout.archive_extension)
        if archive is None:
            continue
        folder = os.path.dirname(archive.path)
        by_folder.setdefault(folder, []).append((entry, archive))

    notes = {}
    for folder, entries in by_folder.items():
        entries.sort(key=lambda pair: os.path.basename(pair[1].path).casefold())
        lines = [HEADER, 'Written {} by Fusion Exporter.'.format(written_at), '']
        for entry, archive in entries:
            lines.append(RULE)
            lines.append('')
            lines.extend(_render_archive(
                entry, archive, results_by_id, walked_ids, layout))
            lines.append('')
        notes[os.path.join(folder, LINKS_ONLY_NOTE_FILENAME)] = '\n'.join(lines)
    return notes

"""Turning what happened to one Design into exactly one Outcome (SPEC.md 11.1).

Inputs are the inspection decision and the export attempts actually made; output is
one ItemResult. This used to live in the runner, on the Fusion side, where nothing
could test it. It moved here when inspection added enough branches to make it worth
arguing about.

Precedence, most serious first:

1. An export that was attempted and left no usable file. Unexpected, so it leads.
2. A STEP export refused by inspection. Expected, but still a missing file.
3. Warnings -- written, but not to be trusted (no solid bodies, hidden components
   omitted, references-only archive).
4. A clean export.

Inspection notes always travel in ``detail``, whatever the outcome, so a reader
never has to wonder what was checked.
"""

from .items import ItemKind
from .outcomes import Failure, ItemResult, Outcome, Warning_


def _join(parts):
    return '; '.join(part for part in parts if part)


def compose(kind, decision, attempts, **identity):
    """Return the ItemResult for one Design.

    ``identity`` carries item_id, name, fusion_path and version_number. ``kind``
    is the ItemKind; its string form is recorded.
    """
    identity = dict(identity, kind=kind.value)
    attempts = list(attempts)
    files = tuple(a.written_file for a in attempts if a.written_file)
    notes = list(decision.notes)

    if not attempts:
        return ItemResult(
            outcome=Outcome.FAILED, failure=Failure.NO_FILE_PRODUCED,
            detail=_join(['no export was attempted'] + notes), files=files,
            **identity)

    failed = [a for a in attempts if a.written_file is None]
    if failed:
        first = failed[0]
        reason = '{}: {}'.format(
            first.output_format.folder_name,
            first.error or 'no usable file at {} (call returned {!r})'.format(
                first.expected_path, first.call_returned))
        return ItemResult(
            outcome=Outcome.FAILED,
            failure=(Failure.EXPORT_RAISED if first.error
                     else Failure.NO_FILE_PRODUCED),
            detail=_join([reason] + notes), files=files, **identity)

    if decision.failure is not None:
        return ItemResult(
            outcome=Outcome.FAILED, failure=decision.failure,
            detail=_join(notes), files=files, **identity)

    warnings = list(decision.warnings)
    if kind is ItemKind.LINKED_DESIGN:
        # The archive holds references, not geometry (SPEC.md section 3.4, 7.3).
        warnings.append(Warning_.ARCHIVE_REFERENCES_ONLY)
        notes.append('archive contains references only')

    if warnings:
        return ItemResult(
            outcome=Outcome.EXPORTED_WITH_WARNING, warnings=tuple(warnings),
            detail=_join(notes), files=files, **identity)

    return ItemResult(outcome=Outcome.EXPORTED, detail=_join(notes), files=files,
                      **identity)


def compose_passthrough(attempt, **identity):
    """Return the ItemResult for an Untranslated Upload (SPEC.md section 7.4).

    Much simpler than a Design: there is no inspection and only one file. Either
    the original's bytes reached their final path or they did not.
    """
    identity = dict(identity, kind=ItemKind.UNTRANSLATED_UPLOAD.value)
    if attempt.written_file is not None:
        return ItemResult(outcome=Outcome.EXPORTED,
                          files=(attempt.written_file,), **identity)
    return ItemResult(
        outcome=Outcome.FAILED, failure=Failure.DOWNLOAD_FAILED,
        detail=attempt.error or 'no usable file at {} (call returned {!r})'.format(
            attempt.expected_path, attempt.call_returned),
        **identity)

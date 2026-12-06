"""Copying an Untranslated Upload byte-for-byte (SPEC.md section 7.4).

Uses ``DataFile.download``, which Autodesk documents as working for non-Fusion data
and failing for Fusion designs -- exactly the split this tool needs. Called with no
handler, which makes it synchronous: the call returns once the file is complete.
No document is opened, so these are the cheapest Items in a run.

The documentation does not say whether the path argument names the file to write
or the folder to write into (SPEC.md section 14.8). Rather than guess, the download
goes into a fresh staging area: first with a file path, and if that leaves nothing
behind, with the area itself as a folder. Whichever form works, core.staging finds
the one file and moves it into place atomically. Once the fixture settles which
form is right, the fallback can go.

Which form worked is recorded (``form_used``), counted in the Run Report's
measurements as ``download_forms``, and summarised by the tuning report, so a real
run settles the question instead of leaving it to be noticed.
"""

import os

from ..core import staging
from ..core.outcomes import ExportAttempt
from ..core.paths import OutputFormat


def _download(data_file, path):
    """One synchronous download attempt. Returns ``(call_returned, error)``."""
    try:
        return data_file.download(path, None), None
    except Exception as error:
        return None, '{}: {}'.format(type(error).__name__, error)


def _failure(form, returned, error):
    return '{}: {}'.format(form, error or 'returned {!r}'.format(returned))


FILE_FORM = 'file'
FOLDER_FORM = 'folder'


def form_used(attempt):
    """Which reading of the path produced the file: FILE_FORM, FOLDER_FORM, or
    None if neither did."""
    if attempt.written_file is None or not attempt.requested_path:
        return None
    if attempt.requested_path.endswith(os.sep):
        return FOLDER_FORM
    return FILE_FORM


def download(data_file, layout, segments, stem, extension):
    """Fetch one upload's bytes to its place under ``original``. Returns ExportAttempt.

    A download counts only if the call returned True without raising *and* left
    exactly one non-empty file. Anything a failed attempt leaves behind is a
    partial file by definition and is never promoted: the export rule that the
    return value is not trusted (SPEC.md section 3.8) cuts one way only here.
    A True with no file is still a failure; a False with a file is not a success.
    """
    expected_path = layout.expected_path(
        segments, OutputFormat.ORIGINAL, stem, original_extension=extension)

    try:
        area = staging.new_area(layout.staging_root())
    except OSError as error:
        return ExportAttempt(OutputFormat.ORIGINAL, expected_path, expected_path,
                             None, 'could not create staging area: {}'.format(error),
                             None)

    try:
        file_target = staging.staged_path(area, expected_path, layout.is_too_long)
        if file_target is None:
            return ExportAttempt(OutputFormat.ORIGINAL, expected_path, expected_path,
                                 None, 'the staging path would exceed the path limit',
                                 None)

        problems = []
        found = None
        returned = None
        requested = file_target

        # The path read as the file to write...
        returned, error = _download(data_file, file_target)
        if returned is True and error is None:
            found, problem = staging.locate_single_file(area)
            if found is None:
                problems.append('as a file path: {}'.format(problem))
        else:
            problems.append(_failure('as a file path', returned, error))

        # ...and, failing that, as the folder to write into. Whatever the first
        # attempt left behind is suspect, so the area is emptied first.
        if found is None:
            staging.empty(area)
            # Recorded with a trailing separator, so form_used() can tell it
            # from the file form without knowing where the area was.
            requested = os.path.join(area, '')
            returned, error = _download(data_file, area)
            if returned is True and error is None:
                found, problem = staging.locate_single_file(area)
                if found is None:
                    problems.append('as a folder: {}'.format(problem))
            else:
                problems.append(_failure('as a folder', returned, error))

        written = None
        if found is not None:
            try:
                written = staging.promote(found, expected_path)
                if written is None:
                    problems.append('the download was empty')
            except OSError as move_error:
                problems.append('could not move the download into place: {}'.format(
                    move_error))

        return ExportAttempt(OutputFormat.ORIGINAL, requested, expected_path,
                             returned, None if written else '; '.join(problems),
                             written)
    finally:
        staging.discard(area)

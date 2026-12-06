"""Landing files safely before they reach their final path (SPEC.md 7.4, 7.6).

Every download and every export goes into its own fresh area under the staging
root, is located and checked there, and is then moved into place with a single
atomic rename. Three things follow:

* A file interrupted part-way -- a crash, a watchdog kill -- never leaves a
  half-written file at the final path, where the next run would mistake it for a
  complete one.
* A file left at the final path by an *earlier* run can never be mistaken for this
  run's output. Without staging, an export that silently writes nothing would be
  "verified" by the previous run's file (SPEC.md section 3.8).
* The tool does not need to know whether ``DataFile.download`` treats its path as
  the file to write or the folder to write into. The documentation does not say
  (SPEC.md section 14.8). Whatever single file appears in the area is the download.

No Fusion here: this is filesystem work, and it is tested as such.
"""

import os
import shutil
import tempfile

from .outcomes import WrittenFile


#: Used in a staging area only when the real filename would not fit.
SHORT_STEM = 'staged'


def new_area(staging_root):
    """A fresh, empty directory for one download or export."""
    os.makedirs(staging_root, exist_ok=True)
    return tempfile.mkdtemp(prefix='s-', dir=staging_root)


def staged_path(area, final_path, is_too_long):
    """Where to write a file inside ``area`` before promoting it to ``final_path``.

    The real filename when it fits, because a STEP file records its own name in
    its header and staging must not change what is written. A short name when the
    real one would push the staging path past the limit -- the staging area can sit
    deeper than a shallow destination, so a path that fits at its destination may
    not fit here. None if even the short name does not fit.
    """
    name = os.path.basename(final_path)
    candidate = os.path.join(area, name)
    if not is_too_long(candidate):
        return candidate
    extension = os.path.splitext(name)[1]
    candidate = os.path.join(area, SHORT_STEM + extension)
    return None if is_too_long(candidate) else candidate


def empty(area):
    """Remove everything inside ``area``, keeping the directory itself."""
    for name in os.listdir(area):
        path = os.path.join(area, name)
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            try:
                os.unlink(path)
            except OSError:
                pass


def retire(path, export_target, superseded_root):
    """Move a file the Design can no longer produce out of the output tree.

    Nothing is deleted (SPEC.md section 1.1): the file moves to the superseded
    area at the same relative path, numbered if an earlier one is already there.
    Returns where it went.
    """
    destination = os.path.join(
        superseded_root, os.path.relpath(path, export_target))
    candidate, number = destination, 1
    while os.path.exists(candidate):
        candidate = '{}.{}'.format(destination, number)
        number += 1
    os.makedirs(os.path.dirname(candidate), exist_ok=True)
    os.replace(path, candidate)
    return candidate


def clear(staging_root):
    """Remove anything a crashed or killed run left behind. Returns how many."""
    if not os.path.isdir(staging_root):
        return 0
    removed = 0
    for name in os.listdir(staging_root):
        path = os.path.join(staging_root, name)
        try:
            if os.path.isdir(path):
                shutil.rmtree(path)
            else:
                os.unlink(path)
            removed += 1
        except OSError:
            pass
    return removed


def locate_single_file(area):
    """The one regular file anywhere under ``area``.

    Returns ``(path, None)`` on success, or ``(None, problem)``. Searching
    recursively is what makes the file-or-folder ambiguity harmless: if the path
    was taken as a folder, the file is simply one level further down.
    """
    found = []
    for base, _dirs, names in os.walk(area):
        found.extend(os.path.join(base, name) for name in names)
    if len(found) == 1:
        return found[0], None
    if not found:
        return None, 'nothing was downloaded'
    return None, 'the download produced {} files, expected one: {}'.format(
        len(found), ', '.join(sorted(os.path.basename(f) for f in found)))


def promote(found, expected_path):
    """Move a located download to its final path, atomically. Returns WrittenFile.

    Returns None for an empty file. A zero-byte upload is conceivable, but
    indistinguishable from a download that silently produced nothing, and the
    cost of treating it as a failure is one retry on the next run.
    """
    if os.path.getsize(found) <= 0:
        return None
    os.makedirs(os.path.dirname(expected_path), exist_ok=True)
    os.replace(found, expected_path)
    return WrittenFile(path=expected_path, size=os.path.getsize(expected_path))


def discard(area):
    """Remove one download area, whatever is left in it."""
    shutil.rmtree(area, ignore_errors=True)


def retire_if_present(path, export_target, superseded_root):
    """Retire ``path`` if an earlier run left it there. Returns a note, or None.

    Used when a Design can no longer produce a file it produced before -- its
    STEP refused or skipped (SPEC.md section 7.2) -- so that the old file stops
    sitting in the output looking current. Failure to move it is reported in the
    note, never raised: the Item's outcome is already decided.
    """
    if not os.path.isfile(path):
        return None
    name = os.path.basename(path)
    try:
        where = retire(path, export_target, superseded_root)
    except OSError as error:
        return ('{} from an earlier run no longer matches this Design and could '
                'not be moved aside: {}'.format(name, error))
    return '{} from an earlier run no longer matches this Design; moved to {}'.format(
        name, os.path.relpath(where, export_target))

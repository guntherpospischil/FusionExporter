"""Writing the tool's own files so that a reader never sees half of one.

Shared by the manifest, which the supervisor reads as a heartbeat while the add-in
writes it (SPEC.md section 10.3), and by the links-only notes (section 7.3), which
a person may open at any time. Both are written to a temporary file in the same
directory and moved into place with one atomic rename.
"""

import os
import tempfile


def write_text_atomically(path, text, encoding='utf-8'):
    """Replace ``path`` with ``text`` in one step; no partial file is ever visible."""
    directory = os.path.dirname(path) or '.'
    os.makedirs(directory, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode='w', encoding=encoding, dir=directory,
        prefix='.{}-'.format(os.path.basename(path)), suffix='.tmp', delete=False)
    try:
        with handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(handle.name, path)
    except BaseException:
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise

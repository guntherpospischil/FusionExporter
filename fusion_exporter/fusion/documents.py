"""Opening and closing documents (SPEC.md section 3.1, 3.9, 13).

Two rules are non-negotiable and both come from the platform:

* Close with ``saveChanges=False``. Passing True raises a modal prompt when the
  document is modified, which hangs an unattended run (SPEC.md section 3.9).
* Never close inside a command's event handlers -- closing is unsupported there.
  The export loop therefore runs outside any command handler (SPEC.md section 4.2).

Documents are opened invisibly. That is measured as safe, structurally and
functionally (SPEC.md section 14.1); the per-run re-verification described in
SPEC.md section 13 is not part of the M1 skeleton.
"""

import adsk.fusion


def open_design(app, data_file, visible=False):
    """Open a DataFile and return ``(document, design)``.

    Returns ``(None, None)`` if the open failed, and ``(document, None)`` if it
    opened but exposed no Design product -- which is how a Drawing or an
    electronics document would present if one reached here.
    """
    document = app.documents.open(data_file, visible)
    if not document:
        return None, None

    design = adsk.fusion.Design.cast(
        document.products.itemByProductType('DesignProductType'))
    return document, design


def close_quietly(document):
    """Close without saving. Returns None once closed, otherwise why not.

    A failure to close is not worth failing an Item over: the supervisor restarts
    Fusion every chunk anyway (SPEC.md section 10.2), so a leaked document costs
    memory until the next restart rather than correctness. But it is never
    silent: the runner counts and logs every one. An earlier version swallowed
    them, so a run in which every close failed -- the failure SPEC.md 14.9 is
    about -- would have produced exactly the same report as one in which none did.

    ``Document.close`` returns a bool; False is a failure as much as raising is.
    """
    if not document:
        return None
    try:
        closed = document.close(False)
    except Exception as error:
        return '{}: {}'.format(type(error).__name__, error)
    if closed is False:
        return 'Document.close returned False'
    return None

"""Fusion's progress dialog, driven by runner.run's hooks (SPEC.md section 11.4).

Every rule here comes from the platform research:

* the cancel button is hidden unless ``isCancelButtonShown`` is set;
* ``show`` must be called with a delay of 0 -- a non-zero delay has a reported,
  unresolved bug that can leave the dialog visible for good;
* cancellation is read from ``wasCancelled``, and only between Items, so it never
  lands part-way through an export.

The message is a template: ``%v``, ``%m`` and ``%p`` are the dialog's own
placeholders. A Design named "50% scale" must not be read as one, so a percent
sign in a name is replaced with the full-width sign, which looks the same and
means nothing to the dialog.

Imports nothing from Fusion: the dialog is handed in, so this is testable.
"""

TITLE = 'Fusion Exporter'
CANCEL_TEXT = 'Stop after this Item'


def harmless(text):
    return str(text).replace('%', '％')


class DialogProgress:
    """Adapts a ProgressDialog to ``progress(done, total, message)`` and
    ``should_cancel()``."""

    def __init__(self, dialog, title=TITLE):
        self.dialog = dialog
        self.title = title
        self.shown = False
        self.maximum = None
        dialog.isCancelButtonShown = True
        dialog.cancelButtonText = CANCEL_TEXT
        dialog.isBackgroundTranslucent = False

    def update(self, done, total, message):
        if total is None:
            # Walking: the amount of work is not known yet.
            maximum, value = 1, 0
            text = harmless(message)
        else:
            maximum = max(int(total), 1)
            value = min(int(done), maximum)
            text = '%v of %m -- ' + harmless(message)

        if not self.shown:
            self.dialog.show(self.title, text, 0, maximum, 0)  # delay 0, always
            self.shown = True
        else:
            if maximum != self.maximum:
                self.dialog.maximumValue = maximum
            self.dialog.message = text
        self.maximum = maximum
        self.dialog.progressValue = value

    def cancelled(self):
        """Whether Cancel was pressed. Only meaningful while the dialog shows."""
        if not self.shown:
            return False
        try:
            return bool(self.dialog.wasCancelled)
        except Exception:
            return False

    def close(self):
        if self.shown:
            try:
                self.dialog.hide()
            except Exception:
                pass
            self.shown = False

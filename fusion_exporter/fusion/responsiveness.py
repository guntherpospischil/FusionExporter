"""Handing control back to Fusion so its UI stays alive (SPEC.md section 11.4).

This module exists to hold a documented contradiction in one place.

Autodesk's threading page states that Fusion "does support a doEvents function which
temporarily returns control back to Fusion", and in the next breath that "it's not
appropriate to use this in a long term loop and will likely result in Fusion
crashing at some point". The recommended alternative is a worker thread raising
custom events -- but the same page forbids calling any Fusion API function from a
worker thread, and every step of this tool's loop is a Fusion API call. There is
therefore no officially supported pattern for the loop this tool needs.

So: yield, because the alternative is an application that appears hung for hours,
but yield as rarely as the job allows -- once per Fusion Folder during traversal and
once per Design during export, never inside a tighter loop -- and keep it switchable,
because it is the one call Autodesk explicitly predicts will eventually crash. The
supervisor's restart cycle (SPEC.md section 10) is what makes that survivable.

The import is deliberately lazy so that this module, and its policy, can be tested
outside Fusion.
"""


def yield_to_ui(enabled=True, do_events=None):
    """Let Fusion repaint and notice input. Returns whether the yield happened.

    ``do_events`` is for tests; in Fusion it defaults to ``adsk.doEvents``.
    Failures are swallowed: a yield that does not happen costs responsiveness, and
    failing a Design over it would be absurd.
    """
    if not enabled:
        return False

    if do_events is None:
        import adsk  # lazy: keeps this module importable without Fusion
        do_events = adsk.doEvents

    try:
        do_events()
        return True
    except Exception:
        return False


class YieldCounter:
    """Yields, and counts how often -- so a run can report its own exposure.

    Autodesk's warning is about accumulated calls in a long loop, so the count is
    worth having in the Run Report rather than being invisible.
    """

    def __init__(self, enabled=True, do_events=None):
        self.enabled = enabled
        self.count = 0
        self._do_events = do_events

    def __call__(self):
        if yield_to_ui(self.enabled, self._do_events):
            self.count += 1
            return True
        return False

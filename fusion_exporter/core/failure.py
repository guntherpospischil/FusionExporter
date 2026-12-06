"""Telling a bad Design from a broken run (SPEC.md section 11.2).

Per-Item failures never stop a run. A run stops immediately on a systemic failure:
one meaning nothing further will succeed. Without this distinction a sign-out at
Design 50 of 2000 would produce 1950 further failures before reporting anything.
"""

import enum
from typing import Optional

from .outcomes import Outcome

DEFAULT_THRESHOLD = 10


class SystemicCondition(enum.Enum):
    """Conditions the Fusion or OS side reports in; none is inferable from counts."""

    TARGET_UNWRITABLE = 'target_unwritable'
    DISK_FULL = 'disk_full'
    SIGNED_OUT = 'signed_out'
    CONSECUTIVE_FAILURES = 'consecutive_failures'


class SystemicFailureDetector:
    """Watches the stream of Outcomes for evidence that the run is over.

    Counts only genuine failures. A Skipped Item is not a failure -- a project of
    nothing but drawings would otherwise look like a catastrophe -- and neither is
    an export that was written with a warning.
    """

    def __init__(self, threshold=DEFAULT_THRESHOLD):
        if threshold < 1:
            raise ValueError('threshold must be at least 1')
        self.threshold = threshold
        self.consecutive_failures = 0
        self._condition = None  # type: Optional[SystemicCondition]
        self._detail = ''

    def note_outcome(self, outcome):
        """Record one Item's Outcome."""
        if outcome is Outcome.FAILED:
            self.consecutive_failures += 1
            if (self.consecutive_failures >= self.threshold
                    and self._condition is None):
                self._condition = SystemicCondition.CONSECUTIVE_FAILURES
                self._detail = '{} consecutive failures'.format(
                    self.consecutive_failures)
        elif outcome in (Outcome.EXPORTED, Outcome.EXPORTED_WITH_WARNING):
            self.consecutive_failures = 0
        # Outcome.SKIPPED neither counts nor clears: a long stretch of drawings
        # should not mask a failure run that resumes after it.

    def note_condition(self, condition, detail=''):
        """Record a condition observed directly, such as the volume filling."""
        if self._condition is None:
            self._condition = condition
            self._detail = detail

    @property
    def tripped(self):
        return self._condition is not None

    @property
    def condition(self):
        return self._condition

    @property
    def reason(self):
        if self._condition is None:
            return ''
        if self._detail:
            return '{}: {}'.format(self._condition.value, self._detail)
        return self._condition.value

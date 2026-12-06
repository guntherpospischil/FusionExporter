"""SPEC.md section 11.2 -- a bad Design versus a broken run."""

import unittest

from fusion_exporter.core.failure import (
    SystemicCondition, SystemicFailureDetector)
from fusion_exporter.core.outcomes import Outcome


class ConsecutiveFailures(unittest.TestCase):

    def test_a_few_failures_do_not_stop_the_run(self):
        detector = SystemicFailureDetector(threshold=10)
        for _ in range(9):
            detector.note_outcome(Outcome.FAILED)
        self.assertFalse(detector.tripped)

    def test_the_threshold_trips_it(self):
        detector = SystemicFailureDetector(threshold=10)
        for _ in range(10):
            detector.note_outcome(Outcome.FAILED)
        self.assertTrue(detector.tripped)
        self.assertIs(detector.condition, SystemicCondition.CONSECUTIVE_FAILURES)
        self.assertIn('10', detector.reason)

    def test_a_success_resets_the_count(self):
        detector = SystemicFailureDetector(threshold=3)
        detector.note_outcome(Outcome.FAILED)
        detector.note_outcome(Outcome.FAILED)
        detector.note_outcome(Outcome.EXPORTED)
        detector.note_outcome(Outcome.FAILED)
        detector.note_outcome(Outcome.FAILED)
        self.assertFalse(detector.tripped)

    def test_a_warned_export_also_resets_the_count(self):
        # A file was written; whatever is wrong with it, the pipeline works.
        detector = SystemicFailureDetector(threshold=3)
        detector.note_outcome(Outcome.FAILED)
        detector.note_outcome(Outcome.FAILED)
        detector.note_outcome(Outcome.EXPORTED_WITH_WARNING)
        detector.note_outcome(Outcome.FAILED)
        self.assertFalse(detector.tripped)

    def test_skips_neither_count_nor_clear(self):
        # A Fusion Folder of nothing but drawings must not look like a disaster,
        # nor mask a failure run that resumes after it.
        detector = SystemicFailureDetector(threshold=3)
        for _ in range(20):
            detector.note_outcome(Outcome.SKIPPED)
        self.assertFalse(detector.tripped)

        detector.note_outcome(Outcome.FAILED)
        detector.note_outcome(Outcome.SKIPPED)
        detector.note_outcome(Outcome.FAILED)
        detector.note_outcome(Outcome.FAILED)
        self.assertTrue(detector.tripped)

    def test_threshold_must_be_positive(self):
        with self.assertRaises(ValueError):
            SystemicFailureDetector(threshold=0)


class ReportedConditions(unittest.TestCase):

    def test_a_reported_condition_trips_it_immediately(self):
        detector = SystemicFailureDetector()
        detector.note_condition(SystemicCondition.DISK_FULL, 'no space on D:')
        self.assertTrue(detector.tripped)
        self.assertIn('no space', detector.reason)

    def test_the_first_condition_wins(self):
        # The run stops on the first thing that made it hopeless; later noise
        # must not rewrite the reason.
        detector = SystemicFailureDetector()
        detector.note_condition(SystemicCondition.SIGNED_OUT)
        detector.note_condition(SystemicCondition.DISK_FULL)
        self.assertIs(detector.condition, SystemicCondition.SIGNED_OUT)

    def test_untripped_detector_has_no_reason(self):
        detector = SystemicFailureDetector()
        self.assertFalse(detector.tripped)
        self.assertIsNone(detector.condition)
        self.assertEqual(detector.reason, '')


if __name__ == '__main__':
    unittest.main()

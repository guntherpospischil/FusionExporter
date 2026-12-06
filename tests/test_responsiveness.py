"""SPEC.md section 11.4 -- the UI yield policy.

The yield itself is one Fusion call, but *when and whether* to make it is a policy
decision, and Autodesk explicitly predicts that making it too often will crash
Fusion. So the policy is testable here, with the Fusion call injected.
"""

import unittest

from fusion_exporter.fusion.responsiveness import YieldCounter, yield_to_ui


class Recorder:
    def __init__(self, raises=False):
        self.calls = 0
        self.raises = raises

    def __call__(self):
        self.calls += 1
        if self.raises:
            raise RuntimeError('Fusion said no')


class YieldToUi(unittest.TestCase):

    def test_yields_when_enabled(self):
        recorder = Recorder()
        self.assertTrue(yield_to_ui(True, recorder))
        self.assertEqual(recorder.calls, 1)

    def test_does_not_call_at_all_when_disabled(self):
        # Switchable matters: this is the call Autodesk warns will eventually
        # crash Fusion, so "off" must mean never, not "called and ignored".
        recorder = Recorder()
        self.assertFalse(yield_to_ui(False, recorder))
        self.assertEqual(recorder.calls, 0)

    def test_a_failing_yield_is_swallowed(self):
        # Losing responsiveness is not worth failing a Design over.
        recorder = Recorder(raises=True)
        self.assertFalse(yield_to_ui(True, recorder))
        self.assertEqual(recorder.calls, 1)


class Counting(unittest.TestCase):

    def test_counts_successful_yields(self):
        recorder = Recorder()
        counter = YieldCounter(enabled=True, do_events=recorder)
        for _ in range(3):
            counter()
        self.assertEqual(counter.count, 3)
        self.assertEqual(recorder.calls, 3)

    def test_disabled_counter_counts_nothing(self):
        recorder = Recorder()
        counter = YieldCounter(enabled=False, do_events=recorder)
        counter()
        self.assertEqual(counter.count, 0)
        self.assertEqual(recorder.calls, 0)

    def test_failed_yields_are_not_counted(self):
        # The count is reported as the run's exposure to the documented risk, so
        # it must count calls that actually happened.
        counter = YieldCounter(enabled=True, do_events=Recorder(raises=True))
        counter()
        self.assertEqual(counter.count, 0)


if __name__ == '__main__':
    unittest.main()

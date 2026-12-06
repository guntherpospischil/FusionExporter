"""PLAN.md M1 -- the measurement logic.

`instrumentation.py` sits in the Fusion package but imports nothing from Fusion, so
it is testable here. It is worth testing: M1 exists to replace the guessed defaults
in SPEC.md section 5.1 with observations, and a measurement that lies is worse than
no measurement.

Samples are appended directly rather than timed, so the arithmetic is deterministic.
"""

import unittest

from fusion_exporter.fusion import instrumentation as instrumentation_module
from fusion_exporter.fusion.instrumentation import (
    Instrumentation, Sample, observe, physical_memory_bytes, process_memory_bytes,
    sample_to_dict)


def sample(index, seconds, memory=None):
    return Sample(index=index, name='design-{}'.format(index), seconds=seconds,
                  memory_bytes=memory)


class Timing(unittest.TestCase):

    def test_nothing_measured_yet(self):
        instrumentation = Instrumentation()
        self.assertIsNone(instrumentation.seconds_per_design)
        self.assertIsNone(instrumentation.degradation_ratio())
        self.assertEqual(instrumentation.summary()['designs'], 0)

    def test_mean_seconds(self):
        instrumentation = Instrumentation()
        instrumentation.samples = [sample(1, 4.0), sample(2, 6.0)]
        self.assertEqual(instrumentation.seconds_per_design, 5.0)

    def test_finish_without_start_is_harmless(self):
        self.assertIsNone(Instrumentation().finish())

    def test_start_then_finish_records_a_sample(self):
        instrumentation = Instrumentation()
        instrumentation.start('Lid')
        recorded = instrumentation.finish()
        self.assertEqual(recorded.name, 'Lid')
        self.assertEqual(recorded.index, 1)
        self.assertGreaterEqual(recorded.seconds, 0.0)


class Degradation(unittest.TestCase):
    """SPEC.md section 3.5: later iterations are reported to be slower than
    earlier ones, which is what chunk_size exists to contain."""

    def test_silent_until_there_are_enough_samples(self):
        instrumentation = Instrumentation()
        instrumentation.samples = [sample(n, 1.0) for n in range(9)]
        self.assertIsNone(instrumentation.degradation_ratio(window=5))

    def test_steady_run_reports_no_slowdown(self):
        instrumentation = Instrumentation()
        instrumentation.samples = [sample(n, 5.0) for n in range(10)]
        self.assertAlmostEqual(instrumentation.degradation_ratio(window=5), 1.0)

    def test_slowdown_is_detected(self):
        instrumentation = Instrumentation()
        instrumentation.samples = (
            [sample(n, 2.0) for n in range(5)] + [sample(n, 6.0) for n in range(5)])
        self.assertAlmostEqual(instrumentation.degradation_ratio(window=5), 3.0)

    def test_a_zero_baseline_does_not_divide_by_zero(self):
        instrumentation = Instrumentation()
        instrumentation.samples = (
            [sample(n, 0.0) for n in range(5)] + [sample(n, 5.0) for n in range(5)])
        self.assertIsNone(instrumentation.degradation_ratio(window=5))


class Summary(unittest.TestCase):

    def test_reports_growth_and_peak(self):
        instrumentation = Instrumentation()
        instrumentation.samples = [
            sample(1, 1.0, memory=1_000_000),
            sample(2, 3.0, memory=4_000_000),
            sample(3, 2.0, memory=2_500_000),
        ]
        summary = instrumentation.summary()
        self.assertEqual(summary['designs'], 3)
        self.assertEqual(summary['total_seconds'], 6.0)
        self.assertEqual(summary['slowest_seconds'], 3.0)
        self.assertEqual(summary['peak_memory_bytes'], 4_000_000)
        # First to last, not peak to trough: the question is whether a long run
        # ends heavier than it started.
        self.assertEqual(summary['memory_growth_bytes'], 1_500_000)

    def test_absent_memory_readings_do_not_break_the_summary(self):
        instrumentation = Instrumentation()
        instrumentation.samples = [sample(1, 1.0), sample(2, 2.0)]
        summary = instrumentation.summary()
        self.assertIsNone(summary['peak_memory_bytes'])
        self.assertIsNone(summary['memory_growth_bytes'])


class MemoryProbe(unittest.TestCase):

    def test_returns_private_bytes_or_none(self):
        # Windows-only by design; must degrade to None rather than raise.
        value = process_memory_bytes()
        if value is not None:
            self.assertGreater(value, 1_000_000)


class Lifetime(unittest.TestCase):
    """M7: degradation accumulates per Fusion process, not per run."""

    def setUp(self):
        instrumentation_module.new_lifetime()

    def test_the_position_survives_between_runs_in_one_process(self):
        first, second = Instrumentation(), Instrumentation()
        first.start('A', item_id='a')
        first.finish(outcome='exported')
        second.start('B', item_id='b')
        sample = second.finish(outcome='failed')
        self.assertEqual(sample.index, 1)           # first in its run
        self.assertEqual(sample.lifetime_index, 2)  # second in its process
        self.assertEqual((sample.item_id, sample.outcome), ('b', 'failed'))

    def test_a_new_process_starts_counting_again(self):
        run = Instrumentation()
        run.start('A')
        before = run.finish()
        instrumentation_module.new_lifetime()
        run.start('B')
        after = run.finish()
        self.assertEqual(after.lifetime_index, 1)
        self.assertNotEqual(after.lifetime, before.lifetime)

    def test_downloads_are_timed_apart_and_do_not_count_as_opens(self):
        run = Instrumentation()
        run.start('scan.stl')
        download = run.finish(outcome='exported', opened_document=False)
        run.start('Lid')
        design = run.finish(outcome='exported')
        self.assertIsNone(download.lifetime_index)
        self.assertEqual(design.lifetime_index, 1)
        self.assertEqual((len(run.samples), len(run.downloads)), (1, 1))
        self.assertEqual(run.summary()['downloads'], 1)

    def test_the_environment_is_read_after_the_clock_stops(self):
        import time
        run = Instrumentation()
        run.start('Lid')
        sample = run.finish(observe=lambda: time.sleep(0.2) or {'minimised': True})
        self.assertLess(sample.seconds, 0.2)
        self.assertEqual(sample.environment, {'minimised': True})

    def test_a_failing_observation_loses_only_the_observation(self):
        def broken():
            raise RuntimeError('no window')
        run = Instrumentation()
        run.start('Lid')
        sample = run.finish(outcome='exported', observe=broken)
        self.assertIsNone(sample.environment)
        self.assertEqual(sample_to_dict(sample)['environment'], {})


class Observation(unittest.TestCase):
    """SPEC.md 14.6: a reading that cannot be taken is None, never a guess."""

    def test_an_app_without_the_attributes_is_not_measured(self):
        reading = observe(object())
        self.assertIsNone(reading['signed_in'])
        self.assertIsNone(reading['offline'])

    def test_signed_out_and_offline(self):
        class App:
            currentUser = None
            isOffLine = True
        reading = observe(App())
        self.assertIs(reading['signed_in'], False)
        self.assertIs(reading['offline'], True)

    def test_a_property_that_raises_is_not_measured(self):
        class App:
            @property
            def currentUser(self):
                raise RuntimeError('InternalValidationError')
        self.assertIsNone(observe(App())['signed_in'])

    def test_physical_memory_is_plausible_or_none(self):
        value = physical_memory_bytes()
        if value is not None:
            self.assertGreater(value, 1_000_000_000)


if __name__ == '__main__':
    unittest.main()

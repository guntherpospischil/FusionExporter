"""SPEC.md section 12 -- the checks before a run."""

import unittest

from fusion_exporter.core import preflight
from fusion_exporter.core.outcomes import ItemResult, Outcome, WrittenFile
from fusion_exporter.core.manifest import ManifestEntry

MB = 1024 * 1024
GB = 1024 * MB


def entry(size, kind='design'):
    return ManifestEntry(result=ItemResult(
        item_id='i{}'.format(size), name='x', fusion_path=('P',), kind=kind,
        outcome=Outcome.EXPORTED, files=(WrittenFile('P/f3d/x.f3d', size),)))


class Estimating(unittest.TestCase):

    def test_with_no_history_a_default_is_assumed(self):
        self.assertEqual(preflight.estimate_needed_bytes([], 10),
                         10 * preflight.DEFAULT_DESIGN_BYTES)

    def test_the_median_of_recorded_exports_is_used(self):
        entries = [entry(1 * MB), entry(3 * MB), entry(500 * MB)]
        self.assertEqual(preflight.typical_design_bytes(entries), 3 * MB)

    def test_uploads_do_not_count_as_designs(self):
        self.assertEqual(preflight.typical_design_bytes(
            [entry(900 * MB, kind='untranslated_upload')]),
            preflight.DEFAULT_DESIGN_BYTES)


class Space(unittest.TestCase):

    def test_clearly_insufficient_blocks(self):
        found = preflight.judge_space(needed_bytes=10 * GB, free_bytes=1 * GB)
        self.assertEqual([f.level for f in found], [preflight.BLOCK])
        self.assertIn('10.0 GB needed', found[0].message)

    def test_tight_warns(self):
        found = preflight.judge_space(needed_bytes=6 * GB, free_bytes=10 * GB)
        self.assertEqual([f.level for f in found], [preflight.WARN])

    def test_plenty_is_silent(self):
        self.assertEqual(preflight.judge_space(1 * GB, 100 * GB), [])

    def test_unknown_free_space_warns_rather_than_blocks(self):
        self.assertEqual([f.level for f in preflight.judge_space(1, None)],
                         [preflight.WARN])


class Machine(unittest.TestCase):

    def judge(self, **changes):
        facts = dict(config_problems=[], target_writable=True, free_bytes=100 * GB,
                     fusion_running=False, screen_lock_after_minutes=None)
        facts.update(changes)
        return preflight.judge_machine(**facts)

    def test_a_good_machine_only_gets_the_reminder(self):
        found = self.judge()
        self.assertEqual(preflight.blocking(found), [])
        self.assertTrue(any('DirectX 9' in f.message for f in found))

    def test_each_hard_problem_blocks(self):
        for changes in ({'config_problems': ['no Hub is selected']},
                        {'target_writable': False},
                        {'free_bytes': 10 * MB},
                        {'fusion_running': True}):
            self.assertTrue(preflight.blocking(self.judge(**changes)), changes)

    def test_a_running_fusion_blocks_because_it_would_be_closed(self):
        found = preflight.blocking(self.judge(fusion_running=True))
        self.assertIn('would close your session', found[0].message)

    def test_a_locking_screen_saver_warns(self):
        found = self.judge(screen_lock_after_minutes=10)
        self.assertEqual(preflight.blocking(found), [])
        self.assertTrue(any('screen saver' in f.message for f in found))


if __name__ == '__main__':
    unittest.main()

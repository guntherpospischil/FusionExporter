"""SPEC.md section 7.4 -- landing downloads safely."""

import os
import tempfile
import unittest

from fusion_exporter.core import staging


class Areas(unittest.TestCase):

    def test_each_area_is_fresh_and_empty(self):
        with tempfile.TemporaryDirectory() as root:
            a = staging.new_area(os.path.join(root, 'staging'))
            b = staging.new_area(os.path.join(root, 'staging'))
            self.assertNotEqual(a, b)
            self.assertEqual(os.listdir(a), [])

    def test_clear_removes_leftovers_from_a_crashed_run(self):
        with tempfile.TemporaryDirectory() as root:
            staging_root = os.path.join(root, 'staging')
            area = staging.new_area(staging_root)
            with open(os.path.join(area, 'half.step'), 'wb') as handle:
                handle.write(b'partial')
            self.assertEqual(staging.clear(staging_root), 1)
            self.assertEqual(os.listdir(staging_root), [])

    def test_clear_tolerates_a_missing_root(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(staging.clear(os.path.join(root, 'absent')), 0)

    def test_discard_removes_an_area_with_its_contents(self):
        with tempfile.TemporaryDirectory() as root:
            area = staging.new_area(root)
            os.makedirs(os.path.join(area, 'nested'))
            staging.discard(area)
            self.assertFalse(os.path.exists(area))


class Locating(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.area = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, *parts):
        path = os.path.join(self.area, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as handle:
            handle.write(b'data')
        return path

    def test_finds_a_file_written_directly(self):
        path = self.write('bracket.step')
        self.assertEqual(staging.locate_single_file(self.area), (path, None))

    def test_finds_a_file_one_level_down(self):
        # What happens if the download path was taken as a folder.
        path = self.write('bracket.step', 'bracket.step')
        self.assertEqual(staging.locate_single_file(self.area), (path, None))

    def test_nothing_is_reported(self):
        found, problem = staging.locate_single_file(self.area)
        self.assertIsNone(found)
        self.assertIn('nothing', problem)

    def test_more_than_one_file_is_refused_rather_than_guessed(self):
        self.write('a.step')
        self.write('b.step')
        found, problem = staging.locate_single_file(self.area)
        self.assertIsNone(found)
        self.assertIn('2 files', problem)


class Promoting(unittest.TestCase):

    def test_moves_into_place_creating_directories(self):
        with tempfile.TemporaryDirectory() as root:
            source = os.path.join(root, 'staged')
            with open(source, 'wb') as handle:
                handle.write(b'12345')
            target = os.path.join(root, 'P', 'original', 'x.step')
            written = staging.promote(source, target)
            self.assertEqual(written.path, target)
            self.assertEqual(written.size, 5)
            self.assertFalse(os.path.exists(source))

    def test_replaces_an_existing_file(self):
        # A re-run overwrites; the move is atomic, so there is never a moment
        # with no file or half a file.
        with tempfile.TemporaryDirectory() as root:
            target = os.path.join(root, 'x.step')
            with open(target, 'wb') as handle:
                handle.write(b'old')
            source = os.path.join(root, 'staged')
            with open(source, 'wb') as handle:
                handle.write(b'newer')
            staging.promote(source, target)
            with open(target, 'rb') as handle:
                self.assertEqual(handle.read(), b'newer')

    def test_an_empty_download_is_not_promoted(self):
        with tempfile.TemporaryDirectory() as root:
            source = os.path.join(root, 'staged')
            open(source, 'wb').close()
            target = os.path.join(root, 'x.step')
            self.assertIsNone(staging.promote(source, target))
            self.assertFalse(os.path.exists(target))


class StagedPath(unittest.TestCase):

    def test_keeps_the_real_name_when_it_fits(self):
        path = staging.staged_path('/s/a', '/out/P/step/Lid.step', lambda p: False)
        self.assertEqual(os.path.basename(path), 'Lid.step')

    def test_falls_back_to_a_short_name_keeping_the_extension(self):
        long_name = '/out/P/step/' + 'L' * 300 + '.step'
        path = staging.staged_path('/s/a', long_name, lambda p: len(p) > 100)
        self.assertEqual(os.path.basename(path), 'staged.step')

    def test_gives_up_when_even_the_short_name_does_not_fit(self):
        self.assertIsNone(
            staging.staged_path('/s/a', '/out/x.step', lambda p: True))


class Emptying(unittest.TestCase):

    def test_empties_but_keeps_the_area(self):
        with tempfile.TemporaryDirectory() as area:
            open(os.path.join(area, 'partial'), 'wb').close()
            os.makedirs(os.path.join(area, 'nested'))
            staging.empty(area)
            self.assertTrue(os.path.isdir(area))
            self.assertEqual(os.listdir(area), [])


class Retiring(unittest.TestCase):
    """A file the Design can no longer produce is moved aside, never deleted."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.target = self._tmp.name
        self.superseded = os.path.join(self.target, '_fusion-exporter', 'superseded')
        self.stale = os.path.join(self.target, 'P', 'step', 'Lid.step')
        os.makedirs(os.path.dirname(self.stale))

    def tearDown(self):
        self._tmp.cleanup()

    def write_stale(self, data):
        with open(self.stale, 'wb') as handle:
            handle.write(data)

    def test_moves_to_the_same_relative_path(self):
        self.write_stale(b'old')
        where = staging.retire(self.stale, self.target, self.superseded)
        self.assertEqual(where, os.path.join(self.superseded, 'P', 'step', 'Lid.step'))
        self.assertFalse(os.path.exists(self.stale))
        with open(where, 'rb') as handle:
            self.assertEqual(handle.read(), b'old')

    def test_never_overwrites_an_earlier_retired_copy(self):
        self.write_stale(b'first')
        first = staging.retire(self.stale, self.target, self.superseded)
        self.write_stale(b'second')
        second = staging.retire(self.stale, self.target, self.superseded)
        self.assertNotEqual(first, second)
        self.assertTrue(second.endswith('.1'))
        with open(first, 'rb') as handle:
            self.assertEqual(handle.read(), b'first')


class RetireIfPresent(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.target = self._tmp.name
        self.superseded = os.path.join(self.target, '_fusion-exporter', 'superseded')
        self.path = os.path.join(self.target, 'P', 'step', 'Lid.step')

    def tearDown(self):
        self._tmp.cleanup()

    def test_nothing_there_means_nothing_to_say(self):
        self.assertIsNone(
            staging.retire_if_present(self.path, self.target, self.superseded))

    def test_a_stale_file_is_moved_and_the_note_says_where(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, 'wb') as handle:
            handle.write(b'old')
        note = staging.retire_if_present(self.path, self.target, self.superseded)
        self.assertFalse(os.path.exists(self.path))
        self.assertIn('no longer matches this Design', note)
        self.assertIn(os.path.join('_fusion-exporter', 'superseded', 'P', 'step',
                                   'Lid.step'), note)

    def test_a_failed_move_is_reported_not_raised(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, 'wb') as handle:
            handle.write(b'old')
        # Make the superseded root unusable: a file where a directory must go.
        os.makedirs(os.path.dirname(self.superseded))
        open(self.superseded, 'wb').close()
        note = staging.retire_if_present(self.path, self.target, self.superseded)
        self.assertIn('could not be moved aside', note)
        self.assertTrue(os.path.exists(self.path))


if __name__ == '__main__':
    unittest.main()

"""SPEC.md section 7.6 -- exports are staged, verified, then moved into place.

exporting.py never imports adsk; it calls the export manager on the design it is
handed. So its verification rules are testable with a fake export manager.
"""

import os
import tempfile
import unittest

from fusion_exporter.core.paths import OutputFormat, OutputLayout
from fusion_exporter.fusion import exporting

ARCHIVE = OutputFormat.FUSION_ARCHIVE
STEP = OutputFormat.STEP


class Options:
    def __init__(self, path):
        self.path = path
        self.wantTempIds = None


class Manager:
    """A fake export manager; ``behaviour(path)`` decides what lands on disk."""

    def __init__(self, behaviour, returns=True):
        self.behaviour = behaviour
        self.returns = returns
        self.handed = []
        self.options = []

    def createFusionArchiveExportOptions(self, path):
        return self._options(path)

    def createSTEPExportOptions(self, path):
        return self._options(path)

    def _options(self, path):
        options = Options(path)
        self.options.append(options)
        return options

    def execute(self, options):
        self.handed.append(options.path)
        self.behaviour(options.path)
        return self.returns


class Design:
    def __init__(self, manager):
        self.exportManager = manager


def writes(data=b'ISO-10303-21;'):
    def behaviour(path):
        with open(path, 'wb') as handle:
            handle.write(data)
    return behaviour


def writes_nothing(path):
    pass


class Export(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.layout = OutputLayout(self._tmp.name)
        self.final = self.layout.expected_path(('P',), STEP, 'Lid')

    def tearDown(self):
        self._tmp.cleanup()

    def run_export(self, manager, output_format=STEP, stem='Lid', segments=('P',)):
        return exporting.export(Design(manager), self.layout, segments, stem,
                                output_format)

    def assertStagingIsClean(self):
        root = self.layout.staging_root()
        self.assertEqual(os.listdir(root) if os.path.isdir(root) else [], [])

    def test_a_good_export_lands_at_its_final_path(self):
        manager = Manager(writes())
        attempt = self.run_export(manager)
        self.assertEqual(attempt.written_file.path, self.final)
        self.assertTrue(os.path.isfile(self.final))
        self.assertStagingIsClean()

    def test_the_exporter_is_handed_a_staging_path_with_the_real_name(self):
        # A STEP file records its own name in its header; staging must not
        # change it.
        manager = Manager(writes())
        self.run_export(manager)
        handed = manager.handed[0]
        self.assertTrue(handed.startswith(self.layout.staging_root()))
        self.assertEqual(os.path.basename(handed), 'Lid.step')

    def test_a_previous_runs_file_cannot_verify_a_silent_failure(self):
        # The review finding this module was restructured for: the export claims
        # success and writes nothing, while an old file sits at the final path.
        os.makedirs(os.path.dirname(self.final))
        with open(self.final, 'wb') as handle:
            handle.write(b'from the previous run')
        attempt = self.run_export(Manager(writes_nothing, returns=True))
        self.assertIsNone(attempt.written_file)
        self.assertIs(attempt.call_returned, True)
        # Nothing is deleted: the old file is left exactly as it was.
        with open(self.final, 'rb') as handle:
            self.assertEqual(handle.read(), b'from the previous run')
        self.assertStagingIsClean()

    def test_a_file_written_under_an_unexpected_name_is_still_found(self):
        manager = Manager(lambda path: writes()(path + '.stp'))
        attempt = self.run_export(manager)
        self.assertEqual(attempt.written_file.path, self.final)

    def test_an_empty_export_never_reaches_its_final_path(self):
        attempt = self.run_export(Manager(writes(b'')))
        self.assertIsNone(attempt.written_file)
        self.assertFalse(os.path.exists(self.final))
        self.assertStagingIsClean()

    def test_several_files_are_refused_rather_than_guessed(self):
        def two(path):
            writes()(path)
            writes()(path + '.extra')
        attempt = self.run_export(Manager(two))
        self.assertIsNone(attempt.written_file)
        self.assertIn('expected one', attempt.error)
        self.assertStagingIsClean()

    def test_a_raising_factory_is_reported(self):
        class Raising(Manager):
            def createSTEPExportOptions(self, path):
                raise RuntimeError('3 : The selected folder does not exist')
        attempt = self.run_export(Raising(writes()))
        self.assertIn('selected folder', attempt.error)
        self.assertStagingIsClean()

    def test_a_raising_execute_is_reported(self):
        def boom(path):
            raise RuntimeError('translation failed')
        attempt = self.run_export(Manager(boom))
        self.assertIn('translation failed', attempt.error)
        self.assertIsNone(attempt.written_file)

    def test_a_long_name_at_a_shallow_destination_is_staged_short(self):
        # The final path fits; the staging path with the real name would not.
        # Sized from the real paths, since the temporary folder's own length
        # varies by machine.
        base = len(self.layout.expected_path(('P',), STEP, ''))
        stem = 'L' * (self.layout.max_path_length - 1 - base)
        final = self.layout.expected_path(('P',), STEP, stem)
        self.assertFalse(self.layout.is_too_long(final))
        self.assertTrue(self.layout.is_too_long(os.path.join(
            self.layout.staging_root(), 's-xxxxxxxx', os.path.basename(final))))
        manager = Manager(writes())
        attempt = self.run_export(manager, stem=stem)
        self.assertEqual(attempt.written_file.path, final)
        self.assertEqual(os.path.basename(manager.handed[0]), 'staged.step')

    def test_want_temp_ids_reaches_the_step_options(self):
        manager = Manager(writes())
        exporting.export(Design(manager), self.layout, ('P',), 'Lid', STEP,
                         want_temp_ids=True)
        self.assertIs(manager.options[0].wantTempIds, True)


if __name__ == '__main__':
    unittest.main()

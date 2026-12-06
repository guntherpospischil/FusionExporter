"""SPEC.md section 7.4 / 14.8 -- downloading whichever way Fusion reads the path.

fusion/passthrough.py never imports adsk -- it only calls ``download`` on the
object it is handed -- so the file-or-folder ambiguity in the documentation can be
tested here with fakes behaving each way.
"""

import os
import tempfile
import unittest

from fusion_exporter.core.paths import OutputLayout
from fusion_exporter.fusion import passthrough

PAYLOAD = b'ISO-10303-21; supplier bracket'


class TakesAFilePath:
    """Writes exactly the path it is given."""

    def __init__(self):
        self.calls = []

    def download(self, path, handler):
        self.calls.append(path)
        if os.path.isdir(path):
            return False
        with open(path, 'wb') as handle:
            handle.write(PAYLOAD)
        return True


class TakesAFolder:
    """Writes into the path it is given, under a name of its own choosing."""

    def __init__(self):
        self.calls = []

    def download(self, path, handler):
        self.calls.append(path)
        if not os.path.isdir(path):
            return False
        with open(os.path.join(path, 'Supplier Bracket.step'), 'wb') as handle:
            handle.write(PAYLOAD)
        return True


class Fails:
    def download(self, path, handler):
        return False


class Raises:
    def download(self, path, handler):
        raise RuntimeError('2 : InternalValidationError')


class WritesNothingButSaysTrue:
    def download(self, path, handler):
        return True


class WritesPartialThenRaises:
    """A transfer that dies part-way, leaving half a file behind."""

    def __init__(self, only_first=False):
        self.calls = 0
        self.only_first = only_first

    def download(self, path, handler):
        self.calls += 1
        target = os.path.join(path, 'partial.step') if os.path.isdir(path) else path
        if self.only_first and self.calls > 1:
            with open(target, 'wb') as handle:
                handle.write(PAYLOAD)
            return True
        with open(target, 'wb') as handle:
            handle.write(PAYLOAD[:7])
        raise ConnectionError('connection reset by peer')


class WritesPartialReturnsFalse:
    def download(self, path, handler):
        if not os.path.isdir(path):
            with open(path, 'wb') as handle:
                handle.write(PAYLOAD[:7])
        return False


class WritesEmpty:
    def download(self, path, handler):
        if not os.path.isdir(path):
            open(path, 'wb').close()
        return True


class Download(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.layout = OutputLayout(self._tmp.name)
        self.expected = self.layout.expected_path(
            ('Gearbox',), passthrough.OutputFormat.ORIGINAL, 'bracket',
            original_extension='step')

    def tearDown(self):
        self._tmp.cleanup()

    def fetch(self, data_file):
        return passthrough.download(
            data_file, self.layout, ('Gearbox',), 'bracket', 'step')

    def assertLanded(self, attempt):
        self.assertIsNotNone(attempt.written_file, attempt.error)
        self.assertEqual(attempt.written_file.path, self.expected)
        with open(self.expected, 'rb') as handle:
            self.assertEqual(handle.read(), PAYLOAD)

    def assertStagingIsClean(self):
        root = self.layout.staging_root()
        self.assertEqual(os.listdir(root) if os.path.isdir(root) else [], [])

    def test_a_file_path_reading_works_first_time(self):
        fake = TakesAFilePath()
        attempt = self.fetch(fake)
        self.assertLanded(attempt)
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(passthrough.form_used(attempt), passthrough.FILE_FORM)
        self.assertStagingIsClean()

    def test_a_folder_reading_works_on_the_fallback(self):
        # Fusion's own name for the file is irrelevant: ours is applied on promote.
        fake = TakesAFolder()
        attempt = self.fetch(fake)
        self.assertLanded(attempt)
        self.assertEqual(len(fake.calls), 2)
        # Recorded, so a real run settles SPEC.md 14.8 rather than hiding it.
        self.assertEqual(passthrough.form_used(attempt), passthrough.FOLDER_FORM)
        self.assertStagingIsClean()

    def test_a_failed_download_used_no_form(self):
        self.assertIsNone(passthrough.form_used(self.fetch(Fails())))

    def test_a_refusal_is_reported_for_both_forms(self):
        # Both attempts' outcomes are kept: the first is often the informative one.
        attempt = self.fetch(Fails())
        self.assertIsNone(attempt.written_file)
        self.assertIs(attempt.call_returned, False)
        self.assertIn('as a file path: returned False', attempt.error)
        self.assertIn('as a folder: returned False', attempt.error)
        self.assertFalse(os.path.exists(self.expected))
        self.assertStagingIsClean()

    def test_an_exception_is_reported(self):
        attempt = self.fetch(Raises())
        self.assertIsNone(attempt.written_file)
        self.assertIn('InternalValidationError', attempt.error)
        self.assertStagingIsClean()

    def test_true_with_no_file_is_not_believed(self):
        # SPEC section 3.8 applies to downloads too: the disk is the truth.
        attempt = self.fetch(WritesNothingButSaysTrue())
        self.assertIsNone(attempt.written_file)
        self.assertIs(attempt.call_returned, True)
        self.assertStagingIsClean()

    def test_a_partial_file_from_a_failed_call_is_never_promoted(self):
        # The review finding: the call raised mid-transfer but left half a file,
        # which used to be promoted and reported as Exported.
        attempt = self.fetch(WritesPartialThenRaises())
        self.assertIsNone(attempt.written_file)
        self.assertFalse(os.path.exists(self.expected))
        self.assertIn('connection reset', attempt.error)
        self.assertStagingIsClean()

    def test_a_partial_file_from_a_false_return_is_never_promoted(self):
        attempt = self.fetch(WritesPartialReturnsFalse())
        self.assertIsNone(attempt.written_file)
        self.assertFalse(os.path.exists(self.expected))

    def test_a_failed_first_attempt_leaves_nothing_for_the_retry_to_mistake(self):
        # First call leaves a partial file and raises; the folder-form retry
        # succeeds. Only the retry's complete file may be promoted.
        attempt = self.fetch(WritesPartialThenRaises(only_first=True))
        self.assertLanded(attempt)
        self.assertStagingIsClean()

    def test_a_long_name_at_a_shallow_destination_still_downloads(self):
        # The review finding: the staging area is deeper than a project-root
        # destination, so staging under the real name could exceed the limit.
        base = len(self.layout.expected_path(
            ('Gearbox',), passthrough.OutputFormat.ORIGINAL, '',
            original_extension='step'))
        stem = 'L' * (self.layout.max_path_length - 1 - base)
        fake = TakesAFilePath()
        attempt = passthrough.download(
            fake, self.layout, ('Gearbox',), stem, 'step')
        self.assertIsNotNone(attempt.written_file, attempt.error)
        self.assertEqual(os.path.basename(fake.calls[0]), 'staged.step')

    def test_an_empty_download_never_reaches_its_final_path(self):
        attempt = self.fetch(WritesEmpty())
        self.assertIsNone(attempt.written_file)
        self.assertIn('empty', attempt.error)
        self.assertFalse(os.path.exists(self.expected))
        self.assertStagingIsClean()


if __name__ == '__main__':
    unittest.main()

"""The tool's own files are never visible half-written."""

import os
import tempfile
import unittest

from fusion_exporter.core.files import write_text_atomically


class AtomicWrite(unittest.TestCase):

    def test_writes_and_creates_the_directory(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, 'a', 'b', 'note.txt')
            write_text_atomically(path, 'hello')
            with open(path, encoding='utf-8') as handle:
                self.assertEqual(handle.read(), 'hello')

    def test_replaces_and_leaves_no_temporary_files(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, 'note.txt')
            write_text_atomically(path, 'first')
            write_text_atomically(path, 'second')
            self.assertEqual(os.listdir(root), ['note.txt'])
            with open(path, encoding='utf-8') as handle:
                self.assertEqual(handle.read(), 'second')

    def test_a_failed_write_leaves_the_old_file_intact(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, 'note.txt')
            write_text_atomically(path, 'intact')
            with self.assertRaises(UnicodeEncodeError):
                write_text_atomically(path, 'Gehäuse', encoding='ascii')
            with open(path, encoding='utf-8') as handle:
                self.assertEqual(handle.read(), 'intact')
            self.assertEqual(os.listdir(root), ['note.txt'])

    def test_unicode_round_trips(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, 'note.txt')
            write_text_atomically(path, 'Gehäuse-Ø20')
            with open(path, encoding='utf-8') as handle:
                self.assertEqual(handle.read(), 'Gehäuse-Ø20')


if __name__ == '__main__':
    unittest.main()

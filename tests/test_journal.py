"""The supervisor's journal (core/journal.py): written as it happens, read leniently."""

import json
import os
import tempfile
import unittest
from datetime import datetime

from fusion_exporter.core import journal

STARTED = datetime(2026, 12, 6, 21, 30, 5)


class Naming(unittest.TestCase):

    def test_named_by_start_time(self):
        text, events = journal.paths('M', STARTED, exists=lambda p: False)
        self.assertEqual(os.path.basename(text), 'supervisor-20261206-213005.txt')
        self.assertEqual(os.path.basename(events), 'supervisor-20261206-213005.jsonl')

    def test_never_an_existing_pair(self):
        taken = {os.path.join('M', 'supervisor-20261206-213005.jsonl')}
        text, _ = journal.paths('M', STARTED, exists=taken.__contains__)
        self.assertEqual(os.path.basename(text), 'supervisor-20261206-213005_02.txt')


class Writing(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = os.path.join(self._tmp.name, '_fusion-exporter')

    def tearDown(self):
        self._tmp.cleanup()

    def test_lines_before_opening_are_kept_and_written_on_opening(self):
        log = journal.Journal()
        log.line('warning: the screen locks after 5 minutes')
        log.event({'event': 'start'})
        self.assertTrue(log.open(self.folder, STARTED))
        log.line('launch 1: starting Fusion')
        with open(log.text_path, encoding='utf-8') as handle:
            self.assertEqual(handle.read().splitlines(), [
                'warning: the screen locks after 5 minutes',
                'launch 1: starting Fusion'])
        self.assertEqual(journal.read_events(log.events_path), [{'event': 'start'}])

    def test_each_event_is_on_disk_as_soon_as_it_is_given(self):
        # The point of a journal: a supervision killed part-way leaves its record.
        log = journal.Journal()
        log.open(self.folder, STARTED)
        log.event({'event': 'round', 'launch': 1})
        self.assertEqual(len(journal.read_events(log.events_path)), 1)
        log.event({'event': 'round', 'launch': 2})
        self.assertEqual([e['launch'] for e in journal.read_events(log.events_path)],
                         [1, 2])

    def test_a_folder_that_cannot_be_made_is_reported_not_raised(self):
        blocker = os.path.join(self._tmp.name, 'file')
        open(blocker, 'w').close()
        log = journal.Journal()
        self.assertFalse(log.open(os.path.join(blocker, 'sub'), STARTED))
        self.assertTrue(log.problem)
        log.line('still fine')  # held, never raised


class Reading(unittest.TestCase):

    def test_a_line_cut_short_by_a_crash_is_skipped(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'supervisor-x.jsonl')
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(json.dumps({'event': 'start'}) + '\n')
                handle.write('{"event": "rou')
            self.assertEqual(journal.read_events(path), [{'event': 'start'}])

    def test_a_missing_journal_reads_as_empty(self):
        self.assertEqual(journal.read_events('no-such-file.jsonl'), [])


if __name__ == '__main__':
    unittest.main()

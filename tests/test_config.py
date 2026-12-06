"""SPEC.md section 5 -- the configuration file."""

import json
import os
import tempfile
import unittest

from fusion_exporter.core.config import (
    ConfigError, ProjectRef, RunConfig, consume_full_reexport, load, save)

TARGET = os.path.join('D:', os.sep, 'Export')


def valid(**changes):
    config = RunConfig(export_target=TARGET, hub_id='hub-1', hub_name='Personal',
                       projects=(ProjectRef('p1', 'Gearbox'),))
    return config.replace(**changes)


class Validation(unittest.TestCase):

    def test_a_complete_configuration_is_valid(self):
        self.assertEqual(valid().problems(), [])
        self.assertIs(valid().validated().hub_id, 'hub-1')

    def test_an_empty_configuration_lists_everything_missing_at_once(self):
        problems = RunConfig().problems()
        self.assertEqual(len(problems), 3)
        self.assertTrue(any('Export Target' in p for p in problems))
        self.assertTrue(any('Hub' in p for p in problems))
        self.assertTrue(any('Project' in p for p in problems))

    def test_a_relative_target_is_refused(self):
        self.assertTrue(valid(export_target='Export').problems())

    def test_only_extensions_the_exporter_honours(self):
        self.assertEqual(valid(step_extension='.stp').problems(), [])
        self.assertTrue(valid(step_extension='.stepnc').problems())

    def test_a_project_selected_twice_is_refused(self):
        twice = (ProjectRef('p1', 'Gearbox'), ProjectRef('p1', 'Gearbox'))
        self.assertTrue(valid(projects=twice).problems())

    def test_numbers_must_be_sensible(self):
        self.assertTrue(valid(chunk_size=0).problems())
        self.assertTrue(valid(stall_timeout_minutes=0).problems())
        self.assertTrue(valid(systemic_failure_threshold=0).problems())

    def test_validated_raises_with_every_problem(self):
        with self.assertRaises(ConfigError) as caught:
            RunConfig().validated()
        self.assertEqual(len(caught.exception.problems), 3)


class Reading(unittest.TestCase):

    def test_round_trips(self):
        config = valid(force_visibility=True, chunk_size=50,
                       projects=(ProjectRef('p1', 'Gearbox'), ProjectRef('p2', 'Jigs')))
        self.assertEqual(RunConfig.from_dict(json.loads(config.dumps())), config)

    def test_missing_keys_take_their_defaults(self):
        config = RunConfig.from_dict({'export_target': TARGET,
                                      'hub': {'id': 'h'}, 'projects': [{'id': 'p'}]})
        self.assertEqual(config.chunk_size, 200)
        self.assertEqual(config.stall_timeout_minutes, 12)
        self.assertFalse(config.full_reexport)

    def test_an_unknown_key_is_refused_not_ignored(self):
        # The typo that silently does nothing is the mistake this prevents.
        with self.assertRaises(ConfigError) as caught:
            RunConfig.from_dict({'full_reexprot': True})
        self.assertIn('full_reexprot', str(caught.exception))

    def test_wrong_types_are_refused(self):
        with self.assertRaises(ConfigError) as caught:
            RunConfig.from_dict({'full_reexport': 'yes', 'chunk_size': True})
        self.assertEqual(len(caught.exception.problems), 2)

    def test_a_newer_version_is_refused(self):
        with self.assertRaises(ConfigError):
            RunConfig.from_dict({'version': 99})


class Files(unittest.TestCase):

    def test_no_file_reads_as_an_empty_configuration(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(load(os.path.join(folder, 'config.json')), RunConfig())

    def test_save_and_load(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'sub', 'config.json')
            save(path, valid())
            self.assertEqual(load(path), valid())

    def test_an_unreadable_file_is_an_error_not_a_fresh_start(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'config.json')
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write('{not json')
            with self.assertRaises(ConfigError):
                load(path)

    def test_a_full_reexport_request_is_consumed_once(self):
        # Left set, every supervised restart would start the export over.
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'config.json')
            save(path, valid(full_reexport=True))
            self.assertTrue(consume_full_reexport(path))
            self.assertFalse(load(path).full_reexport)
            self.assertFalse(consume_full_reexport(path))


if __name__ == '__main__':
    unittest.main()

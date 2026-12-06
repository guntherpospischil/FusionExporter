"""SPEC.md section 9 -- the manifest, the incremental rule, and orphans."""

import json
import os
import tempfile
import unittest

from fusion_exporter.core.linknotes import ChildReference
from fusion_exporter.core.manifest import (
    Decision, Manifest, ManifestVersionError, OrphanReason, ReexportReason,
    SCHEMA_VERSION, decide, files_intact)
from fusion_exporter.core.outcomes import (
    Failure, ItemResult, Outcome, SkipReason, Warning_, WrittenFile)

TARGET = os.path.join('D:', os.sep, 'Archive')


def at(*parts):
    return os.path.join(TARGET, *parts)


def result(item_id='id-1', version=1, outcome=Outcome.EXPORTED, files=None,
           name='Lid', project='p', **extra):
    if outcome is Outcome.FAILED:
        extra.setdefault('failure', Failure.NO_FILE_PRODUCED)
    elif outcome is Outcome.SKIPPED:
        extra.setdefault('skip_reason', SkipReason.DRAWING)
    elif outcome is Outcome.EXPORTED_WITH_WARNING:
        extra.setdefault('warnings', (Warning_.ARCHIVE_REFERENCES_ONLY,))
    if files is None:
        files = [WrittenFile(at('Gearbox', 'f3d', name + '.f3d'), 100),
                 WrittenFile(at('Gearbox', 'step', name + '.step'), 200)]
    return ItemResult(item_id=item_id, name=name, fusion_path=('Gearbox',),
                      kind='design', outcome=outcome, version_number=version,
                      files=tuple(files), location_ids=(project,), **extra)


def planned(name='Lid'):
    return (at('Gearbox', 'f3d', name + '.f3d'), at('Gearbox', 'step', name + '.step'))


class Recording(unittest.TestCase):

    def setUp(self):
        self.manifest = Manifest(export_target=TARGET)

    def test_paths_are_stored_relative_to_the_export_target(self):
        # So the tree can be moved and its manifest still describes it.
        self.manifest.record(result(), planned=planned())
        entry = self.manifest.entry_for('id-1')
        self.assertEqual(entry.result.files[0].path,
                         os.path.join('Gearbox', 'f3d', 'Lid.f3d'))
        self.assertEqual(entry.on_disk, tuple(sorted(
            [os.path.join('Gearbox', 'f3d', 'Lid.f3d'),
             os.path.join('Gearbox', 'step', 'Lid.step')])))

    def test_reading_back_restores_absolute_paths_for_any_target(self):
        self.manifest.record(result(), planned=planned())
        moved = os.path.join('E:', os.sep, 'Moved')
        restored = self.manifest.entry_for('id-1').result_in(moved)
        self.assertEqual(restored.files[0].path,
                         os.path.join(moved, 'Gearbox', 'f3d', 'Lid.f3d'))

    def test_recording_stamps_the_heartbeat(self):
        # The supervisor watches this to decide whether Fusion has hung.
        self.manifest.record(result(), planned=planned())
        self.assertTrue(self.manifest.last_progress_at)

    def test_a_failed_reexport_keeps_the_last_good_copy_on_record(self):
        # The old files are still on disk at the same paths; if the Item is later
        # deleted, they must be reported, not forgotten.
        self.manifest.record(result(), planned=planned())
        self.manifest.record(result(version=2, outcome=Outcome.FAILED, files=[]),
                             planned=planned())
        self.assertEqual(len(self.manifest.entry_for('id-1').on_disk), 2)
        self.assertEqual(self.manifest.orphans, {})

    def test_options_and_children_are_kept(self):
        children = (ChildReference('c1', 'Bolt'),)
        self.manifest.record(result(), planned=planned(),
                             export_options={'force_visibility': False},
                             children=children)
        entry = self.manifest.entry_for('id-1')
        self.assertEqual(entry.export_options, {'force_visibility': False})
        self.assertEqual(entry.children, children)


class RoundTrip(unittest.TestCase):

    def test_everything_survives_serialising(self):
        manifest = Manifest(export_target=TARGET, hub_id='hub-1', run_in_progress=True,
                            notes=(os.path.join('Gearbox', 'f3d', 'READ-ME.txt'),))
        manifest.record(result(outcome=Outcome.EXPORTED_WITH_WARNING),
                        planned=planned(), export_options={'want_temp_ids': True},
                        children=(ChildReference('c1', 'Bolt'),))
        manifest.record(result(item_id='id-2', name='Cover'), planned=planned('Cover'))
        manifest.record(result(item_id='id-2', name='Cover2'), planned=planned('Cover2'))
        restored = Manifest.loads(manifest.dumps())
        self.assertEqual(restored.to_dict(), manifest.to_dict())
        self.assertTrue(restored.run_in_progress)
        self.assertEqual(len(restored.orphans), 2)  # Cover's two old files

    def test_unlistable_children_stay_null(self):
        manifest = Manifest(export_target=TARGET)
        manifest.record(result(), planned=planned(), children=None)
        self.assertIsNone(Manifest.loads(manifest.dumps()).entry_for('id-1').children)

    def test_entries_are_written_in_a_stable_order(self):
        manifest = Manifest(export_target=TARGET)
        for item_id in ('id-c', 'id-a', 'id-b'):
            manifest.record(result(item_id=item_id), planned=planned())
        ids = [e['result']['item_id'] for e in json.loads(manifest.dumps())['entries']]
        self.assertEqual(ids, ['id-a', 'id-b', 'id-c'])

    def test_a_newer_schema_is_refused_rather_than_misread(self):
        with self.assertRaises(ManifestVersionError):
            Manifest.loads(json.dumps({'version': SCHEMA_VERSION + 1}))

    def test_missing_file_reads_as_an_empty_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(
                Manifest.load_path(os.path.join(directory, 'absent.json')).entries, {})


class AtomicSave(unittest.TestCase):

    def test_save_then_load_leaving_one_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, 'manifest.json')
            manifest = Manifest(export_target=TARGET)
            manifest.save_path(path)
            manifest.record(result(version=9), planned=planned())
            manifest.save_path(path)
            self.assertEqual(os.listdir(directory), ['manifest.json'])
            self.assertEqual(
                Manifest.load_path(path).entry_for('id-1').version_number, 9)


class Orphans(unittest.TestCase):
    """SPEC.md 9.3: files no Design claims any more are reported, never deleted."""

    def setUp(self):
        self.manifest = Manifest(export_target=TARGET)
        self.manifest.record(result(), planned=planned())

    def test_a_rename_orphans_the_old_files(self):
        self.manifest.record(result(version=2, name='Cover'), planned=planned('Cover'))
        reasons = {o.reason for o in self.manifest.orphans.values()}
        self.assertEqual(len(self.manifest.orphans), 2)
        self.assertEqual(reasons, {OrphanReason.RELOCATED})
        self.assertIn(os.path.join('Gearbox', 'f3d', 'Lid.f3d'), self.manifest.orphans)

    def test_a_deleted_item_orphans_its_files_and_leaves_the_manifest(self):
        gone = self.manifest.detect_deleted(live_item_ids=set(), project_ids={'p'})
        self.assertEqual(gone, ['id-1'])
        self.assertIsNone(self.manifest.entry_for('id-1'))
        self.assertEqual({o.reason for o in self.manifest.orphans.values()},
                         {OrphanReason.DELETED})

    def test_a_project_not_walked_this_run_is_not_deleted(self):
        # Exporting project q to the same target must not orphan project p.
        gone = self.manifest.detect_deleted(live_item_ids=set(), project_ids={'q'})
        self.assertEqual(gone, [])
        self.assertIsNotNone(self.manifest.entry_for('id-1'))

    def test_an_item_still_live_is_not_deleted(self):
        self.assertEqual(
            self.manifest.detect_deleted(live_item_ids={'id-1'}, project_ids={'p'}), [])

    def test_a_restored_item_reclaims_its_paths(self):
        self.manifest.detect_deleted(live_item_ids=set(), project_ids={'p'})
        self.manifest.record(result(), planned=planned())
        self.assertEqual(self.manifest.orphans, {})

    def test_orphans_whose_files_are_gone_are_forgotten(self):
        self.manifest.record(result(version=2, name='Cover'), planned=planned('Cover'))
        still_there = {os.path.join('Gearbox', 'f3d', 'Lid.f3d')}
        dropped = self.manifest.refresh_orphans(lambda path: path in still_there)
        self.assertEqual(dropped, 1)
        self.assertEqual(set(self.manifest.orphans), still_there)

    def test_one_file_is_one_orphan_however_often_it_is_found(self):
        self.manifest.record(result(version=2, name='Cover'), planned=planned('Cover'))
        self.manifest.record(result(version=3, name='Cover'), planned=planned('Cover'))
        self.assertEqual(len(self.manifest.orphans), 2)


class FilesIntact(unittest.TestCase):

    def setUp(self):
        manifest = Manifest(export_target=TARGET)
        manifest.record(result(), planned=planned())
        self.entry = manifest.entry_for('id-1')
        self.sizes = {at('Gearbox', 'f3d', 'Lid.f3d'): 100,
                      at('Gearbox', 'step', 'Lid.step'): 200}

    def getsize(self, path):
        if path not in self.sizes:
            raise OSError('missing')
        return self.sizes[path]

    def test_present_unaltered_and_where_planned(self):
        self.assertTrue(files_intact(self.entry, planned(), TARGET, self.getsize))

    def test_a_missing_file(self):
        del self.sizes[at('Gearbox', 'step', 'Lid.step')]
        self.assertFalse(files_intact(self.entry, planned(), TARGET, self.getsize))

    def test_a_changed_size(self):
        self.sizes[at('Gearbox', 'f3d', 'Lid.f3d')] = 99
        self.assertFalse(files_intact(self.entry, planned(), TARGET, self.getsize))

    def test_a_renamed_item_is_not_intact(self):
        # The files exist, but not where this run would write them.
        self.assertFalse(files_intact(self.entry, planned('Cover'), TARGET, self.getsize))

    def test_an_archive_only_export_is_intact(self):
        # Mesh-only: the STEP path is planned but was never written.
        manifest = Manifest(export_target=TARGET)
        manifest.record(result(outcome=Outcome.EXPORTED_WITH_WARNING,
                               files=[WrittenFile(at('Gearbox', 'f3d', 'Lid.f3d'), 100)]),
                        planned=planned())
        self.assertTrue(files_intact(manifest.entry_for('id-1'), planned(), TARGET,
                                     self.getsize))

    def test_no_recorded_files_is_never_intact(self):
        manifest = Manifest(export_target=TARGET)
        manifest.record(result(outcome=Outcome.FAILED, files=[]), planned=planned())
        self.assertFalse(files_intact(manifest.entry_for('id-1'), planned(), TARGET,
                                      self.getsize))


class IncrementalRule(unittest.TestCase):
    """SPEC.md section 9.2."""

    def entry(self, **kwargs):
        manifest = Manifest(export_target=TARGET)
        options = kwargs.pop('export_options', {'force_visibility': False})
        manifest.record(result(version=3, **kwargs), planned=planned(),
                        export_options=options)
        return manifest.entry_for('id-1')

    def test_unchanged_and_intact_is_skipped(self):
        self.assertEqual(decide(self.entry(), 3, True),
                         Decision(False, ReexportReason.UP_TO_DATE))

    def test_a_new_item_is_exported(self):
        self.assertEqual(decide(None, 1, True), Decision(True, ReexportReason.NEW_ITEM))

    def test_any_version_change_is_exported(self):
        for version in (2, 4):  # a restored older version is a change too
            self.assertEqual(decide(self.entry(), version, True).reason,
                             ReexportReason.VERSION_CHANGED, version)

    def test_a_warned_export_of_the_same_version_is_settled(self):
        # The rule change of M4: a Linked Design or mesh-only Design would
        # otherwise be reopened on every run for ever, with the same warning.
        entry = self.entry(outcome=Outcome.EXPORTED_WITH_WARNING)
        self.assertEqual(decide(entry, 3, True),
                         Decision(False, ReexportReason.UP_TO_DATE))

    def test_failures_and_skips_are_retried(self):
        for outcome in (Outcome.FAILED, Outcome.SKIPPED):
            self.assertEqual(decide(self.entry(outcome=outcome), 3, True),
                             Decision(True, ReexportReason.PREVIOUS_OUTCOME_NOT_CLEAN),
                             outcome)

    def test_a_changed_option_forces_a_reexport(self):
        # force_visibility changes what a STEP file contains.
        self.assertEqual(
            decide(self.entry(), 3, True, current_options={'force_visibility': True}),
            Decision(True, ReexportReason.OPTIONS_CHANGED))

    def test_unchanged_options_do_not(self):
        self.assertFalse(decide(self.entry(), 3, True,
                                current_options={'force_visibility': False}).export)

    def test_missing_files_force_a_reexport(self):
        self.assertEqual(decide(self.entry(), 3, False),
                         Decision(True, ReexportReason.FILES_MISSING))

    def test_full_reexport_overrides_everything(self):
        self.assertEqual(decide(self.entry(), 3, True, full_reexport=True),
                         Decision(True, ReexportReason.FULL_REEXPORT))


class InFlight(unittest.TestCase):
    """SPEC.md 10.3: the Item Fusion died on is blamed, and given up on if it
    keeps happening, so it cannot restart Fusion for ever."""

    def setUp(self):
        from fusion_exporter.core.items import ItemRecord
        self.manifest = Manifest(export_target=TARGET)
        self.record = ItemRecord(item_id='id-1', name='Lid', extension='f3d',
                                 fusion_path=('Gearbox',), version_number=3,
                                 location_ids=('p',))

    def die(self):
        self.manifest.mark_in_flight(self.record, 'design')
        return self.manifest.resolve_in_flight()

    def test_nothing_in_flight_means_nothing_to_resolve(self):
        self.assertIsNone(self.manifest.resolve_in_flight())

    def test_finishing_an_item_clears_it(self):
        self.manifest.mark_in_flight(self.record, 'design')
        self.manifest.record(result(version=3), planned=planned())
        self.assertIsNone(self.manifest.in_flight)
        self.assertIsNone(self.manifest.resolve_in_flight())

    def test_one_death_is_forgiven(self):
        self.assertEqual(self.die(), ('Lid', 1, False, 'other'))
        self.assertIsNone(self.manifest.entry_for('id-1'))

    def test_a_second_death_gives_up_on_that_version(self):
        self.die()
        self.assertEqual(self.die(), ('Lid', 2, True, 'other'))
        entry = self.manifest.entry_for('id-1')
        self.assertIs(entry.result.failure, Failure.STALLED)
        self.assertEqual(decide(entry, 3, True),
                         Decision(False, ReexportReason.GAVE_UP_AFTER_STALLS))

    def test_a_new_version_gets_another_chance(self):
        self.die()
        self.die()
        self.assertTrue(decide(self.manifest.entry_for('id-1'), 4, True).export)

    def test_a_full_reexport_gets_another_chance(self):
        self.die()
        self.die()
        self.assertTrue(decide(self.manifest.entry_for('id-1'), 3, True,
                               full_reexport=True).export)

    def test_deaths_on_an_older_version_do_not_count(self):
        self.die()
        self.record = self.record.__class__(**dict(self.record.__dict__, version_number=4))
        self.assertEqual(self.die(), ('Lid', 1, False, 'other'))

    def test_giving_up_keeps_the_last_good_files_on_record(self):
        self.manifest.record(result(version=2), planned=planned())
        self.die()
        self.die()
        self.assertEqual(len(self.manifest.entry_for('id-1').on_disk), 2)

    def test_a_success_clears_the_death_count(self):
        self.die()
        self.manifest.record(result(version=3), planned=planned())
        self.assertNotIn('id-1', self.manifest.deaths)

    def test_survives_serialising(self):
        self.manifest.mark_in_flight(self.record, 'design')
        restored = Manifest.loads(self.manifest.dumps())
        self.assertEqual(restored.in_flight['item_id'], 'id-1')
        self.assertEqual(restored.resolve_in_flight(), ('Lid', 1, False, 'other'))

    def test_every_record_is_counted(self):
        before = self.manifest.records_written
        self.manifest.record(result(), planned=planned())
        self.assertEqual(self.manifest.records_written, before + 1)


class GivingUpAfterStalls(unittest.TestCase):

    def test_a_give_up_after_watchdog_kills_says_it_may_just_be_large(self):
        from fusion_exporter.core.items import ItemRecord
        manifest = Manifest(export_target=TARGET)
        record = ItemRecord(item_id='id-1', name='Gearbox', extension='f3d',
                            fusion_path=('P',), version_number=1, location_ids=('p',))
        for _ in range(2):
            manifest.mark_in_flight(record, 'design')
            manifest.resolve_in_flight(cause='stalled')
        detail = manifest.entry_for('id-1').result.detail
        self.assertIn('stall timeout', detail)
        self.assertIn('stall_timeout_minutes', detail)

    def test_crashes_are_worded_as_crashes(self):
        from fusion_exporter.core.items import ItemRecord
        manifest = Manifest(export_target=TARGET)
        record = ItemRecord(item_id='id-1', name='Gearbox', extension='f3d',
                            fusion_path=('P',), version_number=1, location_ids=('p',))
        for _ in range(2):
            manifest.mark_in_flight(record, 'design')
            manifest.resolve_in_flight(cause='died')
        self.assertIn('Fusion stopped 2 times', manifest.entry_for('id-1').result.detail)


class WhatADeathLeaves(unittest.TestCase):
    """Observed 2026-12-06: nty2's Fusion Archive was written and in place when its
    STEP export hung; the give-up record listed no files, so a good 178 MB archive
    was unknown to the manifest and unmentioned in the Run Report."""

    def setUp(self):
        import tempfile
        from fusion_exporter.core.items import ItemRecord
        self._tmp = tempfile.TemporaryDirectory()
        self.target = self._tmp.name
        self.manifest = Manifest(export_target=self.target)
        self.record = ItemRecord(item_id='id-1', name='nty2', extension='f3d',
                                 fusion_path=('FreeRoaming',), version_number=1,
                                 location_ids=('p',))
        self.archive = os.path.join(self.target, 'FreeRoaming', 'f3d', 'nty2.f3d')

    def tearDown(self):
        self._tmp.cleanup()

    def put_archive(self):
        os.makedirs(os.path.dirname(self.archive), exist_ok=True)
        with open(self.archive, 'wb') as handle:
            handle.write(b'x' * 7)

    def die(self, write_archive=True, cause='stalled'):
        """One attempt that writes the archive (or not), then dies in STEP."""
        self.manifest.mark_in_flight(self.record, 'design')
        self.manifest.note_exporting('f3d')
        if write_archive:
            self.put_archive()
            self.manifest.note_written('f3d', WrittenFile(self.archive, 7))
        self.manifest.note_exporting('step')
        return self.manifest.resolve_in_flight(cause=cause)

    def test_the_archive_written_before_the_hang_is_kept_on_record(self):
        self.die()
        self.die()
        entry = self.manifest.entry_for('id-1')
        self.assertEqual(entry.result.outcome, Outcome.FAILED)
        self.assertEqual(entry.on_disk, (os.path.join('FreeRoaming', 'f3d', 'nty2.f3d'),))
        self.assertIn('written before that and kept', entry.result.detail)

    def test_it_says_which_export_it_died_in(self):
        self.assertEqual(self.die()[3], 'step')
        self.die()
        self.assertIn('each time in the STEP export',
                      self.manifest.entry_for('id-1').result.detail)

    def test_an_archive_from_the_first_attempt_counts_if_the_second_wrote_none(self):
        self.die()
        self.die(write_archive=False)
        self.assertEqual(len(self.manifest.entry_for('id-1').on_disk), 1)

    def test_a_file_gone_since_is_not_claimed(self):
        self.die()
        os.remove(self.archive)
        self.die(write_archive=False)
        self.assertEqual(self.manifest.entry_for('id-1').on_disk, ())

    def test_the_progress_survives_serialising(self):
        self.manifest.mark_in_flight(self.record, 'design')
        self.put_archive()
        self.manifest.note_written('f3d', WrittenFile(self.archive, 7))
        self.manifest.note_exporting('step')
        restored = Manifest.loads(self.manifest.dumps())
        restored.export_target = self.target
        self.assertEqual(restored.in_flight['exporting'], 'step')
        self.assertEqual(restored.in_flight['written'][0]['path'],
                         os.path.join('FreeRoaming', 'f3d', 'nty2.f3d'))


if __name__ == '__main__':
    unittest.main()

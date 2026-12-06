"""The real runner, end to end, against a fake Fusion and a real folder.

PLAN.md M4's exit criterion is a comparison of trees: a second run over an
unchanged project costs only the traversal, and a run killed half-way and
restarted produces the same tree as one that never stopped. These tests run the
actual runner -- planning, exporting, staging, the manifest, notes, the report --
twice and more, and compare what is on disk.
"""

import json
import os
import shutil
import tempfile
import unittest

from tests import fakefusion as ff

runner = None


def setUpModule():
    global runner
    ff.install()
    from fusion_exporter.fusion import runner as imported
    runner = imported


def tearDownModule():
    ff.uninstall()


def build_world():
    """Gearbox/                Gearbox (assembly of Bolt, Cover), Frame (of Scan)
       Gearbox/Parts/          Bolt, Cover, Scan (mesh-only), supplier-bracket.step
       Gearbox/Drawings/       Sheet 1 (a drawing)"""
    world = ff.World()
    project = ff.Project('p1', 'Gearbox')
    world.hub.projects.append(project)
    root = project.rootFolder
    parts = ff.Folder('f-parts', 'Parts')
    drawings = ff.Folder('f-drawings', 'Drawings')
    root.folders.extend([parts, drawings])

    bolt, cover, scan, upload = ff.add(
        world, parts,
        ff.DataFile('d-bolt', 'Bolt'),
        ff.DataFile('d-cover', 'Cover'),
        ff.DataFile('d-scan', 'Scan', solids=0, meshes=2),
        ff.DataFile('u-bracket', 'supplier-bracket', extension='step'))
    gearbox, frame = ff.add(
        world, root,
        ff.DataFile('d-gearbox', 'Gearbox', children=[bolt, cover]),
        ff.DataFile('d-frame', 'Frame', children=[scan]))
    ff.add(world, drawings, ff.DataFile('d-sheet', 'Sheet 1', extension='f2d'))

    world.items = dict(bolt=bolt, cover=cover, scan=scan, upload=upload,
                       gearbox=gearbox, frame=frame)
    world.parts, world.root = parts, root
    return world


def tree(target):
    """Every output file and its bytes, ignoring the tool's own metadata folder and
    the timestamp line of a links-only note."""
    found = {}
    for base, dirs, names in os.walk(target):
        dirs[:] = [d for d in dirs if d != '_fusion-exporter']
        for name in names:
            path = os.path.join(base, name)
            with open(path, 'rb') as handle:
                data = handle.read()
            if name == 'READ-ME-links-only.txt':
                data = b'\n'.join(line for line in data.split(b'\n')
                                  if not line.startswith(b'Written '))
            found[os.path.relpath(path, target)] = data
    return found


def read(target, *parts):
    with open(os.path.join(target, *parts), 'rb') as handle:
        return handle.read()


class RunnerTestCase(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.target = os.path.join(self._tmp.name, 'Export')
        self.world = build_world()
        self.log = []

    def tearDown(self):
        self._tmp.cleanup()

    def run_export(self, target=None, **options):
        before = (self.world.opens, self.world.downloads)
        results, summary = runner.run_skeleton(
            self.world.app(), 'Gearbox', target or self.target,
            log=self.log.append, **options)
        self.opened = self.world.opens - before[0]
        self.downloaded = self.world.downloads - before[1]
        return results, summary

    def manifest(self, target=None):
        with open(os.path.join(target or self.target, '_fusion-exporter',
                               'manifest.json'), encoding='utf-8') as handle:
            return json.load(handle)

    def latest_report(self, target=None):
        folder = os.path.join(target or self.target, '_fusion-exporter')
        reports = sorted(n for n in os.listdir(folder) if n.endswith('.json')
                         and n.startswith('run-'))
        with open(os.path.join(folder, reports[-1]), encoding='utf-8') as handle:
            return json.load(handle)


class FirstRun(RunnerTestCase):

    def test_exports_everything_it_should(self):
        results, summary = self.run_export()
        self.assertEqual(self.opened, 5)       # five Designs
        self.assertEqual(self.downloaded, 1)   # one upload
        files = tree(self.target)
        part = os.path.join('Gearbox', 'Parts')
        self.assertEqual(files[os.path.join(part, 'f3d', 'Bolt.f3d')], b'f3d:Bolt:v1')
        self.assertIn(os.path.join(part, 'step', 'Bolt.step'), files)
        self.assertIn(os.path.join(part, 'original', 'supplier-bracket.step'), files)
        # Mesh-only: an archive and no STEP.
        self.assertIn(os.path.join(part, 'f3d', 'Scan.f3d'), files)
        self.assertNotIn(os.path.join(part, 'step', 'Scan.step'), files)
        # One note for the folder holding both assemblies.
        note = files[os.path.join('Gearbox', 'f3d', 'READ-ME-links-only.txt')]
        self.assertIn(b'Gearbox.f3d', note)
        self.assertIn(b'Frame.f3d', note)
        self.assertEqual(summary['unchanged'], 0)
        self.assertIsNotNone(summary['report'])

    def test_marks_the_run_complete(self):
        self.run_export()
        self.assertFalse(self.manifest()['run_in_progress'])


class SecondRun(RunnerTestCase):
    """The M4 exit criterion, first half."""

    def test_an_unchanged_project_costs_only_the_traversal(self):
        self.run_export()
        first = tree(self.target)
        results, summary = self.run_export()
        self.assertEqual(self.opened, 0)
        self.assertEqual(self.downloaded, 0)
        self.assertEqual(summary['unchanged'], 6)  # five Designs and the upload
        self.assertEqual(tree(self.target), first)

    def test_warned_designs_are_not_reopened(self):
        # The M4 change to SPEC 9.2: assemblies and the mesh-only Design are
        # Exported With Warning every time, and must still count as up to date.
        self.run_export()
        results, _ = self.run_export()
        carried = {r.item_id for r in results}
        self.assertTrue({'d-gearbox', 'd-frame', 'd-scan'} <= carried)
        self.assertEqual(self.opened, 0)

    def test_unchanged_items_still_appear_in_the_report(self):
        self.run_export()
        self.run_export()
        report = self.latest_report()
        self.assertEqual(report['counts']['unchanged'], 6)
        bolt = next(i for i in report['items'] if i['item_id'] == 'd-bolt')
        self.assertTrue(bolt['unchanged'])
        self.assertEqual(bolt['files'][0]['path'],
                         os.path.join('Gearbox', 'Parts', 'f3d', 'Bolt.f3d'))

    def test_a_new_version_is_the_only_reexport(self):
        self.run_export()
        self.world.items['cover'].versionNumber = 2
        self.run_export()
        self.assertEqual(self.opened, 1)
        part = os.path.join('Gearbox', 'Parts', 'f3d')
        self.assertEqual(read(self.target, part, 'Cover.f3d'), b'f3d:Cover:v2')
        self.assertEqual(read(self.target, part, 'Bolt.f3d'), b'f3d:Bolt:v1')

    def test_a_changed_option_reexports_every_design(self):
        self.run_export()
        self.run_export(force_visibility=True)
        self.assertEqual(self.opened, 5)
        self.assertEqual(self.downloaded, 0)  # uploads are not affected by it

    def test_a_file_removed_by_hand_is_restored(self):
        self.run_export()
        os.unlink(os.path.join(self.target, 'Gearbox', 'Parts', 'step', 'Bolt.step'))
        self.run_export()
        self.assertEqual(self.opened, 1)
        self.assertTrue(os.path.exists(
            os.path.join(self.target, 'Gearbox', 'Parts', 'step', 'Bolt.step')))

    def test_full_reexport_does_everything_again(self):
        self.run_export()
        self.run_export(full_reexport=True)
        self.assertEqual(self.opened, 5)
        self.assertEqual(self.downloaded, 1)


class Resumption(RunnerTestCase):
    """The M4 exit criterion, second half."""

    def test_a_killed_run_resumes_to_the_same_tree(self):
        uninterrupted = os.path.join(self._tmp.name, 'Uninterrupted')
        self.run_export(target=uninterrupted)

        # Kill on the third export call: Gearbox (two calls) is done, Frame dies.
        self.world.kill_at_export = self.world.exports + 3
        with self.assertRaises(ff.Killed):
            self.run_export()
        self.assertTrue(self.manifest()['run_in_progress'])

        self.world.kill_at_export = None
        self.run_export()
        self.assertEqual(self.opened, 4)   # Gearbox was not reopened
        self.assertFalse(self.manifest()['run_in_progress'])
        self.assertEqual(tree(self.target), tree(uninterrupted))

    def test_a_kill_leaves_nothing_in_staging(self):
        self.world.kill_at_export = 3
        with self.assertRaises(ff.Killed):
            self.run_export()
        staging = os.path.join(self.target, '_fusion-exporter', 'staging')
        self.assertEqual(os.listdir(staging) if os.path.isdir(staging) else [], [])


class Orphans(RunnerTestCase):

    def test_a_renamed_design_leaves_its_old_files_reported_and_in_place(self):
        self.run_export()
        self.world.items['bolt'].name = 'Bolt-M8'
        _, summary = self.run_export()
        part = os.path.join('Gearbox', 'Parts')
        files = tree(self.target)
        self.assertIn(os.path.join(part, 'f3d', 'Bolt-M8.f3d'), files)
        self.assertIn(os.path.join(part, 'f3d', 'Bolt.f3d'), files)  # never deleted
        orphans = {o['path']: o['reason'] for o in self.latest_report()['orphans']}
        self.assertEqual(orphans, {
            os.path.join(part, 'f3d', 'Bolt.f3d'): 'renamed_or_moved',
            os.path.join(part, 'step', 'Bolt.step'): 'renamed_or_moved'})
        self.assertEqual(summary['orphans'], 2)

    def test_a_deleted_design_leaves_its_files_reported_and_in_place(self):
        self.run_export()
        self.world.parts.files.remove(self.world.items['cover'])
        self.run_export()
        self.assertIn(os.path.join('Gearbox', 'Parts', 'f3d', 'Cover.f3d'),
                      tree(self.target))
        reasons = {o['reason'] for o in self.latest_report()['orphans']}
        self.assertEqual(reasons, {'deleted_in_fusion'})
        self.assertNotIn('d-cover', {e['result']['item_id']
                                     for e in self.manifest()['entries']})

    def test_orphans_are_remembered_until_someone_removes_them(self):
        self.run_export()
        self.world.parts.files.remove(self.world.items['cover'])
        self.run_export()
        self.run_export()  # nothing new found, but the orphans are still there
        self.assertEqual(len(self.latest_report()['orphans']), 2)
        os.unlink(os.path.join(self.target, 'Gearbox', 'Parts', 'f3d', 'Cover.f3d'))
        self.run_export()
        self.assertEqual(len(self.latest_report()['orphans']), 1)


class Notes(RunnerTestCase):

    def note(self):
        return read(self.target, 'Gearbox', 'f3d', 'READ-ME-links-only.txt')

    def test_a_carried_forward_assembly_stays_in_its_folders_note(self):
        # Only Gearbox changes; Frame is carried forward. The note is rewritten
        # for the whole folder and must not forget Frame.
        self.run_export()
        self.world.items['gearbox'].versionNumber = 2
        self.run_export()
        self.assertEqual(self.opened, 1)
        self.assertIn(b'Gearbox.f3d', self.note())
        self.assertIn(b'Frame.f3d', self.note())

    def test_a_note_whose_assemblies_are_gone_is_retired_not_deleted(self):
        self.run_export()
        self.world.root.files.clear()
        self.run_export()
        self.assertFalse(os.path.exists(os.path.join(
            self.target, 'Gearbox', 'f3d', 'READ-ME-links-only.txt')))
        self.assertTrue(os.path.exists(os.path.join(
            self.target, '_fusion-exporter', 'superseded', 'Gearbox', 'f3d',
            'READ-ME-links-only.txt')))


def add_projects(world):
    """Two more projects in the Hub: Jigs, and gearbox -- a case-only clash with
    Gearbox at the Export Target root."""
    jigs = ff.Project('p2', 'Jigs')
    clash = ff.Project('p3', 'gearbox')
    world.hub.projects.extend([jigs, clash])
    ff.add(world, jigs.rootFolder, ff.DataFile('d-clamp', 'Clamp'))
    ff.add(world, clash.rootFolder, ff.DataFile('d-other', 'Other'))
    return jigs, clash


class ConfiguredRuns(RunnerTestCase):
    """runner.run with a RunConfig, as the add-in calls it."""

    def config(self, *project_ids, **changes):
        from fusion_exporter.core.config import ProjectRef, RunConfig
        names = {p.id: p.name for p in self.world.hub.projects}
        return RunConfig(export_target=self.target, hub_id='hub-1',
                         hub_name='Personal',
                         projects=tuple(ProjectRef(i, names.get(i, '')) for i in project_ids),
                         **changes)

    def run_config(self, config, **kwargs):
        before = self.world.opens
        results, summary = runner.run(self.world.app(), config,
                                      log=self.log.append, **kwargs)
        self.opened = self.world.opens - before
        return results, summary

    def test_several_projects_in_one_run(self):
        add_projects(self.world)
        self.run_config(self.config('p1', 'p2'))
        files = tree(self.target)
        self.assertIn(os.path.join('Jigs', 'f3d', 'Clamp.f3d'), files)
        self.assertEqual(self.opened, 6)

    def test_a_projects_directory_does_not_depend_on_what_else_is_selected(self):
        # Gearbox and gearbox clash at the root. Gearbox must get the same
        # directory whether or not gearbox is selected, or selecting one more
        # project would rename an existing tree.
        add_projects(self.world)
        self.run_config(self.config('p1'))
        alone = sorted(d for d in os.listdir(self.target) if d != '_fusion-exporter')
        self.run_config(self.config('p1', 'p3'))
        together = sorted(d for d in os.listdir(self.target) if d != '_fusion-exporter')
        self.assertEqual(len(alone), 1)
        self.assertIn(alone[0], together)
        self.assertTrue(alone[0].startswith('Gearbox ['))
        self.assertEqual(self.opened, 1)  # only gearbox's Design; Gearbox unchanged

    def test_a_project_that_no_longer_exists_is_skipped_with_a_warning(self):
        from fusion_exporter.core.config import ProjectRef
        config = self.config('p1').replace(
            projects=(ProjectRef('p1', 'Gearbox'), ProjectRef('gone', 'Old')))
        self.run_config(config)
        self.assertTrue(any('no longer exists' in line for line in self.log))
        self.assertEqual(self.opened, 5)

    def test_an_unreachable_hub_is_an_error(self):
        with self.assertRaises(LookupError):
            self.run_config(self.config('p1').replace(hub_id='hub-x'))

    def test_progress_is_reported_from_walking_to_the_end(self):
        seen = []
        self.run_config(self.config('p1'),
                        progress=lambda done, total, message: seen.append((done, total)))
        self.assertTrue(any(total is None for _done, total in seen))  # walking
        self.assertEqual(seen[-1], (6, 6))  # five Designs and one upload

    def test_a_broken_progress_display_does_not_stop_the_export(self):
        def broken(done, total, message):
            raise RuntimeError('dialog gone')
        self.run_config(self.config('p1'), progress=broken)
        self.assertEqual(self.opened, 5)


class DocumentsThatWillNotClose(ConfiguredRuns):
    """SPEC.md 14.9: if the export ran while a command was still active, every
    close would fail. The files would still be right, so only this count, in
    every report and log, can show it."""

    def test_a_close_that_raises_is_counted_and_logged(self):
        self.world.close_fails = 'raise'
        _, summary = self.run_config(self.config('p1'))
        self.assertEqual(summary['documents_not_closed'], 5)
        self.assertEqual(self.latest_report()['metrics']['documents_not_closed'], 5)
        self.assertTrue(any('could not close Bolt: RuntimeError' in line
                            for line in self.log))
        # The Items themselves are unaffected.
        self.assertIn(os.path.join('Gearbox', 'Parts', 'f3d', 'Bolt.f3d'),
                      tree(self.target))

    def test_a_close_that_returns_false_counts_too(self):
        self.world.close_fails = 'false'
        _, summary = self.run_config(self.config('p1'))
        self.assertEqual(summary['documents_not_closed'], 5)

    def test_a_clean_run_reports_none(self):
        _, summary = self.run_config(self.config('p1'))
        self.assertEqual(summary['documents_not_closed'], 0)


class Cancellation(ConfiguredRuns):

    def test_cancelling_between_items_stops_and_resumes(self):
        # Cancel once two Items are done, as a person pressing Cancel would.
        progress_seen = []

        def track(done, total, message):
            progress_seen.append((done, total))

        def cancel_after_two_items():
            return any(total is not None and done >= 2 for done, total in progress_seen)

        uninterrupted = os.path.join(self._tmp.name, 'Uninterrupted')
        self.run_config(self.config('p1').replace(export_target=uninterrupted))

        _, summary = self.run_config(self.config('p1'), progress=track,
                                     should_cancel=cancel_after_two_items)
        self.assertEqual(summary['stopped'], 'cancelled by the user')
        self.assertTrue(self.manifest()['run_in_progress'])
        first_opens = self.opened
        self.assertLess(first_opens, 5)

        self.run_config(self.config('p1'))
        self.assertEqual(first_opens + self.opened, 5)  # nothing done twice
        self.assertEqual(tree(self.target), tree(uninterrupted))

    def test_cancelling_while_walking_exports_nothing_and_deletes_nothing(self):
        self.run_config(self.config('p1'))
        # Cancel on the first folder of the second run: the walk is incomplete,
        # so nothing it did not reach may be taken for deleted.
        _, summary = self.run_config(self.config('p1'), should_cancel=lambda: True)
        self.assertIn('while reading', summary['stopped'])
        self.assertEqual(self.opened, 0)
        self.assertEqual(self.latest_report()['orphans'], [])
        self.assertEqual(len(self.manifest()['entries']), 7)

    def _latest_markdown(self):
        folder = os.path.join(self.target, '_fusion-exporter')
        name = sorted(n for n in os.listdir(folder)
                      if n.startswith('run-') and n.endswith('.md'))[-1]
        with open(os.path.join(folder, name), encoding='utf-8') as handle:
            return handle.read()

    def test_a_first_run_stopped_while_walking_calls_no_folder_empty(self):
        # The first real run: cancelled after reading 68 folders, and reported
        # all 68 as "empty", because nothing had been planned yet.
        add_projects(self.world)
        asked = []

        def cancel_on_third_folder():
            asked.append(True)
            return len(asked) >= 3
        self.run_config(self.config('p1', 'p2', 'p3'),
                        should_cancel=cancel_on_third_folder)
        report = self.latest_report()
        self.assertFalse(report['walk_complete'])
        self.assertIsNone(report['empty_folders'])  # unknown, not none
        self.assertEqual(report['folders_read'], 3)
        self.assertEqual(report['projects_read'], 1)
        text = self._latest_markdown()
        self.assertIn('Not judged', text)
        self.assertIn('3 folders in 1 of 3 Fusion Projects had been read', text)
        self.assertNotIn('| empty |', text)

    def test_a_run_stopped_part_way_does_not_call_unreached_folders_empty(self):
        uninterrupted = os.path.join(self._tmp.name, 'Uninterrupted')
        self.run_config(self.config('p1').replace(export_target=uninterrupted))
        with open(sorted(
                os.path.join(uninterrupted, '_fusion-exporter', n)
                for n in os.listdir(os.path.join(uninterrupted, '_fusion-exporter'))
                if n.startswith('run-') and n.endswith('.json'))[-1],
                encoding='utf-8') as handle:
            truly_empty = {tuple(f['location_ids'])
                           for f in json.load(handle)['empty_folders']}

        seen = []
        self.run_config(self.config('p1'),
                        progress=lambda done, total, message: seen.append(total),
                        should_cancel=lambda: any(t is not None for t in seen))
        reported = {tuple(f['location_ids'])
                    for f in self.latest_report()['empty_folders']}
        # Only folders that really produce nothing, never one still waiting.
        self.assertTrue(reported <= truly_empty, reported - truly_empty)
        self.assertTrue(truly_empty)  # the Drawings folder, at least

    def test_walking_says_how_far_it_has_got(self):
        add_projects(self.world)
        messages = []
        self.run_config(self.config('p1', 'p2'),
                        progress=lambda done, total, message: messages.append(
                            (total, message)))
        walking = [m for total, m in messages if total is None]
        self.assertTrue(walking[0].startswith('Reading Fusion Project 1 of 2'))
        self.assertTrue(walking[-1].startswith('Reading Fusion Project 2 of 2'))
        read = [line for line in self.log if line.startswith('  read ')]
        self.assertEqual(len(read), 2)
        self.assertTrue(read[0].startswith('  read Gearbox (1/2): '))
        self.assertIn('items', read[0])

    def test_a_stop_file_stops_the_run_and_is_consumed(self):
        os.makedirs(os.path.join(self.target, '_fusion-exporter'))
        stop = os.path.join(self.target, '_fusion-exporter', 'STOP')

        def create_stop_after_walk(done, total, message):
            if total is not None and done == 1:
                open(stop, 'w').close()
        _, summary = self.run_config(self.config('p1'), progress=create_stop_after_walk)
        self.assertEqual(summary['stopped'], 'stop requested by a STOP file')
        self.assertFalse(os.path.exists(stop))

    def test_a_stale_stop_file_does_not_stop_the_next_run(self):
        os.makedirs(os.path.join(self.target, '_fusion-exporter'))
        open(os.path.join(self.target, '_fusion-exporter', 'STOP'), 'w').close()
        _, summary = self.run_config(self.config('p1'))
        self.assertIsNone(summary['stopped'])


class FullReexport(ConfiguredRuns):

    def test_on_started_runs_after_the_request_is_recorded(self):
        recorded = []

        def check():
            recorded.append(self.manifest()['full_reexport_generation'])
        self.run_config(self.config('p1', full_reexport=True), on_started=check)
        self.assertEqual(recorded, [1])

    def test_a_killed_full_reexport_resumes_instead_of_starting_over(self):
        # The M6 hazard: with the request left standing, every supervised restart
        # would redo everything. Recorded as a generation, it resumes.
        self.run_config(self.config('p1'))
        self.world.kill_at_export = self.world.exports + 3
        with self.assertRaises(ff.Killed):
            self.run_config(self.config('p1', full_reexport=True))
        self.world.kill_at_export = None
        self.run_config(self.config('p1'))  # request consumed: flag now off
        self.assertEqual(self.opened, 4)    # only what the killed run had not redone
        _, _ = self.run_config(self.config('p1'))
        self.assertEqual(self.opened, 0)    # and then everything is current


class Chunks(ConfiguredRuns):
    """SPEC.md 10.2: a run stops cleanly after chunk_size Designs, marked in
    progress, and the next run picks up where it stopped."""

    def test_chunks_add_up_to_an_uninterrupted_run(self):
        uninterrupted = os.path.join(self._tmp.name, 'Uninterrupted')
        self.run_config(self.config('p1').replace(export_target=uninterrupted))

        opened, rounds = 0, 0
        while True:
            _, summary = self.run_config(self.config('p1'), chunk_size=2)
            opened += self.opened
            rounds += 1
            if not summary['chunk_done']:
                break
            self.assertTrue(self.manifest()['run_in_progress'])
        self.assertEqual(opened, 5)
        self.assertEqual(rounds, 3)
        self.assertFalse(self.manifest()['run_in_progress'])
        self.assertEqual(tree(self.target), tree(uninterrupted))

    def test_a_chunk_that_ends_exactly_with_the_work_is_complete(self):
        _, summary = self.run_config(self.config('p1'), chunk_size=5)
        # Five Designs: the fifth fills the chunk, then only the upload is left,
        # which does not count against it.
        self.assertFalse(summary['chunk_done'])
        self.assertFalse(self.manifest()['run_in_progress'])

    def test_the_heartbeat_beats_while_walking_and_exporting(self):
        beats = []
        self.run_config(self.config('p1'), heartbeat=lambda: beats.append(1))
        self.assertGreater(len(beats), 3 + 6)  # every folder, and around each Item


class InFlightRecovery(ConfiguredRuns):

    def test_a_killed_item_is_named_on_the_next_run_and_tried_once_more(self):
        self.world.kill_at_export = 3
        with self.assertRaises(ff.Killed):
            self.run_config(self.config('p1'))
        self.assertEqual(self.manifest()['in_flight']['name'], 'Frame')
        self.world.kill_at_export = None
        self.run_config(self.config('p1'))
        self.assertTrue(any('Fusion stopped while exporting Frame' in line
                            for line in self.log))
        self.assertIn(os.path.join('Gearbox', 'f3d', 'Frame.f3d'), tree(self.target))


class FreeSpace(ConfiguredRuns):

    def test_clearly_insufficient_space_stops_before_any_export(self):
        _, summary = self.run_config(self.config('p1'), disk_free=lambda path: 1024)
        self.assertIn('not enough free space', summary['stopped'])
        self.assertEqual(self.opened, 0)
        self.assertTrue(self.manifest()['run_in_progress'])


class StoppedRunsKeepNotesWhole(ConfiguredRuns):
    """The latent bug found at the start of M6: a run that stopped early rendered
    the links-only notes from only the Items it reached, retiring notes in folders
    it never got to."""

    def note_path(self):
        return os.path.join(self.target, 'Gearbox', 'f3d', 'READ-ME-links-only.txt')

    def test_a_run_stopped_before_any_item_keeps_the_note(self):
        self.run_config(self.config('p1'))
        self.world.items['gearbox'].versionNumber = 2
        seen = []

        def stop_once_planned():
            return any(total is not None for _done, total in seen)
        self.run_config(self.config('p1'),
                        progress=lambda d, t, m: seen.append((d, t)),
                        should_cancel=stop_once_planned)
        self.assertEqual(self.opened, 0)
        self.assertTrue(os.path.exists(self.note_path()))
        with open(self.note_path(), 'rb') as handle:
            note = handle.read()
        self.assertIn(b'Gearbox.f3d', note)
        self.assertIn(b'Frame.f3d', note)

    def test_a_chunked_run_keeps_the_note_whole(self):
        self.run_config(self.config('p1'))
        self.world.items['bolt'].versionNumber = 2
        self.world.items['scan'].versionNumber = 2
        self.run_config(self.config('p1'), chunk_size=1)
        with open(self.note_path(), 'rb') as handle:
            note = handle.read()
        self.assertIn(b'Gearbox.f3d', note)
        self.assertIn(b'Frame.f3d', note)
        self.assertFalse(os.path.exists(os.path.join(
            self.target, '_fusion-exporter', 'superseded', 'Gearbox', 'f3d',
            'READ-ME-links-only.txt')))


class Guards(RunnerTestCase):

    def test_a_newer_manifest_stops_the_run_untouched(self):
        meta = os.path.join(self.target, '_fusion-exporter')
        os.makedirs(meta)
        path = os.path.join(meta, 'manifest.json')
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump({'version': 99}, handle)
        with self.assertRaises(RuntimeError) as caught:
            self.run_export()
        self.assertIn('Move it aside', str(caught.exception))
        with open(path, encoding='utf-8') as handle:
            self.assertEqual(json.load(handle), {'version': 99})
        self.assertEqual(self.world.opens, 0)


class OneRunAtATime(ConfiguredRuns):

    def test_a_run_cannot_start_inside_another(self):
        nested = []

        def try_a_second_run():
            try:
                runner.run(self.world.app(), self.config('p1'), log=lambda line: None)
            except runner.AlreadyRunning as error:
                nested.append(error)
        self.run_config(self.config('p1'), on_started=try_a_second_run)
        self.assertEqual(len(nested), 1)
        self.assertEqual(self.opened, 5)  # the first run was unaffected

    def test_the_guard_is_released_even_when_a_run_fails(self):
        with self.assertRaises(LookupError):
            self.run_config(self.config('p1').replace(hub_id='hub-x'))
        self.assertFalse(runner.is_running())
        self.run_config(self.config('p1'))
        self.assertEqual(self.opened, 5)


class NotReached(ConfiguredRuns):
    """A chunk's report must not call Items it never reached unchanged."""

    def test_unreached_work_is_reported_as_not_reached(self):
        self.run_config(self.config('p1'))
        for name in ('bolt', 'cover', 'scan'):
            self.world.items[name].versionNumber = 2
        self.world.parts.files.append(ff.DataFile('d-new', 'Brand New'))
        self.world.parts.files[-1].world = self.world
        _, summary = self.run_config(self.config('p1'), chunk_size=1)
        self.assertTrue(summary['chunk_done'])

        report = self.latest_report()
        items = {i['item_id']: i for i in report['items']}
        reached = [i for i in ('d-bolt', 'd-cover', 'd-scan') if not items[i]['not_reached']]
        self.assertEqual(len(reached), 1)              # one Design per chunk
        for item_id in ('d-bolt', 'd-cover', 'd-scan'):
            if item_id not in reached:
                self.assertTrue(items[item_id]['not_reached'])
                self.assertFalse(items[item_id]['unchanged'])
        self.assertTrue(items['d-gearbox']['unchanged'])  # genuinely unchanged
        self.assertEqual([n['name'] for n in report['not_reached_new']], ['Brand New'])
        self.assertFalse(report['completed'])
        self.assertTrue(report['chunk_done'])

    def test_the_markdown_says_the_chunk_finished_and_lists_what_waits(self):
        self.run_config(self.config('p1'), chunk_size=1)
        folder = os.path.join(self.target, '_fusion-exporter')
        name = sorted(n for n in os.listdir(folder) if n.endswith('.md'))[-1]
        with open(os.path.join(folder, name), encoding='utf-8') as handle:
            text = handle.read()
        self.assertIn('**Chunk finished.**', text)
        self.assertIn('## Not reached in this run (5)', text)
        self.assertIn('never exported', text)


class NoReRecording(ConfiguredRuns):

    def test_an_unchanged_run_records_nothing(self):
        # Skipped drawings used to be re-recorded on every run, which the
        # supervisor read as progress.
        self.run_config(self.config('p1'))
        before = self.manifest()['records_written']
        self.run_config(self.config('p1'))
        self.assertEqual(self.manifest()['records_written'], before)


if __name__ == '__main__':
    unittest.main()

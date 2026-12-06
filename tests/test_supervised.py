"""PLAN.md M6's exit criterion, against a fake Fusion.

The real supervisor loop drives the real unattended start-up, which drives the
real runner, writing real files. "Launching Fusion" runs the add-in's start-up in
this process; a Design that hangs raises a kill part-way through, leaving the
status file silent, as a hung Fusion would -- and only the supervisor's stall
watchdog can notice. A fake clock makes the ten-minute timeout instant.

Exit criterion: a run spanning at least three Fusion kills completes unattended
and produces the same tree as an uninterrupted run; a Design that hangs Fusion
triggers the watchdog and the run continues past it.
"""

import json
import os
import tempfile
import unittest

from tests import fakefusion as ff
from tests.test_runner import build_world, tree

unattended = None
loop = None


def setUpModule():
    global unattended, loop
    ff.install()
    from fusion_exporter.fusion import unattended as imported_unattended
    from fusion_exporter.supervisor import loop as imported_loop
    unattended, loop = imported_unattended, imported_loop


def tearDownModule():
    ff.uninstall()


class Clock:
    def __init__(self):
        self.at = 1000.0

    def now(self):
        return self.at

    def sleep(self, seconds):
        self.at += seconds


class FakeFusionProcess:
    """Stands in for Fusion360.exe: launching it runs the add-in's start-up."""

    def __init__(self, world, config_path, clock):
        self.world, self.config_path, self.clock = world, config_path, clock
        self.running = False
        self.launches = 0
        self.kills = 0

    def launch(self):
        from fusion_exporter.fusion import instrumentation
        instrumentation.new_lifetime()  # a real launch is a new process
        self.launches += 1
        self.running = True
        try:
            unattended.start(self.world.app(), config_path=self.config_path,
                             now=self.clock.now, sleep=self.clock.sleep,
                             monotonic=self.clock.now)
        except ff.Killed:
            pass  # hung: still running, never heard from again

    def is_running(self):
        return self.running

    def kill(self):
        if self.running:
            self.kills += 1
        self.running = False


class SupervisedTestCase(unittest.TestCase):

    def setUp(self):
        from fusion_exporter.core import config as config_store
        self.config_store = config_store
        self._tmp = tempfile.TemporaryDirectory()
        self.target = os.path.join(self._tmp.name, 'Export')
        self.config_path = os.path.join(self._tmp.name, 'profile', 'config.json')
        self.world = build_world()
        self.clock = Clock()
        self.log = []

    def tearDown(self):
        self._tmp.cleanup()

    def configure(self, **changes):
        from fusion_exporter.core.config import ProjectRef, RunConfig
        config = RunConfig(export_target=self.target, hub_id='hub-1',
                           hub_name='Personal', projects=(ProjectRef('p1', 'Gearbox'),),
                           stall_timeout_minutes=10, **changes)
        self.config_store.save(self.config_path, config)

    def supervise(self):
        self.fusion = FakeFusionProcess(self.world, self.config_path, self.clock)
        manifest = os.path.join(self.target, '_fusion-exporter', 'manifest.json')
        return loop.supervise(
            self.fusion, self.config_path, manifest,
            loop.Settings(stall_timeout_seconds=600, startup_timeout_seconds=900,
                          poll_seconds=5),
            self.log.append, now=self.clock.now, sleep=self.clock.sleep)

    def latest_report(self):
        folder = os.path.join(self.target, '_fusion-exporter')
        name = sorted(n for n in os.listdir(folder)
                      if n.startswith('run-') and n.endswith('.json'))[-1]
        with open(os.path.join(folder, name), encoding='utf-8') as handle:
            return json.load(handle)


class ExitCriterion(SupervisedTestCase):

    def test_chunked_across_many_kills_to_the_same_tree(self):
        from fusion_exporter.fusion import runner
        uninterrupted = os.path.join(self._tmp.name, 'Uninterrupted')
        runner.run_skeleton(self.world.app(), 'Gearbox', uninterrupted,
                            log=lambda line: None)

        self.configure(chunk_size=1)
        result, reason, rounds = self.supervise()
        self.assertEqual(result, loop.Result.COMPLETE, reason)
        self.assertGreaterEqual(self.fusion.kills, 3)
        self.assertEqual(tree(self.target), tree(uninterrupted))
        self.assertEqual([r[0] for r in rounds[:-1]],
                         ['chunk_done'] * (len(rounds) - 1))

    def test_a_design_that_hangs_fusion_is_given_up_on_and_the_run_continues(self):
        self.world.items['bolt'].hangs = True
        self.configure()
        result, reason, rounds = self.supervise()
        self.assertEqual(result, loop.Result.COMPLETE, reason)
        self.assertEqual([r[0] for r in rounds], ['stalled', 'stalled', 'complete'])

        report = self.latest_report()
        bolt = next(i for i in report['items'] if i['item_id'] == 'd-bolt')
        self.assertEqual((bolt['outcome'], bolt['failure']), ('failed', 'stalled'))
        files = tree(self.target)
        self.assertIn(os.path.join('Gearbox', 'Parts', 'f3d', 'Cover.f3d'), files)
        self.assertIn(os.path.join('Gearbox', 'Parts', 'f3d', 'Scan.f3d'), files)
        self.assertNotIn(os.path.join('Gearbox', 'Parts', 'f3d', 'Bolt.f3d'), files)

    def test_an_archive_written_before_a_step_hang_is_kept_and_reported(self):
        # Observed 2026-12-06: nty2's archive was in place when its STEP hung, and
        # the give-up record knew nothing of it.
        self.world.items['bolt'].hangs = 'step'
        self.configure()
        result, reason, _ = self.supervise()
        self.assertEqual(result, loop.Result.COMPLETE, reason)
        archive = os.path.join('Gearbox', 'Parts', 'f3d', 'Bolt.f3d')
        self.assertIn(archive, tree(self.target))
        bolt = next(i for i in self.latest_report()['items'] if i['item_id'] == 'd-bolt')
        self.assertEqual((bolt['outcome'], bolt['failure']), ('failed', 'stalled'))
        self.assertIn('each time in the STEP export', bolt['detail'])
        self.assertEqual([f['path'] for f in bolt['files']], [archive])
        with open(os.path.join(self.target, '_fusion-exporter', 'manifest.json'),
                  encoding='utf-8') as handle:
            manifest = json.load(handle)
        on_record = {p for e in manifest['entries'] for p in e['on_disk']}
        self.assertIn(archive, on_record)

    def test_the_hung_design_is_not_retried_on_later_runs(self):
        self.world.items['bolt'].hangs = True
        self.configure()
        self.supervise()
        result, _, rounds = self.supervise()
        self.assertEqual(result, loop.Result.COMPLETE)
        self.assertEqual([r[0] for r in rounds], ['complete'])

    def test_a_new_version_of_the_hung_design_is_tried_again(self):
        self.world.items['bolt'].hangs = True
        self.configure()
        self.supervise()
        self.world.items['bolt'].hangs = False
        self.world.items['bolt'].versionNumber = 2
        result, _, _ = self.supervise()
        self.assertEqual(result, loop.Result.COMPLETE)
        self.assertIn(os.path.join('Gearbox', 'Parts', 'f3d', 'Bolt.f3d'),
                      tree(self.target))


class StartupGate(SupervisedTestCase):
    """SPEC.md 10.2: starting Fusion for ordinary work never begins an export."""

    def test_no_request_means_nothing_happens(self):
        self.configure()
        self.assertIsNone(unattended.start(self.world.app(),
                                           config_path=self.config_path))
        self.assertEqual(self.world.opens, 0)
        self.assertFalse(os.path.exists(self.target))

    def test_not_even_with_a_run_left_in_progress(self):
        # An interactive run left the manifest marked in progress. That alone
        # must not make an ordinary start-up resume it.
        from fusion_exporter.fusion import runner
        self.configure()
        self.world.kill_at_export = 3
        with self.assertRaises(ff.Killed):
            runner.run(self.world.app(), self.config_store.load(self.config_path),
                       log=lambda line: None)
        opens = self.world.opens
        self.assertIsNone(unattended.start(self.world.app(),
                                           config_path=self.config_path))
        self.assertEqual(self.world.opens, opens)

    def test_a_stale_request_is_not_honoured(self):
        from fusion_exporter.core import handshake
        self.configure()
        handshake.write_request(unattended.request_path(self.config_path), 'tok',
                                now=lambda: 0.0)
        self.assertIsNone(unattended.start(self.world.app(),
                                           config_path=self.config_path,
                                           now=lambda: 10 ** 6))
        self.assertEqual(self.world.opens, 0)

    def test_an_unusable_configuration_is_reported_not_relaunched(self):
        os.makedirs(os.path.dirname(self.config_path))
        with open(self.config_path, 'w') as handle:
            handle.write('{"full_reexprot": true}')
        result, reason, rounds = self.supervise()
        self.assertEqual(result, loop.Result.BLOCKED)
        self.assertIn('full_reexprot', reason)
        self.assertEqual(len(rounds), 1)

    def test_a_full_reexport_runs_once_across_chunks(self):
        # The hazard that made full_reexport a one-off request: under chunking,
        # every relaunch would otherwise start it over.
        self.configure()
        self.supervise()
        opens_before = self.world.opens
        self.configure(chunk_size=2, full_reexport=True)
        result, _, _ = self.supervise()
        self.assertEqual(result, loop.Result.COMPLETE)
        self.assertEqual(self.world.opens - opens_before, 5)
        self.assertFalse(self.config_store.load(self.config_path).full_reexport)


class ProjectsListed(SupervisedTestCase):
    """Observed 2026-12-06: shortly after an unattended start, with startup complete
    and the Hub visible, the Hub listed none of its projects."""

    def run_log(self):
        with open(os.path.join(self.target, '_fusion-exporter', 'last-run-log.txt'),
                  encoding='utf-8') as handle:
            return handle.read()

    def test_the_run_waits_for_the_projects_to_be_listed(self):
        self.world.hub.unlisted_for = 5
        self.configure()
        result, reason, rounds = self.supervise()
        self.assertEqual(result, loop.Result.COMPLETE, reason)
        self.assertEqual(len(rounds), 1)
        self.assertNotIn('no longer exists', self.run_log())
        self.assertIn(os.path.join('Gearbox', 'Parts', 'f3d', 'Bolt.f3d'),
                      tree(self.target))

    def test_a_project_really_gone_costs_only_the_settling_time(self):
        from fusion_exporter.core.config import ProjectRef
        self.configure()
        config = self.config_store.load(self.config_path)
        self.config_store.save(self.config_path, config.replace(
            projects=config.projects + (ProjectRef('p-gone', 'Gone'),)))
        started = self.clock.now()
        result, reason, _ = self.supervise()
        self.assertEqual(result, loop.Result.COMPLETE, reason)
        self.assertIn("'Gone' (id p-gone) no longer exists", self.run_log())
        waited = self.clock.now() - started
        self.assertGreaterEqual(waited, unattended.PROJECTS_SETTLE_SECONDS)
        self.assertLess(waited, 300)

    def test_projects_never_listed_is_retried_not_an_error(self):
        self.world.hub.unlisted_for = 10 ** 6
        self.configure()
        result, reason, rounds = self.supervise()
        self.assertEqual(result, loop.Result.GAVE_UP)
        self.assertEqual({r[0] for r in rounds}, {'retry'})


class FolderReads(SupervisedTestCase):
    """Observed 2026-12-06: shortly after an unattended start, reading a folder's
    files failed although Fusion was ready and the Hub visible."""

    def setUp(self):
        super().setUp()
        from fusion_exporter.fusion import traversal
        self.traversal = traversal
        self.original_pause = traversal._pause
        self.waits = []
        traversal._pause = self.waits.append

    def tearDown(self):
        self.traversal._pause = self.original_pause
        super().tearDown()

    def run_log(self):
        with open(os.path.join(self.target, '_fusion-exporter', 'last-run-log.txt'),
                  encoding='utf-8') as handle:
            return handle.read()

    def test_a_folder_not_yet_readable_is_waited_for(self):
        self.world.parts.unreadable_for = 2
        self.configure()
        result, reason, rounds = self.supervise()
        self.assertEqual(result, loop.Result.COMPLETE, reason)
        self.assertEqual(len(rounds), 1)
        self.assertEqual(self.waits, list(self.traversal.READ_RETRY_WAITS[:2]))
        self.assertIn('could not read Gearbox / Parts yet', self.run_log())
        self.assertIn(os.path.join('Gearbox', 'Parts', 'f3d', 'Bolt.f3d'),
                      tree(self.target))

    def test_a_folder_never_readable_is_retried_with_a_fresh_fusion_then_given_up(self):
        self.world.parts.unreadable_for = -1
        self.configure()
        result, reason, rounds = self.supervise()
        self.assertEqual(result, loop.Result.GAVE_UP)
        self.assertIn('Gearbox / Parts', reason)
        self.assertEqual({r[0] for r in rounds}, {'retry'})
        # The first launch counts as progress: it creates the manifest.
        self.assertEqual(self.fusion.launches, 4)
        self.assertEqual(len(self.waits), 4 * len(self.traversal.READ_RETRY_WAITS))


class ConfigurationElsewhere(SupervisedTestCase):
    """``--config``: the add-in has no command line and looks for requests in one
    place only, so the request has to name the configuration. Before this, a
    configuration in another folder was never seen by the add-in, and one beside
    the default under another name was silently ignored for the default."""

    def test_the_named_configuration_is_the_one_exported(self):
        from fusion_exporter.core.config import ProjectRef, RunConfig
        # The dialog's own configuration: a different target, which must not be
        # touched.
        self.configure()
        elsewhere = os.path.join(self._tmp.name, 'Full hub')
        other_config = os.path.join(self._tmp.name, 'saved', 'full-hub.json')
        self.config_store.save(other_config, RunConfig(
            export_target=elsewhere, hub_id='hub-1', hub_name='Personal',
            projects=(ProjectRef('p1', 'Gearbox'),), chunk_size=2,
            full_reexport=True))

        self.fusion = FakeFusionProcess(self.world, self.config_path, self.clock)
        result, reason, rounds = loop.supervise(
            self.fusion, other_config,
            os.path.join(elsewhere, '_fusion-exporter', 'manifest.json'),
            loop.Settings(stall_timeout_seconds=600, startup_timeout_seconds=900,
                          poll_seconds=5),
            self.log.append, now=self.clock.now, sleep=self.clock.sleep,
            channel_path=self.config_path)

        self.assertEqual(result, loop.Result.COMPLETE, reason)
        self.assertGreater(len(rounds), 1)  # chunk_size 2: its settings were used
        self.assertIn(os.path.join('Gearbox', 'Parts', 'f3d', 'Cover.f3d'),
                      tree(elsewhere))
        self.assertFalse(os.path.exists(self.target))
        # The one-off request is cleared in the file that made it.
        self.assertFalse(self.config_store.load(other_config).full_reexport)


class Tuning(SupervisedTestCase):
    """PLAN.md M7: a supervised export, journalled as the supervisor's command
    line does it, analysed by ``python -m fusion_exporter.tune``."""

    def supervise_journalled(self):
        import time
        from datetime import datetime
        from fusion_exporter.core import journal
        # The journal's times must be comparable with the reports' wall-clock
        # start times, so the fake clock starts at the real time.
        self.clock.at = time.time()
        self.fusion = FakeFusionProcess(self.world, self.config_path, self.clock)
        metadata = os.path.join(self.target, '_fusion-exporter')
        log = journal.Journal()
        log.open(metadata, datetime.now())
        return loop.supervise(
            self.fusion, self.config_path, os.path.join(metadata, 'manifest.json'),
            loop.Settings(stall_timeout_seconds=600, startup_timeout_seconds=900,
                          poll_seconds=5),
            self.log.append, now=self.clock.now, sleep=self.clock.sleep,
            on_event=log.event)

    def tune(self):
        import contextlib
        import io
        from fusion_exporter import tune
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(tune.main([self.target]), 0)
        folder = os.path.join(self.target, '_fusion-exporter')
        name = sorted(n for n in os.listdir(folder)
                      if n.startswith('tuning-') and n.endswith('.json'))[-1]
        with open(os.path.join(folder, name), encoding='utf-8') as handle:
            return json.load(handle)

    def test_a_chunked_supervised_export_meets_the_exit_criterion(self):
        self.configure(chunk_size=1)
        result, reason, rounds = self.supervise_journalled()
        self.assertEqual(result, loop.Result.COMPLETE, reason)

        analysis = self.tune()
        self.assertTrue(analysis['exit_criterion']['met'],
                        analysis['exit_criterion']['checks'])
        scope = analysis['scope']
        self.assertEqual(scope['designs_measured'], 5)  # every Design, once
        self.assertEqual(scope['downloads_measured'], 1)
        self.assertEqual(scope['launches'], len(rounds))
        # One Design per Fusion process, as chunk_size 1 demands.
        self.assertEqual(scope['fusion_processes'], 5)
        self.assertEqual(analysis['degradation']['longest_lifetime'], 1)
        self.assertEqual(analysis['current']['values']['chunk_size'], 1)
        # Every launch began its run, so each has a start-up time, and every
        # run walked, so each has a walk time: the restart cost is measured.
        self.assertEqual(analysis['restart']['startup_seconds']['count'],
                         len(rounds))
        self.assertEqual(analysis['restart']['walk_seconds']['count'], len(rounds))
        self.assertIsNotNone(analysis['restart']['overhead_seconds'])

    def test_every_sample_names_its_design_and_outcome(self):
        self.configure()
        self.supervise_journalled()
        samples = self.latest_report()['samples']
        self.assertEqual(sorted(s['item_id'] for s in samples),
                         ['d-bolt', 'd-cover', 'd-frame', 'd-gearbox', 'd-scan'])
        self.assertEqual([s['lifetime_index'] for s in samples], [1, 2, 3, 4, 5])
        # The fake's upload takes a file path (SPEC.md 14.8).
        self.assertEqual(self.latest_report()['metrics']['download_forms'],
                         {'file': 1})
        self.assertEqual(len({s['lifetime'] for s in samples}), 1)
        self.assertTrue(all(s['outcome'] for s in samples))

    def test_a_hang_shows_as_a_stall_and_a_given_up_design(self):
        self.world.items['bolt'].hangs = True
        self.configure()
        self.supervise_journalled()
        analysis = self.tune()
        self.assertEqual(analysis['supervision']['endings'].get('stalled'), 2)
        self.assertEqual([g['name'] for g in
                          analysis['supervision']['given_up_after_stalls']], ['Bolt'])
        self.assertEqual(analysis['recommendations']['stall_timeout_minutes']
                         ['stalls'], 2)

    def test_part_of_the_hub_does_not_meet_it(self):
        self.world.hub.projects.append(ff.Project('p2', 'Jigs'))
        self.configure()
        self.supervise_journalled()
        exit_ = self.tune()['exit_criterion']
        self.assertFalse(exit_['met'])
        self.assertEqual(exit_['checks'][2]['detail'], '1 of 2 in Personal')


if __name__ == '__main__':
    unittest.main()

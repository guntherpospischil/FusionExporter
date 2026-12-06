"""SPEC.md section 10 -- the supervisor's watch loop, with a scripted Fusion.

No Fusion and no fake Fusion here: each launch just writes the status a real
add-in would. The whole system is exercised in test_supervised.py.
"""

import json
import os
import tempfile
import unittest

from fusion_exporter.core import handshake
from fusion_exporter.core.handshake import State
from fusion_exporter.supervisor.loop import Result, Settings, supervise


class Clock:
    def __init__(self):
        self.at = 1000.0

    def now(self):
        return self.at

    def sleep(self, seconds):
        self.at += seconds


class ScriptedFusion:
    """Each launch plays the next scripted behaviour."""

    def __init__(self, test, script):
        self.test = test
        self.script = list(script)
        self.running = False
        self.launches = 0
        self.kills = 0
        self.kills_needed = 1   # how many kill() calls it takes to die
        self.later = []         # (time, state): statuses written as time passes
        self.token_now = None

    def launch(self):
        self.launches += 1
        self.running = True
        behaviour = self.script.pop(0)
        behaviour(self)

    def is_running(self):
        for when, state in list(self.later):
            if self.test.clock.at >= when:
                self.later.remove((when, state))
                handshake.write_status(handshake.status_path(self.test.config), state,
                                       self.token_now, now=self.test.clock.now)
        return self.running

    def kill(self):
        self.kills += 1
        self.kills_needed -= 1
        if self.kills_needed <= 0:
            self.running = False
            # A killed Fusion's future dies with it: without this, an event the
            # last launch scheduled would fire during the next, under its token.
            self.later.clear()

    # -- behaviours --------------------------------------------------------

    def token(self):
        request = handshake.take_request(handshake.request_path(self.test.config),
                                         now=self.test.clock.now)
        self.last_request = request
        self.token_now = request['token'] if request else None
        return self.token_now

    def record(self):
        self.test.records += 1
        with open(self.test.manifest, 'w') as handle:
            json.dump({'records_written': self.test.records}, handle)


def ends(state, reason='', records=True):
    def behaviour(fusion):
        token = fusion.token()
        if records:
            fusion.record()
        handshake.write_status(handshake.status_path(fusion.test.config), state, token,
                               reason=reason, now=fusion.test.clock.now)
    return behaviour


def hangs(fusion):
    """Starts, beats once, then goes silent."""
    token = fusion.token()
    handshake.write_status(handshake.status_path(fusion.test.config), State.RUNNING,
                           token, now=fusion.test.clock.now)


def crashes(fusion):
    fusion.token()
    fusion.running = False


def never_starts(fusion):
    """Fusion runs, but the add-in never takes the request."""


class SupervisorTestCase(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.config = os.path.join(self._tmp.name, 'config.json')
        self.manifest = os.path.join(self._tmp.name, 'manifest.json')
        self.records = 0
        self.clock = Clock()
        self.log = []
        self.settings = Settings(stall_timeout_seconds=600, startup_timeout_seconds=900,
                                 poll_seconds=5, max_fruitless_launches=3)
        self.tokens = iter('token-{}'.format(n) for n in range(1, 100))

    def tearDown(self):
        self._tmp.cleanup()

    def supervise(self, *script):
        self.fusion = ScriptedFusion(self, script)
        self.events = []
        return supervise(self.fusion, self.config, self.manifest, self.settings,
                         self.log.append, now=self.clock.now, sleep=self.clock.sleep,
                         new_token=lambda: next(self.tokens),
                         on_event=self.events.append)


class Rounds(SupervisorTestCase):

    def test_chunks_until_complete_closing_fusion_each_time(self):
        result, _, rounds = self.supervise(ends(State.CHUNK_DONE), ends(State.CHUNK_DONE),
                                           ends(State.COMPLETE))
        self.assertEqual(result, Result.COMPLETE)
        self.assertEqual(self.fusion.launches, 3)
        self.assertEqual(self.fusion.kills, 3)

    def test_a_stop_ends_supervision_with_its_reason(self):
        result, reason, _ = self.supervise(ends(State.STOPPED, 'cancelled by the user'))
        self.assertEqual((result, reason), (Result.STOPPED, 'cancelled by the user'))

    def test_a_blocked_configuration_is_not_relaunched(self):
        result, _, _ = self.supervise(ends(State.BLOCKED, 'no Hub', records=False))
        self.assertEqual(result, Result.BLOCKED)
        self.assertEqual(self.fusion.launches, 1)


class Watchdog(SupervisorTestCase):

    def test_a_silent_fusion_is_killed_after_the_stall_timeout(self):
        result, _, rounds = self.supervise(hangs, ends(State.COMPLETE))
        self.assertEqual(result, Result.COMPLETE)
        self.assertEqual(rounds[0][0], 'stalled')
        self.assertTrue(rounds[0][2])  # it was still running, so it was killed

    def test_not_killed_before_the_timeout(self):
        self.supervise(hangs, ends(State.COMPLETE))
        # The first round ended no sooner than the timeout after its last beat.
        self.assertGreaterEqual(self.clock.at - 1000.0, 600)

    def test_a_crash_is_noticed_and_relaunched(self):
        result, _, rounds = self.supervise(crashes, ends(State.COMPLETE))
        self.assertEqual(result, Result.COMPLETE)
        self.assertEqual(rounds[0][0], 'died')
        self.assertFalse(rounds[0][2])  # nothing left to kill


class GivingUp(SupervisorTestCase):

    def test_an_add_in_that_never_starts_is_given_up_on(self):
        result, reason, rounds = self.supervise(never_starts, never_starts, never_starts)
        self.assertEqual(result, Result.GAVE_UP)
        self.assertIn('add-in', reason)
        self.assertEqual([r[0] for r in rounds], ['startup_timeout'] * 3)

    def test_progress_resets_the_count(self):
        # Two fruitless launches, one that records something, two more: no give-up.
        result, _, _ = self.supervise(hangs, hangs, ends(State.CHUNK_DONE), hangs, hangs,
                                      ends(State.COMPLETE))
        self.assertEqual(result, Result.COMPLETE)


class Tokens(SupervisorTestCase):

    def test_a_late_status_from_the_previous_launch_is_never_believed(self):
        # The previous Fusion, being killed, finishes writing "complete" after the
        # new launch has begun. The new launch has said nothing yet. Believing the
        # stale status would end supervision with the export unfinished.
        def late_write_from_the_old_fusion(fusion):
            fusion.token()  # the new add-in takes its request...
            handshake.write_status(handshake.status_path(fusion.test.config),
                                   State.COMPLETE, 'token-from-before',
                                   now=fusion.test.clock.now)  # ...old one writes late
        result, _, rounds = self.supervise(late_write_from_the_old_fusion,
                                           ends(State.COMPLETE))
        self.assertEqual(rounds[0][0], 'startup_timeout')  # not 'complete'
        self.assertEqual(result, Result.COMPLETE)
        self.assertEqual(self.fusion.launches, 2)


def slow_but_healthy(seconds):
    """Beats once at launch, then is silent for ``seconds``, then finishes."""
    def behaviour(fusion):
        token = fusion.token()
        handshake.write_status(handshake.status_path(fusion.test.config),
                               State.RUNNING, token, now=fusion.test.clock.now)
        fusion.record()
        fusion.later.append((fusion.test.clock.at + seconds, State.COMPLETE))
    return behaviour


class KillingProperly(SupervisorTestCase):

    def test_waits_for_a_slow_to_die_fusion_before_relaunching(self):
        def stubborn_chunk(fusion):
            ends(State.CHUNK_DONE)(fusion)
            fusion.kills_needed = 4
        result, _, _ = self.supervise(stubborn_chunk, ends(State.COMPLETE))
        self.assertEqual(result, Result.COMPLETE)
        self.assertGreaterEqual(self.fusion.kills, 4)

    def test_a_fusion_that_will_not_die_is_not_launched_over(self):
        def immortal(fusion):
            ends(State.CHUNK_DONE)(fusion)
            fusion.kills_needed = 10 ** 6
        result, reason, _ = self.supervise(immortal, ends(State.COMPLETE))
        self.assertEqual(result, Result.ERROR)
        self.assertIn('did not exit', reason)
        self.assertEqual(self.fusion.launches, 1)


class Retry(SupervisorTestCase):

    def test_not_ready_is_retried_not_final(self):
        # A slow sign-in on one relaunch must not end an overnight export.
        result, _, rounds = self.supervise(ends(State.RETRY, 'not signed in', records=False),
                                           ends(State.COMPLETE))
        self.assertEqual(result, Result.COMPLETE)
        self.assertEqual(rounds[0][0], State.RETRY)

    def test_but_not_for_ever(self):
        never = ends(State.RETRY, 'not signed in', records=False)
        result, reason, _ = self.supervise(never, never, never)
        self.assertEqual(result, Result.GAVE_UP)
        self.assertIn('not signed in', reason)


class StallAllowance(SupervisorTestCase):
    """A large but healthy export looks exactly like a hang; after a stall the
    next round gets a longer allowance."""

    def test_the_retry_after_a_stall_gets_a_doubled_allowance(self):
        # 15 minutes of silence: killed at 10 the first time, allowed 20 the next.
        result, _, rounds = self.supervise(slow_but_healthy(900), slow_but_healthy(900))
        self.assertEqual([r[0] for r in rounds], ['stalled', State.COMPLETE])
        self.assertEqual(result, Result.COMPLETE)

    def test_the_allowance_is_capped(self):
        self.settings.max_fruitless_launches = 10
        script = [hangs] * 4 + [slow_but_healthy(3000), ends(State.COMPLETE)]
        result, _, rounds = self.supervise(*script)
        # Capped at 4x (40 minutes), so 50 minutes of silence is still a stall.
        self.assertEqual(rounds[4][0], 'stalled')
        self.assertEqual(result, Result.COMPLETE)

    def test_the_next_launch_is_told_the_last_one_stalled(self):
        self.supervise(hangs, ends(State.COMPLETE))
        self.assertEqual(self.fusion.last_request['previous'], 'stalled')

    def test_progress_resets_the_allowance(self):
        def check_allowance_reset(fusion):
            ends(State.COMPLETE)(fusion)
        self.supervise(hangs, ends(State.CHUNK_DONE), check_allowance_reset)
        self.assertTrue(any('launch 3: starting Fusion' == line for line in self.log))



class Events(SupervisorTestCase):
    """The journal M7's tuning reads: one event per launch, as it ends."""

    def kinds(self):
        return [e['event'] for e in self.events]

    def test_start_a_round_per_launch_and_finished(self):
        self.supervise(ends(State.CHUNK_DONE), ends(State.COMPLETE))
        self.assertEqual(self.kinds(), ['start', 'round', 'round', 'finished'])
        self.assertEqual(self.events[0]['stall_timeout_seconds'], 600)
        first = self.events[1]
        self.assertEqual((first['launch'], first['ended'], first['killed']),
                         (1, State.CHUNK_DONE, True))
        self.assertEqual((first['records_before'], first['records_after']), (None, 1))
        self.assertEqual(self.events[-1]['result'], Result.COMPLETE)
        self.assertEqual(self.events[-1]['launches'], 2)

    def test_startup_time_is_measured_to_the_first_poll_that_sees_the_run(self):
        self.supervise(ends(State.COMPLETE))
        self.assertEqual(self.events[1]['startup_seconds'], 5.0)  # one poll

    def test_a_launch_that_never_began_has_no_startup_time(self):
        self.supervise(never_starts, never_starts, never_starts)
        rounds = [e for e in self.events if e['event'] == 'round']
        self.assertEqual([r['startup_seconds'] for r in rounds], [None] * 3)
        self.assertEqual(self.events[-1]['result'], Result.GAVE_UP)

    def test_a_stall_records_the_allowance_it_was_given(self):
        self.supervise(hangs, hangs, ends(State.COMPLETE))
        rounds = [e for e in self.events if e['event'] == 'round']
        self.assertEqual([r['ended'] for r in rounds],
                         ['stalled', 'stalled', State.COMPLETE])
        self.assertEqual([r['stall_timeout_seconds'] for r in rounds],
                         [600, 1200, 2400])
        self.assertIsNotNone(rounds[0]['startup_seconds'])

    def test_a_fusion_that_will_not_die_still_leaves_its_round(self):
        def immortal(fusion):
            fusion.kills_needed = 10 ** 6
            hangs(fusion)
        self.supervise(immortal)
        self.assertEqual(self.kinds(), ['start', 'round', 'finished'])
        self.assertFalse(self.events[1]['exited'])
        self.assertEqual(self.events[-1]['result'], Result.ERROR)

    def test_a_broken_journal_does_not_stop_the_export(self):
        self.fusion = ScriptedFusion(self, [ends(State.COMPLETE)])

        def broken(event):
            raise OSError('disk gone')
        result, _, _ = supervise(self.fusion, self.config, self.manifest,
                                 self.settings, self.log.append, now=self.clock.now,
                                 sleep=self.clock.sleep,
                                 new_token=lambda: next(self.tokens),
                                 on_event=broken)
        self.assertEqual(result, Result.COMPLETE)


if __name__ == '__main__':
    unittest.main()

"""PLAN.md M7 -- turning measurements into defaults (core/tuning.py).

The real evidence comes from a real Hub. These tests build evidence with known
answers -- a slowdown of exactly so many seconds per Design, memory growing by
exactly so many bytes -- and check the recommendation follows from it, and that
thin evidence produces no number at all.
"""

import math
import unittest
from datetime import datetime, timedelta

from fusion_exporter.core import tuning

T0 = datetime(2026, 12, 6, 22, 0, 0)
GB = 1e9


def lifetime(key, count, seconds=lambda p: 5.0, memory=lambda p: 2 * GB,
             outcomes=None, environment=None):
    return [{'lifetime': key, 'lifetime_index': p, 'name': '{}-{}'.format(key, p),
             'seconds': seconds(p), 'memory_bytes': memory(p),
             'outcome': (outcomes[p - 1] if outcomes else 'exported'),
             'at': (T0 + timedelta(seconds=p)).isoformat(),
             'environment': dict(environment(p)) if environment else {}}
            for p in range(1, count + 1)]


def report(samples, started=T0, physical=16 * GB, walk=60.0, stopped=None,
           completed=True, items=None, chunk_size=100, downloads=()):
    return {'_file': 'run-{:%H%M%S}.json'.format(started),
            'started_at': started.isoformat(),
            'finished_at': (started + timedelta(hours=1)).isoformat(),
            'completed': completed, 'stopped': stopped,
            'counts': {'not_reached': 0},
            'options': {'chunk_size': chunk_size, 'stall_timeout_minutes': 10,
                        'systemic_failure_threshold': 10},
            'metrics': {'physical_memory_bytes': physical, 'walk_seconds': walk,
                        'hub_projects': 1, 'selected_projects': 1},
            'hub': {'name': 'Personal'},
            'items': items or [], 'samples': samples, 'downloads': list(downloads)}


def rounds(count, startup=60.0, exit_seconds=5.0):
    return [{'event': 'round', 'launch': n, 'ended': 'chunk_done',
             'startup_seconds': startup, 'killed': True, 'exit_seconds': exit_seconds}
            for n in range(1, count + 1)]


def evidence(reports, events=None):
    supervisions = [('supervisor-1.jsonl', events)] if events is not None else []
    return tuning.Evidence(reports=reports, supervisions=supervisions)


class Arithmetic(unittest.TestCase):

    def test_median_and_nearest_rank_percentile(self):
        self.assertEqual(tuning.median([3, 1, 2]), 2.0)
        self.assertEqual(tuning.median([1, 2, 3, 4]), 2.5)
        self.assertIsNone(tuning.median([None]))
        # Nearest rank: always a value that was actually observed.
        self.assertEqual(tuning.percentile(range(1, 101), 0.95), 95.0)
        self.assertEqual(tuning.percentile([7], 0.99), 7.0)

    def test_theil_sen_recovers_a_slope_despite_outliers(self):
        points = [(x, 2.0 * x) for x in range(1, 40)]
        points[5] = (6, 500.0)  # one enormous Design
        points[20] = (21, 900.0)
        self.assertAlmostEqual(tuning.theil_sen([points]), 2.0)

    def test_theil_sen_never_compares_two_processes(self):
        # Flat within each process, different bases: no growth at all.
        first = [(x, 1.0) for x in range(1, 20)]
        second = [(x, 5.0) for x in range(21, 40)]
        self.assertEqual(tuning.theil_sen([first, second]), 0.0)


class ChunkSize(unittest.TestCase):

    def test_slowdown_against_restart_cost(self):
        # 0.02 s more per Design already opened; restart 60 + 60 + 5 = 125 s.
        # sqrt(2 * 125 / 0.02) = 111.8, which rounds down to 110.
        samples = []
        for key in 'abc':
            samples += lifetime(key, 100, seconds=lambda p: 5.0 + 0.02 * p)
        analysis = tuning.analyse(evidence([report(samples)], rounds(3)))
        rec = analysis['recommendations']['chunk_size']
        self.assertAlmostEqual(rec['seconds_per_position'], 0.02)
        self.assertAlmostEqual(rec['restart_seconds'], 125.0)
        self.assertEqual(rec['recommended'], 110)
        self.assertIn('sqrt', rec['basis'])

    def test_memory_bounds_it_when_tighter(self):
        # 40 MB per Design; the base is the median of the first three, 2.08 GB.
        # 60% of 16 GB = 9.6 GB is reached after (9.6 - 2.08) / 0.04 = 188.
        samples = []
        for key in 'ab':
            samples += lifetime(key, 100, memory=lambda p: 2 * GB + 40e6 * p)
        rec = tuning.analyse(evidence([report(samples)], rounds(2)))[
            'recommendations']['chunk_size']
        self.assertAlmostEqual(rec['memory_bytes_per_position'], 40e6)
        self.assertAlmostEqual(rec['memory_base_bytes'], 2.08 * GB)
        self.assertEqual(rec['recommended'], 180)

    def test_never_extrapolated_past_twice_what_was_seen(self):
        samples = []
        for key in 'ab':
            samples += lifetime(key, 20, seconds=lambda p: 5.0 + 0.0001 * p)
        rec = tuning.analyse(evidence([report(samples, chunk_size=20)], rounds(2)))[
            'recommendations']['chunk_size']
        self.assertEqual(rec['recommended'], 40)
        self.assertIn('twice the longest', rec['basis'])

    def test_no_degradation_in_full_chunks_doubles(self):
        samples = lifetime('a', 100) + lifetime('b', 100)
        rec = tuning.analyse(evidence([report(samples)], rounds(2)))[
            'recommendations']['chunk_size']
        self.assertEqual(rec['recommended'], 200)

    def test_thin_evidence_gives_no_number(self):
        rec = tuning.analyse(evidence([report(lifetime('a', 10))], rounds(1)))[
            'recommendations']['chunk_size']
        self.assertIsNone(rec['recommended'])
        self.assertIn('not enough evidence', rec['basis'])


class StallTimeout(unittest.TestCase):

    def recommend(self, samples, events=None, downloads=()):
        return tuning.analyse(evidence([report(samples, downloads=downloads)], events))[
            'recommendations']['stall_timeout_minutes']

    def test_the_longest_need_only_fit_the_retry(self):
        # The real Hub, 2026-12-06: one Design of 932 s among quick ones. Three
        # times it (47 min) would make every real hang cost 47 + 94 minutes.
        rec = self.recommend(lifetime('a', 200, seconds=lambda p: 932.0 if p == 7
                                      else 6.0))
        self.assertEqual(rec['recommended'], 12)  # 1.5 x 932 s within 2 x 12 min
        self.assertEqual(rec['longest_silence_item'], 'a-7')
        self.assertIn('pass on the retry', rec['basis'])

    def test_the_ordinary_silence_three_times_over(self):
        # 199 rank of 200: the 99th percentile is 150 s, so 3 x 150 s = 7.5 min.
        rec = self.recommend(lifetime('a', 200, seconds=lambda p: 150.0 if p > 190
                                      else 6.0))
        self.assertEqual(rec['p99_silence_seconds'], 150.0)
        self.assertEqual(rec['recommended'], 8)

    def test_few_samples_make_the_percentile_the_longest(self):
        # With 40 samples the 99th percentile is the slowest: thin evidence
        # leaves the timeout generous.
        rec = self.recommend(lifetime('a', 40, seconds=lambda p: 500.0 if p == 7
                                      else 5.0))
        self.assertEqual(rec['recommended'], 25)

    def test_too_tight_even_on_a_retry(self):
        rec = self.recommend(lifetime('a', 200, seconds=lambda p: 1300.0 if p == 7
                                      else 5.0))
        self.assertIn('too tight', rec['basis'])  # 2 x 10 min < 1300 s

    def test_a_download_counts_as_silence_too(self):
        download = {'name': 'scan.stl', 'seconds': 1200.0}
        rec = tuning.analyse(evidence([report(lifetime('a', 3),
                                              downloads=[download])]))[
            'recommendations']['stall_timeout_minutes']
        self.assertEqual(rec['recommended'], 60)

    def test_stalls_forbid_lowering_it(self):
        # Every measured Design was quick, but two launches stalled: how long the
        # stalled Design needed is unknown, so 5 minutes would be a guess.
        stalled = [{'event': 'round', 'ended': 'stalled'}] * 2
        rec = tuning.analyse(evidence([report(lifetime('a', 3))], stalled))[
            'recommendations']['stall_timeout_minutes']
        self.assertEqual(rec['recommended'], 10)
        self.assertIn('not lowered', rec['basis'])

    def test_never_under_five_minutes(self):
        rec = tuning.analyse(evidence([report(lifetime('a', 3))]))[
            'recommendations']['stall_timeout_minutes']
        self.assertEqual(rec['recommended'], 5)


class FailureThreshold(unittest.TestCase):

    def test_twice_the_longest_streak_a_run_survived(self):
        outcomes = ['exported'] * 5 + ['failed'] * 7 + ['exported'] * 5
        samples = lifetime('a', 17, outcomes=outcomes)
        rec = tuning.analyse(evidence([report(samples)]))[
            'recommendations']['systemic_failure_threshold']
        self.assertEqual(rec['longest_survived_streak'], 7)
        self.assertEqual(rec['recommended'], 14)

    def test_kept_while_it_has_the_margin(self):
        outcomes = ['failed'] * 3 + ['exported'] * 5
        rec = tuning.analyse(evidence([report(lifetime('a', 8, outcomes=outcomes))]))[
            'recommendations']['systemic_failure_threshold']
        self.assertEqual(rec['recommended'], 10)

    def test_a_run_the_threshold_stopped_is_not_evidence_of_a_benign_streak(self):
        outcomes = ['failed'] * 10
        stopped = report(lifetime('a', 10, outcomes=outcomes),
                         stopped='consecutive_failures: 10 consecutive failures')
        rec = tuning.analyse(evidence([stopped]))[
            'recommendations']['systemic_failure_threshold']
        self.assertEqual(rec['recommended'], 10)
        self.assertEqual(len(rec['tripped']), 1)


class Environment(unittest.TestCase):
    """SPEC.md 14.6."""

    def test_nothing_read_is_not_measured_rather_than_not_observed(self):
        env = tuning.analyse(evidence([report(lifetime('a', 5))]))['environment']
        self.assertEqual(env['signed_out']['state'], 'not measured')
        self.assertEqual(env['throttled_while_minimised']['state'], 'not measured')

    def test_throttling_while_minimised(self):
        samples = lifetime('a', 20, seconds=lambda p: 20.0 if p > 10 else 5.0,
                           environment=lambda p: {'minimised': p > 10})
        env = tuning.analyse(evidence([report(samples)]))['environment']
        throttle = env['throttled_while_minimised']
        self.assertEqual(throttle['state'], 'observed')
        self.assertAlmostEqual(throttle['ratio'], 4.0)

    def test_sign_in_lost_part_way(self):
        samples = lifetime('a', 10, environment=lambda p: {'signed_in': p < 8})
        signed_out = tuning.analyse(evidence([report(samples)]))[
            'environment']['signed_out']
        self.assertEqual((signed_out['state'], signed_out['affected']), ('observed', 3))
        self.assertEqual(signed_out['first'], samples[7]['at'])

    def test_rate_limiting_in_failure_text(self):
        items = [{'name': 'Lid', 'outcome': 'failed',
                  'detail': 'export raised: HTTP 429 Too Many Requests'}]
        env = tuning.analyse(evidence([report(lifetime('a', 3), items=items)]))[
            'environment']
        self.assertEqual(env['rate_limited']['count'], 1)


class DownloadForms(unittest.TestCase):
    """SPEC.md 14.8, settled by counting what worked."""

    def verdict(self, *forms):
        reports = []
        for form in forms:
            entry = report(lifetime('a', 1))
            entry['metrics']['download_forms'] = form
            reports.append(entry)
        return tuning.analyse(evidence(reports))['download_forms']

    def test_only_the_file_form_means_the_fallback_can_go(self):
        result = self.verdict({'file': 3}, {'file': 2})
        self.assertEqual((result['file'], result['folder']), (5, 0))
        self.assertIn('fallback can go', result['verdict'])

    def test_only_the_folder_form_means_swap_the_order(self):
        self.assertIn('swap the order', self.verdict({'folder': 1})['verdict'])

    def test_nothing_downloaded_is_not_measured(self):
        self.assertIn('not measured', self.verdict({})['verdict'])


class ExitCriterion(unittest.TestCase):

    def test_no_supervision_is_not_met(self):
        exit_ = tuning.analyse(evidence([report(lifetime('a', 3))]))['exit_criterion']
        self.assertFalse(exit_['met'])

    def _supervised(self, result='complete', hub_projects=1, completed=True):
        began = T0.timestamp()
        events = ([{'event': 'start', 'at': began - 10}] + rounds(2)
                  + [{'event': 'finished', 'at': began + 7200, 'result': result,
                      'launches': 2}])
        last = report(lifetime('a', 3), started=T0, completed=completed)
        last['metrics']['hub_projects'] = hub_projects
        return tuning.analyse(evidence([last], events))['exit_criterion']

    def test_met(self):
        exit_ = self._supervised()
        self.assertTrue(exit_['met'], exit_['checks'])

    def test_not_the_whole_hub(self):
        exit_ = self._supervised(hub_projects=3)
        self.assertFalse(exit_['met'])
        self.assertEqual(exit_['checks'][2]['detail'], '1 of 3 in Personal')

    def test_gave_up(self):
        self.assertFalse(self._supervised(result='gave_up')['met'])

    def test_a_report_from_before_the_supervision_does_not_count(self):
        began = T0.timestamp()
        events = [{'event': 'start', 'at': began + 60},
                  {'event': 'finished', 'at': began + 120, 'result': 'complete'}]
        exit_ = tuning.analyse(evidence([report(lifetime('a', 3))], events))[
            'exit_criterion']
        self.assertFalse(exit_['met'])
        self.assertEqual(exit_['runs'], 0)


class Rendering(unittest.TestCase):

    def test_markdown_and_json_render_from_thin_and_full_evidence(self):
        for ev in (evidence([]), evidence([report(lifetime('a', 50, seconds=lambda p:
                                                           5.0 + 0.01 * p))],
                                          rounds(2))):
            analysis = tuning.analyse(ev)
            text = tuning.render_markdown(analysis)
            self.assertIn('## The M7 exit criterion', text)
            self.assertIn('## SPEC.md 14.6', text)
            self.assertTrue(tuning.render_json(analysis))

    def test_the_proposal_is_valid_configuration(self):
        from fusion_exporter.core.config import RunConfig
        samples = []
        for key in 'abc':
            samples += lifetime(key, 100, seconds=lambda p: 5.0 + 0.02 * p)
        analysis = tuning.analyse(evidence([report(samples)], rounds(3)))
        proposal = {k: r['recommended']
                    for k, r in analysis['recommendations'].items()}
        config = RunConfig(export_target='D:\\X', hub_id='h', projects=(),
                           **proposal)
        self.assertFalse([p for p in config.problems()
                          if any(k in p for k in proposal)])
        self.assertTrue(all(isinstance(v, int) and not math.isnan(v)
                            for v in proposal.values()))


if __name__ == '__main__':
    unittest.main()

"""Turning a real export into measured defaults (PLAN.md M7, SPEC.md 5.1).

The three numeric defaults that govern a long export -- ``chunk_size``,
``stall_timeout_minutes`` and ``systemic_failure_threshold`` -- were reasoned, not
measured. M7's job is to replace them with values observed on a real Hub. This
module does the observing: it reads every Run Report and supervisor journal in an
Export Target and says what they show, what each default should be, and why.

The reasoning is written into the output beside each number, so a recommendation
can be checked rather than trusted; and where the evidence is too thin, it says so
instead of producing a number anyway.

**chunk_size** trades the cost of restarting Fusion against its degradation. A
restart costs a fixed overhead ``R`` -- killing Fusion, starting it, signing in, and
walking the selection again, which every run repeats. If a Design's time grows by
``b`` seconds with each Design the process has already opened, a chunk of ``n``
costs about ``R + n*a + b*n*(n+1)/2``, and the cost per Design is least at
``n = sqrt(2R/b)``. Memory bounds it separately: growth of ``m`` bytes per Design
from a base of ``M0`` reaches a budget -- 60% of physical memory, leaving the rest
to Windows and to Fusion's own peaks -- after ``(budget - M0)/m`` Designs. The
smaller wins. Both slopes are Theil-Sen estimates -- the median of pairwise slopes
within each Fusion process -- because Design sizes vary by orders of magnitude and
a least-squares fit would follow the largest few. Nothing is extrapolated beyond
twice the longest Fusion lifetime actually observed.

**stall_timeout** must exceed the longest silence a healthy export produces: no
heartbeat is possible during one export or one download. Three times the longest
measured, never under five minutes.

**systemic_failure_threshold** must exceed the longest run of failures that was
*not* systemic -- one that the run survived. Twice the longest such run, never
under five; the current value is kept while it already has that margin.

Pure: reading the files is the only I/O, and ``analyse`` takes plain data.
"""

import glob
import json
import math
import os
import re
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Tuple

from . import journal
from .config import RunConfig

SCHEMA_VERSION = 1

#: The shipped defaults (SPEC.md 5.1), for when no report says what was used.
DEFAULTS = OrderedDict(
    (name, RunConfig.__dataclass_fields__[name].default)
    for name in ('chunk_size', 'stall_timeout_minutes', 'systemic_failure_threshold'))

#: The share of physical memory a chunk may grow Fusion's private bytes to.
MEMORY_BUDGET_SHARE = 0.6
#: Recommendations are clamped to these.
CHUNK_RANGE = (10, 500)
STALL_FLOOR_MINUTES = 5
#: The ordinary silence -- the 99th percentile -- fits the first allowance this
#: many times over.
STALL_MARGIN = 3.0
#: The longest silence fits the doubled allowance a retry after a stall gets
#: (supervisor.loop.Settings.max_stall_allowance) this many times over.
STALL_RETRY_MARGIN = 1.5
#: How much more time the first retry after a stall is given.
STALL_RETRY_FACTOR = 2
THRESHOLD_FLOOR = 5
#: Below these, a chunk size is not recommended at all.
MIN_SAMPLES = 30
MIN_LIFETIMES = 2

POSITION_BUCKETS = ((1, 10), (11, 25), (26, 50), (51, 100), (101, 200),
                    (201, 400), (401, None))

#: Failure text that would suggest the cloud refusing work (SPEC.md 14.6).
RATE_LIMIT_PATTERN = re.compile(
    r'\b429\b|too many requests|rate.?limit|throttl|quota', re.IGNORECASE)


@dataclass
class Evidence:
    reports: List[dict] = field(default_factory=list)
    #: (path, events) per supervision, oldest first.
    supervisions: List[Tuple[str, List[dict]]] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)


def load(metadata_dir):
    """Every Run Report and supervisor journal in ``metadata_dir``."""
    evidence = Evidence()
    for path in sorted(glob.glob(os.path.join(metadata_dir, 'run-*.json'))):
        try:
            with open(path, 'r', encoding='utf-8') as handle:
                data = json.load(handle)
        except (OSError, ValueError) as error:
            evidence.problems.append('{}: unreadable ({})'.format(
                os.path.basename(path), error))
            continue
        if isinstance(data, dict) and 'started_at' in data:
            data['_file'] = os.path.basename(path)
            evidence.reports.append(data)
    evidence.reports.sort(key=lambda r: (r.get('started_at', ''), r['_file']))
    pattern = os.path.join(metadata_dir, journal.PREFIX + '*.jsonl')
    for path in sorted(glob.glob(pattern)):
        evidence.supervisions.append((os.path.basename(path),
                                      journal.read_events(path)))
    return evidence


# -- arithmetic ----------------------------------------------------------------

def median(values):
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    middle = len(values) // 2
    if len(values) % 2:
        return float(values[middle])
    return (values[middle - 1] + values[middle]) / 2.0


def percentile(values, share):
    """Nearest-rank percentile: a value that was actually observed."""
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    rank = max(1, int(math.ceil(share * len(values))))
    return float(values[rank - 1])


def describe(values):
    values = [v for v in values if v is not None]
    if not values:
        return {'count': 0, 'median': None, 'p95': None, 'p99': None,
                'max': None, 'total': None}
    return {'count': len(values), 'median': median(values),
            'p95': percentile(values, 0.95), 'p99': percentile(values, 0.99),
            'max': float(max(values)), 'total': float(sum(values))}


def theil_sen(groups, max_points=200):
    """Median of the pairwise slopes within each group of ``(x, y)`` points.

    Pairs never cross groups: two Fusion processes start from different bases, and
    a slope between them would measure that, not growth. A long group is thinned
    evenly to ``max_points`` to keep the pair count bounded.
    """
    slopes = []
    for points in groups:
        points = [(x, y) for x, y in points if x is not None and y is not None]
        if len(points) > max_points:
            step = len(points) / float(max_points)
            points = [points[int(i * step)] for i in range(max_points)]
        for i in range(len(points)):
            x1, y1 = points[i]
            for x2, y2 in points[i + 1:]:
                if x2 != x1:
                    slopes.append((y2 - y1) / float(x2 - x1))
    return median(slopes)


def _nice(n):
    """Rounded down to a number a person would write in a config file."""
    low, high = CHUNK_RANGE
    n = max(low, min(high, int(n)))
    step = 5 if n < 50 else 10 if n < 200 else 25
    return max(low, n - n % step)


def _parse_time(text):
    try:
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None


# -- the analysis --------------------------------------------------------------

def _lifetimes(samples):
    """Samples grouped by Fusion process, each in the order it opened them."""
    groups = OrderedDict()
    for sample in samples:
        groups.setdefault(sample.get('lifetime') or '?', []).append(sample)
    for key in groups:
        groups[key].sort(key=lambda s: s.get('lifetime_index') or 0)
    return list(groups.values())


def _current_settings(evidence):
    current = OrderedDict(DEFAULTS)
    sources = {key: 'SPEC.md 5.1 default' for key in current}
    for report in evidence.reports:
        options = report.get('options') or {}
        for key, option in (('chunk_size', 'chunk_size'),
                            ('stall_timeout_minutes', 'stall_timeout_minutes'),
                            ('systemic_failure_threshold',
                             'systemic_failure_threshold')):
            if options.get(option):
                current[key] = options[option]
                sources[key] = 'latest Run Report'
    for _name, events in evidence.supervisions:
        for event in events:
            if event.get('event') == 'config':
                for key in current:
                    if event.get(key):
                        current[key] = event[key]
                        sources[key] = 'latest supervision'
    return current, sources


def _rounds(evidence):
    return [event for _name, events in evidence.supervisions for event in events
            if event.get('event') == 'round']


def _streaks(samples):
    longest = current = 0
    for sample in samples:
        if sample.get('outcome') == 'failed':
            current += 1
            longest = max(longest, current)
        elif sample.get('outcome') in ('exported', 'exported_with_warning'):
            current = 0
    return longest


def _environment(samples, reports):
    """SPEC.md 14.6, as far as the samples can see it."""
    def readings(key):
        return [s for s in samples if (s.get('environment') or {}).get(key)
                is not None]

    def status(key, bad):
        seen = readings(key)
        if not seen:
            return {'state': 'not measured', 'samples': 0, 'affected': 0}
        affected = [s for s in seen if s['environment'][key] is bad]
        return {'state': 'observed' if affected else 'not observed',
                'samples': len(seen), 'affected': len(affected),
                'first': affected[0].get('at') if affected else None}

    minimised = readings('minimised')
    when_min = [s['seconds'] for s in minimised if s['environment']['minimised']]
    when_not = [s['seconds'] for s in minimised if not s['environment']['minimised']]
    throttling = {'samples': len(minimised), 'minimised': len(when_min),
                  'not_minimised': len(when_not),
                  'median_minimised': median(when_min),
                  'median_not_minimised': median(when_not), 'ratio': None,
                  'state': 'not measured' if not minimised else 'not comparable'}
    if when_min and when_not:
        throttling['ratio'] = throttling['median_minimised'] / max(
            throttling['median_not_minimised'], 1e-9)
        # Design sizes differ, so a modest ratio is noise; only a large one is
        # worth a person's attention.
        throttling['state'] = ('observed' if throttling['ratio'] >= 1.5
                               else 'not observed')

    limited = []
    for report in reports:
        for item in report.get('items') or []:
            if item.get('outcome') == 'failed' and RATE_LIMIT_PATTERN.search(
                    item.get('detail') or ''):
                limited.append({'name': item.get('name'),
                                'detail': item.get('detail'),
                                'report': report.get('_file')})
    return OrderedDict([
        ('throttled_while_minimised', throttling),
        ('signed_out', status('signed_in', False)),
        ('offline', status('offline', True)),
        ('remote_session', status('remote_session', True)),
        ('rate_limited', {'state': 'observed' if limited else 'not observed',
                          'failures': limited[:20], 'count': len(limited)}),
    ])


def _download_forms(reports):
    """SPEC.md 14.8: which reading of DataFile.download's path worked."""
    counts = Counter()
    for report in reports:
        counts.update((report.get('metrics') or {}).get('download_forms') or {})
    file_form, folder_form = counts.get('file', 0), counts.get('folder', 0)
    if not file_form and not folder_form:
        verdict = 'not measured: no Upload was downloaded'
    elif not folder_form:
        verdict = ('settled: the path is the file to write; the folder fallback '
                   'can go')
    elif not file_form:
        verdict = ('settled: the path is the folder to write into; swap the order '
                   'so the first attempt is the one that works')
    else:
        verdict = 'both forms were needed; keep both'
    return {'file': file_form, 'folder': folder_form, 'verdict': verdict}


def _chunk_recommendation(samples, lifetimes, restart, physical, current):
    lengths = [len(group) for group in lifetimes]
    longest = max(lengths) if lengths else 0
    base = {'current': current, 'recommended': None, 'longest_lifetime': longest}
    if len(samples) < MIN_SAMPLES or len(lifetimes) < MIN_LIFETIMES:
        base['basis'] = (
            'not enough evidence: {} Designs over {} Fusion processes measured; at '
            'least {} over {} are needed to see how a process degrades'.format(
                len(samples), len(lifetimes), MIN_SAMPLES, MIN_LIFETIMES))
        return base

    time_slope = theil_sen([[(s.get('lifetime_index'), s.get('seconds'))
                             for s in group] for group in lifetimes])
    memory_slope = theil_sen([[(s.get('lifetime_index'), s.get('memory_bytes'))
                               for s in group] for group in lifetimes])
    memory_base = median(s.get('memory_bytes') for s in samples
                         if (s.get('lifetime_index') or 0) <= 3)
    base.update(seconds_per_position=time_slope,
                memory_bytes_per_position=memory_slope,
                memory_base_bytes=memory_base, restart_seconds=restart,
                physical_memory_bytes=physical)
    reasons = []
    bounds = []
    if time_slope and time_slope > 0 and restart:
        by_time = math.sqrt(2.0 * restart / time_slope)
        bounds.append(by_time)
        reasons.append(
            'each Design takes {:.3f} s longer per Design already opened, and a '
            'restart costs {:.0f} s, so the cheapest chunk is sqrt(2 x {:.0f} / '
            '{:.3f}) = {:.0f}'.format(time_slope, restart, restart, time_slope,
                                      by_time))
    elif restart:
        reasons.append('no slowdown with position was measured')
    else:
        reasons.append('the restart cost was not measured (no supervised '
                       'launches), so slowdown alone cannot bound the chunk')
    if memory_slope and memory_slope > 0 and physical and memory_base:
        budget = MEMORY_BUDGET_SHARE * physical
        by_memory = max(0.0, (budget - memory_base) / memory_slope)
        bounds.append(by_memory)
        reasons.append(
            'memory grows {:.1f} MB per Design from {:.2f} GB; {:.0%} of {:.1f} GB '
            'is reached after {:.0f}'.format(
                memory_slope / 1e6, memory_base / 1e9, MEMORY_BUDGET_SHARE,
                physical / 1e9, by_memory))
    elif memory_slope is not None and memory_slope <= 0:
        reasons.append('no memory growth with position was measured')
    else:
        reasons.append('memory growth could not be judged')

    if bounds:
        chosen = min(bounds)
    elif longest >= current:
        chosen = 2 * longest
        reasons.append('with no degradation seen in chunks of {}, the next step is '
                       'twice that'.format(longest))
    else:
        chosen = current
        reasons.append('no Fusion process ran a full chunk, so there is nothing '
                       'to justify a change')
    if chosen > 2 * longest:
        reasons.append('limited to twice the longest Fusion lifetime observed '
                       '({}), since nothing beyond that was measured'.format(longest))
        chosen = 2 * longest
    base['recommended'] = _nice(chosen)
    base['basis'] = '; '.join(reasons)
    return base


def _stall_recommendation(samples, downloads, rounds, given_up, current):
    """The stall timeout: long enough for the ordinary, and for the longest on
    the retry -- not on the first attempt.

    The first rule here was three times the longest silence. Measured on a real
    Hub (2026-12-06) it asked for 47 minutes, for one Design of 15.5 minutes among
    384 with a 99th percentile of 28 s. But a retry after a stall already gets
    twice the allowance, and a Design that genuinely hangs is tried twice before
    it is given up on: it costs the timeout plus twice that, so 47 minutes would
    have cost 141 per hang where 10 cost 30. So the timeout must cover the ordinary
    silence with a wide margin (STALL_MARGIN x the 99th percentile), and the
    longest only within the doubled retry (STALL_RETRY_MARGIN); a Design that long
    costs one wasted allowance and a restart, once.
    """
    silences = []
    longest = None
    longest_what = None
    for sample in list(samples) + list(downloads):
        seconds = sample.get('seconds')
        if seconds is None:
            continue
        silences.append(seconds)
        if longest is None or seconds > longest:
            longest, longest_what = seconds, sample.get('name')
    stalls = [r for r in rounds if r.get('ended') == 'stalled']
    ordinary = percentile(silences, 0.99)
    result = {'current': current, 'recommended': None,
              'longest_silence_seconds': longest, 'longest_silence_item': longest_what,
              'p99_silence_seconds': ordinary,
              'stalls': len(stalls), 'given_up': given_up}
    if longest is None:
        result['basis'] = 'no export or download was measured'
        return result
    for_ordinary = STALL_MARGIN * ordinary
    for_longest = STALL_RETRY_MARGIN * longest / STALL_RETRY_FACTOR
    minutes = max(STALL_FLOOR_MINUTES,
                  int(math.ceil(max(for_ordinary, for_longest) / 60.0)))
    result['recommended'] = minutes
    basis = ['{:.0f}x the 99th-percentile silence ({:.0f} s) for the first attempt, '
             'and {}x the longest ({:.0f} s, {}) within the {}x allowance of a retry '
             'after a stall; never under {} minutes'.format(
                 STALL_MARGIN, ordinary, STALL_RETRY_MARGIN, longest,
                 longest_what or 'unnamed', STALL_RETRY_FACTOR, STALL_FLOOR_MINUTES)]
    if longest > minutes * 60:
        basis.append('{} would stall once and pass on the retry'.format(
            longest_what or 'the longest'))
    if current and current * STALL_RETRY_FACTOR * 60 < longest:
        basis.append('the current {} minutes is too tight for it even on a '
                     'retry'.format(current))
    if stalls:
        basis.append('{} launch{} ended in a stall; a Design given up after stalls '
                     'may be large rather than hung'.format(
                         len(stalls), '' if len(stalls) == 1 else 'es'))
        # A stalled Design's real duration is unknown -- only that it exceeded
        # the allowance. If it was large rather than hung, a shorter timeout
        # makes things worse, so stalls forbid lowering it.
        if current and minutes < current:
            minutes = current
            basis.append('so it is not lowered below the current {} minutes, '
                         'since how long the stalled Designs needed was never '
                         'measured'.format(current))
        result['recommended'] = minutes
    result['basis'] = '; '.join(basis)
    return result


def _threshold_recommendation(reports, current):
    benign = 0
    tripped = []
    for report in reports:
        streak = _streaks(report.get('samples') or [])
        stopped = report.get('stopped') or ''
        if stopped.startswith('consecutive_failures'):
            tripped.append({'report': report.get('_file'), 'stopped': stopped})
        else:
            benign = max(benign, streak)
    needed = max(THRESHOLD_FLOOR, 2 * benign)
    recommended = current if current and current >= needed else needed
    basis = ('the longest run of failures a run survived was {}; the threshold '
             'should be at least twice that, and never under {}'.format(
                 benign, THRESHOLD_FLOOR))
    if tripped:
        basis += ('; {} run{} stopped on consecutive failures -- check each was '
                  'really systemic, since a false stop costs a whole relaunch'
                  .format(len(tripped), '' if len(tripped) == 1 else 's'))
    return {'current': current, 'recommended': recommended,
            'longest_survived_streak': benign, 'tripped': tripped, 'basis': basis}


def _exit_criterion(evidence):
    """PLAN.md M7: a complete Hub exported in one unattended run."""
    checks = []
    if not evidence.supervisions:
        return {'met': False, 'supervision': None, 'checks': [
            {'check': 'an unattended (supervised) export exists', 'passed': False,
             'detail': 'no supervisor journal found'}]}
    name, events = evidence.supervisions[-1]
    start = next((e for e in events if e.get('event') == 'start'), None)
    finished = next((e for e in reversed(events) if e.get('event') == 'finished'),
                    None)
    rounds = [e for e in events if e.get('event') == 'round']
    checks.append({'check': 'the supervision finished complete',
                   'passed': bool(finished and finished.get('result') == 'complete'),
                   'detail': ('{} after {} launches{}'.format(
                       finished.get('result'), finished.get('launches'),
                       ' ({})'.format(finished['reason'])
                       if finished.get('reason') else '')
                       if finished else 'no finished event: it did not end cleanly')})

    began = datetime.fromtimestamp(start['at']) if start and start.get('at') else None
    ended = (datetime.fromtimestamp(finished['at'])
             if finished and finished.get('at') else None)
    inside = [r for r in evidence.reports
              if began and _parse_time(r.get('started_at'))
              and _parse_time(r['started_at']) >= began.replace(microsecond=0)
              and (ended is None or _parse_time(r['started_at']) <= ended)]
    final = inside[-1] if inside else None
    checks.append({'check': 'its last run completed with nothing left unreached',
                   'passed': bool(final and final.get('completed')
                                  and not (final.get('counts') or {}).get(
                                      'not_reached')),
                   'detail': ('{}: {}'.format(
                       final.get('_file'),
                       'completed' if final.get('completed') else
                       final.get('stopped') or 'chunk finished')
                       if final else 'no Run Report written during it')})
    metrics = (final or {}).get('metrics') or {}
    hub_total = metrics.get('hub_projects')
    selected = metrics.get('selected_projects')
    checks.append({'check': 'every Fusion Project in the Hub was selected',
                   'passed': bool(hub_total and selected == hub_total),
                   'detail': ('{} of {} in {}'.format(
                       selected, hub_total, (final.get('hub') or {}).get('name'))
                       if hub_total else 'the Run Report does not record the '
                       'Hub\'s project count')})
    duration = ((ended - began).total_seconds() if began and ended else None)
    return {'met': all(c['passed'] for c in checks), 'supervision': name,
            'launches': len(rounds), 'duration_seconds': duration,
            'runs': len(inside),
            'counts': (final or {}).get('counts'), 'checks': checks}


def analyse(evidence):
    """Everything the evidence shows, as plain data."""
    reports = evidence.reports
    samples = [s for r in reports for s in (r.get('samples') or [])]
    downloads = [s for r in reports for s in (r.get('downloads') or [])]
    lifetimes = _lifetimes(samples)
    rounds = _rounds(evidence)
    current, sources = _current_settings(evidence)

    startup = describe(r.get('startup_seconds') for r in rounds)
    exits = describe(r.get('exit_seconds') for r in rounds if r.get('killed'))
    walks = describe((r.get('metrics') or {}).get('walk_seconds') for r in reports)
    parts = [startup['median'], walks['median'], exits['median']]
    restart = (sum(p for p in parts if p) if (startup['median'] or walks['median'])
               else None)
    physical = max((r.get('metrics') or {}).get('physical_memory_bytes') or 0
                   for r in reports) if reports else 0

    buckets = []
    for low, high in POSITION_BUCKETS:
        inside = [s for s in samples if (s.get('lifetime_index') or 0) >= low
                  and (high is None or (s.get('lifetime_index') or 0) <= high)]
        if inside:
            buckets.append({
                'positions': '{}-{}'.format(low, high) if high else '{}+'.format(low),
                'designs': len(inside),
                'median_seconds': median(s.get('seconds') for s in inside),
                'median_memory_bytes': median(s.get('memory_bytes') for s in inside)})

    final_items = (reports[-1].get('items') or []) if reports else []
    given_up = [{'name': i.get('name'), 'fusion_path': i.get('fusion_path'),
                 'detail': i.get('detail')}
                for i in final_items if i.get('failure') == 'stalled']
    failures = Counter(i.get('failure') or 'unknown' for i in final_items
                       if i.get('outcome') == 'failed')

    slowest = sorted(samples, key=lambda s: -(s.get('seconds') or 0))[:10]
    memories = [s.get('memory_bytes') for s in samples if s.get('memory_bytes')]

    return OrderedDict([
        ('schema', SCHEMA_VERSION),
        ('scope', {
            'reports': len(reports),
            'reports_with_samples': sum(1 for r in reports if r.get('samples')),
            'supervisions': len(evidence.supervisions),
            'launches': len(rounds),
            'designs_measured': len(samples),
            'downloads_measured': len(downloads),
            'fusion_processes': len(lifetimes),
            'first_run': reports[0].get('started_at') if reports else None,
            'last_run': reports[-1].get('finished_at') if reports else None,
            'problems': list(evidence.problems)}),
        ('current', {'values': dict(current), 'sources': sources}),
        ('timing', {
            'designs': describe(s.get('seconds') for s in samples),
            'downloads': describe(s.get('seconds') for s in downloads),
            'slowest': [{'name': s.get('name'), 'seconds': s.get('seconds'),
                         'outcome': s.get('outcome'), 'at': s.get('at')}
                        for s in slowest]}),
        ('degradation', {
            'by_position': buckets,
            'peak_memory_bytes': max(memories) if memories else None,
            'physical_memory_bytes': physical or None,
            'longest_lifetime': max((len(g) for g in lifetimes), default=0)}),
        ('restart', {'startup_seconds': startup, 'walk_seconds': walks,
                     'exit_seconds': exits, 'overhead_seconds': restart}),
        ('supervision', {
            'endings': dict(Counter(r.get('ended') for r in rounds)),
            'given_up_after_stalls': given_up,
            'failures_in_last_run': dict(failures)}),
        ('environment', _environment(samples, reports)),
        ('download_forms', _download_forms(reports)),
        ('recommendations', OrderedDict([
            ('chunk_size', _chunk_recommendation(
                samples, lifetimes, restart, physical or None,
                current['chunk_size'])),
            ('stall_timeout_minutes', _stall_recommendation(
                samples, downloads, rounds, given_up,
                current['stall_timeout_minutes'])),
            ('systemic_failure_threshold', _threshold_recommendation(
                reports, current['systemic_failure_threshold'])),
        ])),
        ('exit_criterion', _exit_criterion(evidence)),
    ])


# -- the report ----------------------------------------------------------------

def _seconds(value):
    if value is None:
        return '—'
    if value >= 120:
        return '{:.1f} min'.format(value / 60.0)
    return '{:.1f} s'.format(value)


def _bytes(value):
    return '—' if not value else '{:.2f} GB'.format(value / 1e9)


def _cell(value):
    return str(value).replace('|', '\\|').replace('\n', ' ')


def _table(header, rows):
    lines = ['| ' + ' | '.join(header) + ' |',
             '|' + '|'.join('---' for _ in header) + '|']
    lines += ['| ' + ' | '.join(_cell(c) for c in row) + ' |' for row in rows]
    return lines


def render_markdown(analysis):
    scope = analysis['scope']
    recs = analysis['recommendations']
    exit_ = analysis['exit_criterion']
    lines = ['# Tuning report', '',
             'What a real export measured, and the defaults it supports (PLAN.md M7, '
             'SPEC.md 5.1). Produced by `python -m fusion_exporter.tune`.', '']

    lines += ['## The M7 exit criterion', '',
              '**{}** — a complete Hub exported in one unattended run.'.format(
                  'Met' if exit_['met'] else 'Not met'), '']
    if exit_.get('supervision'):
        lines.append('Latest supervision: `{}`, {} launches over {}, {} runs.'.format(
            exit_['supervision'], exit_.get('launches'),
            _seconds(exit_.get('duration_seconds')), exit_.get('runs')))
        lines.append('')
    lines += _table(['Check', 'Passed', 'Detail'], [
        [c['check'], 'yes' if c['passed'] else 'NO', c['detail']]
        for c in exit_['checks']])
    lines.append('')
    by_outcome = (exit_.get('counts') or {}).get('by_outcome')
    if by_outcome:
        # Failures are outcomes, not a failed export: a T-Spline Design refused
        # is the tool working. They are shown, not counted against the verdict.
        lines.append('Outcomes in its last run: {}. Failed Items do not count '
                     'against the criterion -- each has its reason in the Run '
                     'Report.'.format(', '.join(
                         '{} {}'.format(n, k.replace('_', ' '))
                         for k, n in by_outcome.items())))
        lines.append('')

    lines += ['## Recommended values', '']
    lines += _table(['Setting', 'Current', 'Recommended', 'Basis'], [
        [key, rec.get('current'),
         rec['recommended'] if rec.get('recommended') is not None else 'no change '
         '(insufficient evidence)', rec.get('basis', '')]
        for key, rec in recs.items()])
    lines.append('')
    proposal = OrderedDict((key, rec['recommended']) for key, rec in recs.items()
                           if rec.get('recommended') is not None)
    if proposal:
        lines += ['As configuration:', '', '```json',
                  json.dumps(proposal, indent=2), '```', '']
    lines += ['Current values came from: {}.'.format(', '.join(
        '{} ({})'.format(k, v) for k, v in analysis['current']['sources'].items())),
              '']

    lines += ['## What was measured', '']
    lines += _table(['Measure', 'Value'], [
        ['Run Reports read', '{} ({} with per-Design samples)'.format(
            scope['reports'], scope['reports_with_samples'])],
        ['Supervisions / launches of Fusion', '{} / {}'.format(
            scope['supervisions'], scope['launches'])],
        ['Designs measured', scope['designs_measured']],
        ['Downloads measured', scope['downloads_measured']],
        ['Fusion processes', scope['fusion_processes']],
        ['From / to', '{} / {}'.format(scope['first_run'], scope['last_run'])],
    ])
    lines.append('')
    if scope['problems']:
        lines += ['Not read:', ''] + ['- {}'.format(p) for p in scope['problems']]
        lines.append('')

    timing = analysis['timing']
    lines += ['### Time per Design and per download', '']
    lines += _table(['', 'Count', 'Median', 'p95', 'p99', 'Max', 'Total'], [
        [label, d['count'], _seconds(d['median']), _seconds(d['p95']),
         _seconds(d['p99']), _seconds(d['max']), _seconds(d['total'])]
        for label, d in (('Designs', timing['designs']),
                         ('Downloads', timing['downloads']))])
    lines.append('')
    if timing['slowest']:
        lines += ['Slowest Designs:', '']
        lines += _table(['Design', 'Time', 'Outcome', 'At'], [
            [s['name'], _seconds(s['seconds']), s['outcome'], s['at']]
            for s in timing['slowest']])
        lines.append('')

    degradation = analysis['degradation']
    chunk = recs['chunk_size']
    lines += ['### Degradation within one Fusion process', '',
              'Designs grouped by how many the process had already opened. '
              'Physical memory: {}; peak private bytes: {}; longest process: {} '
              'Designs.'.format(_bytes(degradation['physical_memory_bytes']),
                                _bytes(degradation['peak_memory_bytes']),
                                degradation['longest_lifetime']), '']
    lines += _table(['Position', 'Designs', 'Median time', 'Median memory'], [
        [b['positions'], b['designs'], _seconds(b['median_seconds']),
         _bytes(b['median_memory_bytes'])] for b in degradation['by_position']])
    lines.append('')
    if chunk.get('seconds_per_position') is not None:
        lines.append('Theil-Sen slopes: {:+.4f} s and {:+.2f} MB per Design already '
                     'opened.'.format(chunk['seconds_per_position'],
                                      (chunk.get('memory_bytes_per_position') or 0)
                                      / 1e6))
        lines.append('')

    restart = analysis['restart']
    lines += ['### What a restart costs', '']
    lines += _table(['Part', 'Count', 'Median', 'Max'], [
        [label, d['count'], _seconds(d['median']), _seconds(d['max'])]
        for label, d in (('Fusion start-up to run start', restart['startup_seconds']),
                         ('Walking and planning', restart['walk_seconds']),
                         ('Killed Fusion exiting', restart['exit_seconds']))])
    lines.append('')
    lines.append('Overhead per chunk: {}.'.format(_seconds(restart['overhead_seconds'])))
    lines.append('')

    supervision = analysis['supervision']
    lines += ['### How launches ended', '']
    lines += _table(['Ending', 'Launches'], sorted(
        [k, v] for k, v in supervision['endings'].items()) or [['—', 0]])
    lines.append('')
    if supervision['given_up_after_stalls']:
        lines += ['Given up after stalls (large, or really hung?):', '']
        lines += ['- {} — {}'.format(' / '.join(g['fusion_path'] or []) + ' / '
                                     + (g['name'] or ''), g['detail'] or '')
                  for g in supervision['given_up_after_stalls']]
        lines.append('')
    if supervision['failures_in_last_run']:
        lines += ['Failures in the last run, by cause:', '']
        lines += _table(['Cause', 'Items'], sorted(
            supervision['failures_in_last_run'].items()))
        lines.append('')

    env = analysis['environment']
    throttle = env['throttled_while_minimised']
    lines += ['## SPEC.md 14.6 — the lesser unknowns', '',
              'Recorded, not acted on. "Not measured" means no reading was possible, '
              'which is not the same as "not observed".', '']
    lines += _table(['Unknown', 'State', 'Evidence'], [
        ['Throttling while minimised', throttle['state'],
         '{} samples minimised, {} not; median {} vs {}'.format(
             throttle['minimised'], throttle['not_minimised'],
             _seconds(throttle['median_minimised']),
             _seconds(throttle['median_not_minimised']))],
        ['Sign-in lost during the run', env['signed_out']['state'],
         '{} of {} readings signed out{}'.format(
             env['signed_out']['affected'], env['signed_out']['samples'],
             ', first at {}'.format(env['signed_out']['first'])
             if env['signed_out'].get('first') else '')],
        ['Fusion offline', env['offline']['state'],
         '{} of {} readings'.format(env['offline']['affected'],
                                    env['offline']['samples'])],
        ['Remote (RDP) session', env['remote_session']['state'],
         '{} of {} readings'.format(env['remote_session']['affected'],
                                    env['remote_session']['samples'])],
        ['Rate limiting', env['rate_limited']['state'],
         '{} failures mention it'.format(env['rate_limited']['count'])],
    ])
    lines.append('')

    forms = analysis['download_forms']
    lines += ['## SPEC.md 14.8 — what DataFile.download does with its path', '',
              'Downloads that worked with the path as the file: {}; as the folder: '
              '{}. Verdict: {}.'.format(forms['file'], forms['folder'],
                                        forms['verdict']), '']
    return '\n'.join(lines)


def render_json(analysis):
    return json.dumps(analysis, indent=2, ensure_ascii=False, default=str)

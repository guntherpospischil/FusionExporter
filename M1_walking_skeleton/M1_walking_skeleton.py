"""M1 walking skeleton (PLAN.md M1) -- one Fusion Project exported end-to-end.

Set PROJECT_NAME and EXPORT_TARGET below, then run this as a Fusion Script. There
is no dialog and no configuration file yet; both arrive in M5.

What this proves, and what it is for: that traversal, invisible document opens,
both exporters, verification and close actually work together on real cloud data --
and what it costs. The numeric defaults in SPEC.md section 5.1 are reasoned guesses;
the figures this prints are what should replace them.

Install: Utilities -> Scripts and Add-Ins -> Scripts -> + -> Script from folder,
and pick this folder. Keep it inside the repository: the script finds the
fusion_exporter package by looking one directory up.
"""

import os
import sys
import traceback

import adsk.core

# ---------------------------------------------------------------- settings
PROJECT_NAME = 'CHANGE ME'
EXPORT_TARGET = r'D:\FusionExport'
HUB_NAME = None          # None = search every reachable Hub for the project
OPEN_VISIBLE = False     # invisible is measured as safe (SPEC.md section 14.1)
WANT_TEMP_IDS = False    # SPEC.md section 8.4
YIELD_TO_UI = True       # keeps Fusion repainting; see responsiveness.py
FORCE_VISIBILITY = False # switch hidden components on for STEP (SPEC.md 7.2)
FULL_REEXPORT = False    # ignore the manifest and export everything (SPEC.md 9.2)
# -------------------------------------------------------------------------

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)


def _drop_cached_modules():
    """Fusion keeps imported modules between runs, so edits appear not to take.

    Dropping our own package from the module cache makes iterating on the code
    bearable without restarting Fusion. It never touches adsk or the standard
    library.
    """
    for name in [n for n in sys.modules if n.split('.')[0] == 'fusion_exporter']:
        del sys.modules[name]


def run(context):
    ui = None
    try:
        app = adsk.core.Application.get()
        ui = app.userInterface

        if PROJECT_NAME == 'CHANGE ME':
            ui.messageBox(
                'Set PROJECT_NAME and EXPORT_TARGET at the top of\n{}'.format(
                    os.path.abspath(__file__)))
            return

        _drop_cached_modules()
        from fusion_exporter.core.paths import METADATA_DIR
        from fusion_exporter.core.outcomes import Outcome
        from fusion_exporter.fusion.runner import run_skeleton

        lines = []

        def log(message=''):
            lines.append(str(message))

        log('M1 walking skeleton')
        log('target: {}'.format(EXPORT_TARGET))
        log('opens: {}'.format('visible' if OPEN_VISIBLE else 'invisible'))
        log('ui yield: {}'.format('on' if YIELD_TO_UI else 'off'))
        log('')

        results, metrics = run_skeleton(
            app, PROJECT_NAME, EXPORT_TARGET, hub_name=HUB_NAME, log=log,
            want_temp_ids=WANT_TEMP_IDS, visible=OPEN_VISIBLE,
            yield_to_ui=YIELD_TO_UI, force_visibility=FORCE_VISIBILITY,
            full_reexport=FULL_REEXPORT)

        counts = {}
        for result in results:
            counts[result.outcome] = counts.get(result.outcome, 0) + 1

        log('')
        log('outcomes:')
        for outcome in Outcome:
            if counts.get(outcome):
                log('  {:<24} {}'.format(outcome.value, counts[outcome]))

        failures = [r for r in results if r.outcome is Outcome.FAILED]
        if failures:
            log('')
            log('failures:')
            for result in failures:
                log('  {} / {}: {} -- {}'.format(
                    '/'.join(result.fusion_path), result.name,
                    result.failure.value if result.failure else '?',
                    result.detail))

        report = '\n'.join(lines)
        log_path = os.path.join(EXPORT_TARGET, METADATA_DIR, 'm1-skeleton-log.txt')
        try:
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
            with open(log_path, 'w', encoding='utf-8') as handle:
                handle.write(report)
                handle.write('\n')
        except Exception:
            log_path = '(could not be written)'

        stopped = metrics.get('stopped')
        banner = 'STOPPED EARLY: {}\n\n'.format(stopped) if stopped else ''
        report_path = metrics.get('report')
        if report_path:
            log_path = '{}\n\nRun Report:\n{}'.format(log_path, report_path)
        downloads = metrics.get('downloads_stopped')
        if downloads:
            banner += 'DOWNLOADS STOPPED: {}\n(Designs carried on)\n\n'.format(
                downloads)
        ui.messageBox(
            banner +
            '{} Designs in {:.1f} minutes\n'
            'seconds per Design: {}\n'
            'slowdown last-5 vs first-5: {}\n'
            'peak memory: {}\n'
            'UI yields: {}\n\n'
            'Full log:\n{}'.format(
                metrics['designs'], metrics['total_seconds'] / 60.0,
                '{:.2f}'.format(metrics['seconds_per_design'])
                if metrics['seconds_per_design'] else 'n/a',
                '{:.2f}x'.format(metrics['degradation_ratio'])
                if metrics['degradation_ratio'] else 'not enough samples',
                '{:.2f} GB'.format(metrics['peak_memory_bytes'] / 1e9)
                if metrics['peak_memory_bytes'] else 'unavailable',
                metrics.get('ui_yields', 0),
                log_path))

    except Exception:
        if ui:
            ui.messageBox('M1 skeleton failed:\n{}'.format(traceback.format_exc()))

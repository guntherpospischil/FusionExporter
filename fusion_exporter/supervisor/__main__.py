"""``python -m fusion_exporter.supervisor`` -- run the configured export unattended.

Checks the machine first (SPEC.md section 12) and refuses to start on a blocking
problem. Then holds the machine awake and supervises Fusion until the export is
complete, stopped, or cannot progress. Writes its log and its events to the Export
Target's ``_fusion-exporter`` folder as they happen, as well as to the console
(core/journal.py), so ``python -m fusion_exporter.tune`` can analyse the export
afterwards.

Exit status: 0 complete, 1 stopped or gave up, 2 could not start.
"""

import argparse
import os
import sys
from datetime import datetime

from ..core import config as config_store
from ..core import journal as journal_module
from ..core import preflight
from ..core.paths import OutputLayout
from . import loop, windows


def _free_bytes(path):
    import shutil
    probe = path
    while probe and not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            return None
        probe = parent
    try:
        return shutil.disk_usage(probe).free
    except OSError:
        return None


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog='python -m fusion_exporter.supervisor',
        description='Run the configured Fusion export unattended.')
    parser.add_argument('--config', default=config_store.default_path(),
                        help='configuration file (default: %(default)s)')
    parser.add_argument('--fusion', help='Fusion launcher to start '
                        '(default: found under %%LOCALAPPDATA%%)')
    parser.add_argument('--check', action='store_true',
                        help='run the checks only, and launch nothing')
    args = parser.parse_args(argv)

    started_at = datetime.now()
    # Lines logged before the journal is opened -- the checks -- are held and
    # written once it is; a --check run, or one refused, writes nothing.
    journal = journal_module.Journal()

    def log(message):
        line = '{:%Y-%m-%d %H:%M:%S}  {}'.format(datetime.now(), message)
        journal.line(line)
        print(line, flush=True)

    try:
        config = config_store.load(args.config)
        problems = config.problems()
    except config_store.ConfigError as error:
        config, problems = None, error.problems

    target = config.export_target if config and config.export_target else ''
    findings = preflight.judge_machine(
        config_problems=problems,
        target_writable=windows.target_writable(target) if target else False,
        free_bytes=_free_bytes(target) if target else None,
        fusion_running=windows.fusion_running(),
        screen_lock_after_minutes=windows.screen_lock_minutes())
    for finding in findings:
        log('{}: {}'.format('BLOCKED' if finding.level == preflight.BLOCK
                            else 'warning', finding.message))
    launcher = args.fusion or windows.find_launcher()
    if not launcher or not os.path.isfile(launcher):
        log('BLOCKED: Fusion\'s launcher was not found ({}); give it with --fusion '
            '-- the target of the Start-menu shortcut "Autodesk Fusion"'.format(
                'no such file: ' + args.fusion if args.fusion else
                'no FusionLauncher.exe with its FusionLauncher.exe.ini under '
                + windows.launcher_base()))
        return 2
    log('Fusion is started with {}'.format(launcher))
    if preflight.blocking(findings):
        log('not starting.')
        return 2
    if args.check:
        log('checks passed; --check given, so nothing was launched.')
        return 0

    layout = OutputLayout(config.export_target)
    if not journal.open(layout.metadata_dir(), started_at):
        print('warning: the supervisor log cannot be written ({}); continuing '
              'without it'.format(journal.problem), flush=True)
    settings = loop.Settings(stall_timeout_seconds=config.stall_timeout_minutes * 60)
    log('supervising {} into {} in chunks of {} Designs'.format(
        ', '.join(p.name or p.id for p in config.projects), config.export_target,
        config.chunk_size))
    journal.event({'event': 'config', 'hub': config.hub_name,
                   'projects': [p.name or p.id for p in config.projects],
                   'chunk_size': config.chunk_size,
                   'stall_timeout_minutes': config.stall_timeout_minutes,
                   'systemic_failure_threshold': config.systemic_failure_threshold})

    with windows.KeepAwake():
        result, reason, rounds = loop.supervise(
            windows.FusionProcess(launcher), args.config, layout.manifest_path(),
            settings, log, on_event=journal.event,
            # Where the add-in looks for requests, whatever --config says.
            channel_path=config_store.default_path())

    log('finished: {}{} after {} launch{}'.format(
        result.replace('_', ' '), ' ({})'.format(reason) if reason else '',
        len(rounds), '' if len(rounds) == 1 else 'es'))
    if journal.text_path:
        print('log: {}'.format(journal.text_path), flush=True)
    return 0 if result == loop.Result.COMPLETE else 1


if __name__ == '__main__':
    sys.exit(main())

"""``python -m fusion_exporter.tune <Export Target>`` -- what a real export measured.

Reads every Run Report and supervisor journal in the Export Target's
``_fusion-exporter`` folder and writes a tuning report beside them, as a pair:
``tuning-YYYYMMDD-HHMMSS.md`` to read and ``.json`` to script. It gives the
measured values for SPEC.md 5.1's defaults, the SPEC.md 14.6 observations, and
whether the M7 exit criterion is met (PLAN.md M7). Changes nothing else.

Runs outside Fusion, on any Python 3.7 or later.

Exit status: 0 written, 2 nothing to analyse.
"""

import argparse
import os
import sys
from datetime import datetime

from .core import files, tuning
from .core.paths import METADATA_DIR


def _metadata_dir(path):
    if os.path.basename(os.path.normpath(path)) == METADATA_DIR:
        return path
    return os.path.join(path, METADATA_DIR)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog='python -m fusion_exporter.tune',
        description='Analyse the Run Reports of an Export Target and recommend '
                    'chunk_size, stall_timeout_minutes and '
                    'systemic_failure_threshold.')
    parser.add_argument('target', help='the Export Target, or its '
                        '{} folder'.format(METADATA_DIR))
    args = parser.parse_args(argv)

    metadata_dir = _metadata_dir(args.target)
    evidence = tuning.load(metadata_dir)
    if not evidence.reports and not evidence.supervisions:
        print('nothing to analyse: no Run Reports or supervisor journals in {}'
              .format(metadata_dir))
        return 2

    analysis = tuning.analyse(evidence)
    base = os.path.join(metadata_dir,
                        'tuning-{:%Y%m%d-%H%M%S}'.format(datetime.now()))
    files.write_text_atomically(base + '.md', tuning.render_markdown(analysis))
    files.write_text_atomically(base + '.json', tuning.render_json(analysis))

    exit_ = analysis['exit_criterion']
    print('M7 exit criterion: {}'.format('met' if exit_['met'] else 'not met'))
    for check in exit_['checks']:
        print('  [{}] {} -- {}'.format('x' if check['passed'] else ' ',
                                       check['check'], check['detail']))
    print('recommended:')
    for key, rec in analysis['recommendations'].items():
        print('  {:<28} {} -> {}'.format(
            key, rec.get('current'),
            rec['recommended'] if rec.get('recommended') is not None
            else 'no change (insufficient evidence)'))
    print('written: {}.md'.format(base))
    return 0


if __name__ == '__main__':
    sys.exit(main())

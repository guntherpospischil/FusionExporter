"""Compare two Fusion Archives by category. Plain Python -- no Fusion needed.

    python compare_archives.py visible.f3d invisible.f3d

A Fusion Archive is a zip container. Its streams fall into categories that matter
very differently: geometry and design data are the archive's point, while the OGS
graphics cache and the browser's model-tree state are viewport artefacts that an
invisibly-opened document never builds.

This exists because the raw file sizes of two correct archives of the same design
can differ by a quarter (SPEC.md section 14.1), and the only way to tell a missing
viewport cache from missing geometry is to look inside.

Note: entries are matched by uncompressed length and CRC32, both read from the zip
headers. The payloads are not decompressed -- Fusion uses a compression method
Python's zipfile cannot read -- and the stream names carry fresh GUIDs on every
export, so names cannot be matched directly.
"""

import sys
import zipfile

CATEGORIES = (
    ('Breps.BlobParts', 'BREP geometry'),
    ('Design1/', 'design data + history'),
    ('ProteinAssets', 'appearances'),
    ('DesignConfigurationTable', 'configurations'),
    ('OGS.BlobFolder', 'OGS graphics cache'),
    ('FusionBrowserSegment', 'browser model-tree state'),
    ('FusionACTSegment', 'ACT segment'),
    ('Manifest.dat', 'manifest'),
)

#: Viewport artefacts. An invisibly-opened document never draws, so it has nothing
#: to cache here. A difference is expected and harmless.
VIEWPORT_CATEGORIES = frozenset({'OGS graphics cache', 'browser model-tree state'})

#: The archive's reason for existing. Any difference here is disqualifying.
CRITICAL_CATEGORIES = frozenset({'BREP geometry', 'design data + history'})

#: Everything else is ancillary: a difference is neither expected nor fatal, and
#: is reported as unexplained rather than quietly tolerated.


def entries(path):
    with zipfile.ZipFile(path) as archive:
        return [(info.filename, info.file_size, info.CRC)
                for info in archive.infolist()]


def categorise(name):
    for needle, label in CATEGORIES:
        if needle in name:
            return label
    return 'other'


def compare(left_path, right_path):
    left = entries(left_path)
    right = entries(right_path)

    print('{}: {} entries'.format(left_path, len(left)))
    print('{}: {} entries'.format(right_path, len(right)))
    print()

    critical_concerns = []
    unexplained = []
    header = '{:<28} {:>14} {:>14}  {}'
    print(header.format('category', 'left', 'right', 'verdict'))
    print('-' * 88)

    labels = [label for _needle, label in CATEGORIES] + ['other']
    for label in labels:
        left_sizes = sorted(s for n, s, _c in left if categorise(n) == label)
        right_sizes = sorted(s for n, s, _c in right if categorise(n) == label)
        if not left_sizes and not right_sizes:
            continue

        delta = sum(right_sizes) - sum(left_sizes)
        if left_sizes == right_sizes:
            verdict = 'same lengths'
        elif label in CRITICAL_CATEGORIES:
            verdict = 'DISQUALIFYING ({:+d} B)'.format(delta)
            critical_concerns.append(label)
        elif label in VIEWPORT_CATEGORIES:
            verdict = 'viewport artefact, expected ({:+d} B)'.format(delta)
        else:
            verdict = 'unexplained ({:+d} B)'.format(delta)
            unexplained.append('{} ({:+d} B)'.format(label, delta))

        print(header.format(label, sum(left_sizes), sum(right_sizes), verdict))

    print()
    identical = len({(s, c) for _n, s, c in left} & {(s, c) for _n, s, c in right})
    print('streams identical in both length and CRC: {}'.format(identical))
    print()

    if critical_concerns:
        print('VERDICT: geometry or design data differs: {}'.format(
            ', '.join(critical_concerns)))
        print('These archives do not carry the same model. Do not conclude that')
        print('invisible export is safe.')
        return 1

    print('VERDICT: geometry and design data have matching stream lengths, so the')
    print('archives carry the same model. Matching lengths with differing CRCs is')
    print('the signature of an embedded per-export identifier.')
    if unexplained:
        print()
        print('Unexplained, outside the critical and viewport categories:')
        for item in unexplained:
            print('  - {}'.format(item))
        print('Small deltas here are most likely embedded identifiers of differing')
        print('length rather than missing content -- a missing material or')
        print('appearance would cost kilobytes, not bytes. Not proven either way.')
    print()
    print('This is structural evidence, not proof. For functional proof, import')
    print('both archives and compare the models: see archive_content_probe.')
    return 0


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    return compare(argv[1], argv[2])


if __name__ == '__main__':
    sys.exit(main(sys.argv))

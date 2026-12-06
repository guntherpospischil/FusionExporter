"""SPEC §14.1 residual -- are the two archives functionally the same model?

compare_archives.py shows that an invisibly-exported Fusion Archive differs from a
visibly-exported one only in viewport streams, with geometry and design data equal
in length. That is structural evidence, not proof: equal length with a different
CRC is consistent with an embedded identifier, and also (just about) with different
content.

This probe settles it functionally. It imports both archives into new documents and
compares what Fusion actually reconstructs: components, occurrences, bodies, volume,
surface area, timeline length and the set of appearance names. The appearance names
matter specifically -- comparing the archives left a 45-byte difference in the
appearance streams unexplained, and this is what would expose a lost material.

Run it on the folder holding visible.f3d and invisible.f3d, as written by
invisible_export_probe. Imports open two new documents and close them unsaved;
nothing is uploaded and nothing existing is touched.

Note: the import API cannot be called from inside a command's event handlers, which
is why this is a Script.
"""

import os
import traceback

import adsk.core
import adsk.fusion

ARCHIVES = ('visible.f3d', 'invisible.f3d')

#: Volumes are floating point; compare relatively, not exactly.
RELATIVE_TOLERANCE = 1e-9


def _design_of(document):
    return adsk.fusion.Design.cast(
        document.products.itemByProductType('DesignProductType'))


def _measure(design):
    """Everything worth comparing between two reconstructions of one model."""
    bodies = 0
    solids = 0
    volume = 0.0
    area = 0.0
    appearances = set()

    for component in design.allComponents:
        for body in component.bRepBodies:
            bodies += 1
            if body.isSolid:
                solids += 1
            try:
                properties = body.physicalProperties
                volume += properties.volume
                area += properties.area
            except Exception:
                pass
            try:
                if body.appearance:
                    appearances.add(body.appearance.name)
            except Exception:
                pass

    try:
        timeline = design.timeline.count
    except Exception:
        timeline = -1  # direct-modelling design: no timeline

    return {
        'components': design.allComponents.count,
        'occurrences': design.rootComponent.allOccurrences.count,
        'bodies': bodies,
        'solid_bodies': solids,
        'volume_cm3': volume,
        'area_cm2': area,
        'timeline_features': timeline,
        'appearances': sorted(appearances),
    }


def _import_and_measure(app, path):
    options = app.importManager.createFusionArchiveImportOptions(path)
    if not options:
        raise RuntimeError('could not create import options for {}'.format(path))

    imported = app.importManager.importToNewDocument(options)
    document = imported if hasattr(imported, 'products') else app.activeDocument
    if not document:
        raise RuntimeError('import produced no document for {}'.format(path))

    try:
        design = _design_of(document)
        if not design:
            raise RuntimeError('imported document exposed no Design product')
        return _measure(design)
    finally:
        try:
            document.close(False)
        except Exception:
            pass


def _compare(left, right):
    """Returns (matches, lines)."""
    lines = []
    matches = True

    for key in ('components', 'occurrences', 'bodies', 'solid_bodies',
                'timeline_features'):
        same = left[key] == right[key]
        matches = matches and same
        lines.append('  {:<20} {:>12} {:>12}  {}'.format(
            key, left[key], right[key], 'same' if same else 'DIFFERS'))

    for key in ('volume_cm3', 'area_cm2'):
        larger = max(abs(left[key]), abs(right[key])) or 1.0
        same = abs(left[key] - right[key]) / larger <= RELATIVE_TOLERANCE
        matches = matches and same
        lines.append('  {:<20} {:>12.6f} {:>12.6f}  {}'.format(
            key, left[key], right[key], 'same' if same else 'DIFFERS'))

    same_appearances = left['appearances'] == right['appearances']
    matches = matches and same_appearances
    lines.append('  {:<20} {:>12} {:>12}  {}'.format(
        'appearance count', len(left['appearances']), len(right['appearances']),
        'same' if same_appearances else 'DIFFERS'))
    if not same_appearances:
        lines.append('    only in visible:   {}'.format(
            sorted(set(left['appearances']) - set(right['appearances']))))
        lines.append('    only in invisible: {}'.format(
            sorted(set(right['appearances']) - set(left['appearances']))))
    else:
        lines.append('    appearances: {}'.format(', '.join(left['appearances'])))

    return matches, lines


def run(context):
    ui = None
    try:
        app = adsk.core.Application.get()
        ui = app.userInterface

        folder_dialog = ui.createFolderDialog()
        folder_dialog.title = 'Folder holding visible.f3d and invisible.f3d'
        if folder_dialog.showDialog() != adsk.core.DialogResults.DialogOK:
            return
        directory = folder_dialog.folder

        paths = [os.path.join(directory, name) for name in ARCHIVES]
        missing = [p for p in paths if not os.path.isfile(p)]
        if missing:
            ui.messageBox(
                'Expected both of {} in that folder.\n\nMissing:\n{}'.format(
                    ' and '.join(ARCHIVES), '\n'.join(missing)))
            return

        measurements = []
        for path in paths:
            measurements.append(_import_and_measure(app, path))

        matches, comparison = _compare(measurements[0], measurements[1])

        lines = ['SPEC 14.1 residual -- archive content probe',
                 '',
                 'Folder: {}'.format(directory),
                 '',
                 '  {:<20} {:>12} {:>12}'.format('measure', 'visible', 'invisible'),
                 '  ' + '-' * 60]
        lines.extend(comparison)
        lines.append('')
        if matches:
            lines.extend([
                'VERDICT: the two archives reconstruct the same model.',
                '',
                'SPEC 14.1 is closed: invisible export is safe, and the size',
                'difference between the archives is viewport cache only.',
            ])
        else:
            lines.extend([
                'VERDICT: the reconstructions DIFFER.',
                '',
                'Invisible export loses something. SPEC 13 should fall back to',
                'opening documents visibly until this is understood.',
            ])

        report = '\n'.join(lines)
        try:
            with open(os.path.join(directory, 'probe-archive-content.txt'),
                      'w', encoding='utf-8') as handle:
                handle.write(report)
                handle.write('\n')
        except Exception:
            pass

        ui.messageBox(report)

    except Exception:
        if ui:
            ui.messageBox('Probe failed:\n{}'.format(traceback.format_exc()))

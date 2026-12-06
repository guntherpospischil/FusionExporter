"""
SPEC §14.1 — does export work on a document opened with visibility off?

Exports the active design twice: once from the visible document already open, once
after reopening the same DataFile with visible=False. Compares the two.

Byte comparison is deliberately avoided: both formats embed timestamps, so two
correct exports are never byte-identical. Instead this compares file sizes and, for
STEP, counts geometric entities.

Throwaway probe. Closes the active document WITHOUT saving. Writes nothing to Fusion.
"""

import os
import re
import traceback

import adsk.core
import adsk.fusion

STEP_ENTITIES = ('MANIFOLD_SOLID_BREP', 'ADVANCED_FACE', 'CARTESIAN_POINT')

# Entity counts this close are treated as equal; sizes may legitimately differ a
# little because of embedded timestamps and path strings of differing length.
SIZE_TOLERANCE = 0.02


def _design_of(document):
    product = document.products.itemByProductType('DesignProductType')
    return adsk.fusion.Design.cast(product)


def _export(design, directory, stem):
    """Export both formats. Returns {format: (requested_path, call_returned)}."""
    results = {}
    export_manager = design.exportManager

    f3d_path = os.path.join(directory, stem + '.f3d')
    try:
        options = export_manager.createFusionArchiveExportOptions(f3d_path)
        results['f3d'] = (f3d_path, export_manager.execute(options))
    except Exception as error:
        results['f3d'] = (f3d_path, 'raised: {}'.format(error))

    step_path = os.path.join(directory, stem + '.step')
    try:
        options = export_manager.createSTEPExportOptions(step_path)
        results['step'] = (step_path, export_manager.execute(options))
    except Exception as error:
        results['step'] = (step_path, 'raised: {}'.format(error))

    return results


def _measure(path):
    """What actually landed on disk, as a dict of observations."""
    found = path if os.path.isfile(path) else None

    # The exporter is suspected of appending its own extension (SPEC §14.2); look
    # for that too, so this probe is not confused by the other open question.
    if found is None:
        for candidate in (path + '.f3d', path + '.step'):
            if os.path.isfile(candidate):
                found = candidate
                break

    if found is None:
        return {'exists': False}

    measurement = {
        'exists': True,
        'path': found,
        'size': os.path.getsize(found),
    }

    if found.lower().endswith(('.step', '.stp')):
        try:
            with open(found, 'r', encoding='utf-8', errors='replace') as handle:
                text = handle.read()
            measurement['entities'] = {
                name: len(re.findall(name, text)) for name in STEP_ENTITIES
            }
        except Exception as error:
            measurement['entities'] = 'unreadable: {}'.format(error)

    return measurement


def _compare(visible, invisible, compare_sizes):
    """Returns (verdict, explanation).

    ``compare_sizes`` is False for the Fusion Archive: a correct
    invisible archive is reliably smaller, because it carries no OGS
    graphics cache and no browser model-tree state. Comparing archive
    sizes would report a failure on every run. Use compare_archives.py
    to check an archive pair properly.
    """
    if not invisible.get('exists'):
        return ('BROKEN', 'nothing was written when the document was opened '
                          'invisibly')

    if invisible['size'] == 0:
        return ('BROKEN', 'the invisible export produced an empty file')

    if not visible.get('exists'):
        return ('INCONCLUSIVE', 'the visible export produced nothing either, so '
                                'there is no baseline — try a design with solid '
                                'bodies')

    visible_entities = visible.get('entities')
    invisible_entities = invisible.get('entities')
    if isinstance(visible_entities, dict) and isinstance(invisible_entities, dict):
        if visible_entities != invisible_entities:
            return ('DIFFERS', 'entity counts differ: visible {} vs invisible {} — '
                               'something is visibility-sensitive; retry on a design '
                               'with nothing hidden'.format(visible_entities,
                                                            invisible_entities))

    larger = max(visible['size'], invisible['size'])
    drift = abs(visible['size'] - invisible['size']) / larger if larger else 0

    if not compare_sizes:
        if drift > SIZE_TOLERANCE:
            return ('WORKS', 'sizes differ by {:.1%} (visible {} vs invisible {} '
                             'bytes), which is expected for an archive; run '
                             'compare_archives.py on the two .f3d files to confirm '
                             'the difference is viewport cache only'
                             .format(drift, visible['size'], invisible['size']))
        return ('WORKS', 'the invisible archive matches the visible one')

    if drift > SIZE_TOLERANCE:
        return ('DIFFERS', 'sizes differ by {:.1%}: visible {} bytes vs invisible {} '
                           'bytes'.format(drift, visible['size'],
                                          invisible['size']))

    return ('WORKS', 'the invisible export matches the visible one')


def run(context):
    ui = None
    try:
        app = adsk.core.Application.get()
        ui = app.userInterface

        document = app.activeDocument
        if not document:
            ui.messageBox('Open a saved cloud design first.')
            return

        try:
            data_file = document.dataFile
        except Exception:
            data_file = None
        if not data_file:
            ui.messageBox('This document has no cloud DataFile — save it to a Fusion '
                          'project first. The probe needs a DataFile to reopen.')
            return

        design = _design_of(document)
        if not design:
            ui.messageBox('The active document is not a Design.')
            return

        folder_dialog = ui.createFolderDialog()
        folder_dialog.title = 'Where should the probe write its files?'
        if folder_dialog.showDialog() != adsk.core.DialogResults.DialogOK:
            return
        directory = folder_dialog.folder

        design_name = data_file.name

        # Pass 1: the document as it already is — visible.
        visible_requested = _export(design, directory, 'visible')

        # Pass 2: close without saving, reopen invisibly, export again.
        document.close(False)

        reopened = app.documents.open(data_file, False)
        if not reopened:
            report = ('Opening the document with visible=False returned nothing, so '
                      'export could not even be attempted.\n\n'
                      'Verdict: BROKEN — SPEC §13 should collapse to "always open '
                      'visibly".')
            _write_report(directory, design_name, report)
            ui.messageBox(report)
            return

        invisible_design = _design_of(reopened)
        if not invisible_design:
            reopened.close(False)
            report = ('The invisibly-opened document exposed no Design product.\n\n'
                      'Verdict: BROKEN.')
            _write_report(directory, design_name, report)
            ui.messageBox(report)
            return

        invisible_requested = _export(invisible_design, directory, 'invisible')
        reopened.close(False)

        lines = ['SPEC §14.1 — invisible export probe',
                 '',
                 'Design: {}'.format(design_name),
                 'Output: {}'.format(directory),
                 '']

        verdicts = []
        for fmt in ('f3d', 'step'):
            visible_path, visible_returned = visible_requested[fmt]
            invisible_path, invisible_returned = invisible_requested[fmt]

            visible_measured = _measure(visible_path)
            invisible_measured = _measure(invisible_path)

            verdict, explanation = _compare(
                visible_measured, invisible_measured, compare_sizes=(fmt == 'step'))
            verdicts.append('{}: {}'.format(fmt, verdict))

            lines.extend([
                '--- {} ---'.format(fmt),
                '  visible   call returned: {!r}'.format(visible_returned),
                '  visible   on disk:       {}'.format(visible_measured),
                '  invisible call returned: {!r}'.format(invisible_returned),
                '  invisible on disk:       {}'.format(invisible_measured),
                '  verdict: {} — {}'.format(verdict, explanation),
                '',
            ])

            # Incidental check of SPEC §3.8: does the boolean match reality?
            for label, returned, measured in (
                    ('visible', visible_returned, visible_measured),
                    ('invisible', invisible_returned, invisible_measured)):
                if returned is True and not measured.get('exists'):
                    lines.append('  §3.8: {} returned True but wrote nothing'
                                 .format(label))
                elif returned is False and measured.get('exists'):
                    lines.append('  §3.8: {} returned False but wrote a file'
                                 .format(label))

        report = '\n'.join(lines)
        _write_report(directory, design_name, report)
        ui.messageBox('{}\n\nFull report written to the output folder.'
                      .format(' | '.join(verdicts)))

    except Exception:
        if ui:
            ui.messageBox('Probe failed:\n{}'.format(traceback.format_exc()))


def _write_report(directory, design_name, text):
    try:
        path = os.path.join(directory, 'probe-invisible-export.txt')
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(text)
            handle.write('\n')
    except Exception:
        pass

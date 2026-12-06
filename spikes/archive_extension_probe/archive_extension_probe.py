"""
SPEC §14.2 — does the Fusion Archive exporter append its own extension?

Requests exports under several paths and then lists what actually appeared on disk.
Also records each call's return value beside reality, which incidentally tests
SPEC §3.8 (the return value is reported to be wrong in both directions).

Nothing is closed, nothing is saved, nothing is modified. Safe to run on an open
design.
"""

import os
import traceback

import adsk.core
import adsk.fusion

# (format, requested filename). The no-extension and wrong-extension cases are the
# informative ones: SPEC §3.4 says the API cannot write a real .f3z, so asking for
# one tells us what it does with a name it cannot honour.
REQUESTS = (
    ('archive', 'probe-archive.f3d'),
    ('archive', 'probe-archive.f3z'),
    ('archive', 'probe-archive-noext'),
    ('step', 'probe-step.step'),
    ('step', 'probe-step.stp'),
    ('step', 'probe-step-noext'),
)


def run(context):
    ui = None
    try:
        app = adsk.core.Application.get()
        ui = app.userInterface

        document = app.activeDocument
        if not document:
            ui.messageBox('Open a design first.')
            return

        design = adsk.fusion.Design.cast(
            document.products.itemByProductType('DesignProductType'))
        if not design:
            ui.messageBox('The active document is not a Design.')
            return

        folder_dialog = ui.createFolderDialog()
        folder_dialog.title = 'Pick an EMPTY folder for the probe'
        if folder_dialog.showDialog() != adsk.core.DialogResults.DialogOK:
            return
        directory = folder_dialog.folder

        before = set(os.listdir(directory))
        if before:
            answer = ui.messageBox(
                'That folder is not empty. The probe identifies its output by '
                'comparing the folder before and after, so an empty folder gives a '
                'cleaner answer.\n\nCarry on anyway?',
                'Folder not empty',
                adsk.core.MessageBoxButtonTypes.YesNoButtonType)
            if answer != adsk.core.DialogResults.DialogYes:
                return

        export_manager = design.exportManager
        observations = []

        for fmt, filename in REQUESTS:
            requested = os.path.join(directory, filename)
            snapshot = set(os.listdir(directory))

            try:
                if fmt == 'archive':
                    options = export_manager.createFusionArchiveExportOptions(
                        requested)
                else:
                    options = export_manager.createSTEPExportOptions(requested)
                returned = export_manager.execute(options)
            except Exception as error:
                observations.append((filename, 'raised: {}'.format(error), []))
                continue

            appeared = sorted(set(os.listdir(directory)) - snapshot)
            observations.append((filename, repr(returned), appeared))

        lines = ['SPEC §14.2 — archive extension probe',
                 '',
                 'Design: {}'.format(document.name),
                 'Output: {}'.format(directory),
                 '',
                 '{:<28} {:<22} {}'.format('requested', 'call returned',
                                           'actually appeared'),
                 '-' * 78]

        honoured = []
        appended = []
        disagreements = []

        for filename, returned, appeared in observations:
            lines.append('{:<28} {:<22} {}'.format(
                filename, returned, ', '.join(appeared) or '(nothing)'))

            for name in appeared:
                if name == filename:
                    honoured.append(filename)
                elif name.startswith(filename):
                    appended.append((filename, name[len(filename):]))

            if returned == 'True' and not appeared:
                disagreements.append('{}: returned True, wrote nothing'
                                     .format(filename))
            elif returned == 'False' and appeared:
                disagreements.append('{}: returned False, wrote {}'
                                     .format(filename, ', '.join(appeared)))

        lines.append('')
        if appended and honoured:
            lines.extend([
                'VERDICT: each exporter appends its own extension CONDITIONALLY.',
                '',
                'A path already ending in an extension that exporter recognises is',
                'written verbatim. Anything else gets the exporter\'s default',
                'appended:',
            ])
            for requested, suffix in appended:
                lines.append('  {:<28} gained {}'.format(requested, suffix))
            lines.extend([
                '',
                'Consequence: ALWAYS pass the full intended path, including the',
                'extension. Passing a bare stem surrenders the choice of extension',
                'to the exporter\'s default -- which for STEP is .stp, not .step.',
                'Refuse a configured extension no exporter recognises, since it',
                'would be appended to rather than honoured.',
            ])
        elif appended:
            lines.extend([
                'VERDICT: the exporters appended in every case tested.',
                'Build output paths without an extension and let them add it.',
            ])
        else:
            lines.extend([
                'VERDICT: paths are taken literally; nothing was appended.',
            ])

        if disagreements:
            lines.extend(['', 'SPEC 3.8 -- call return value disagreed with reality:'])
            lines.extend('  - ' + item for item in disagreements)
        else:
            lines.extend(['', 'SPEC 3.8 -- no disagreement observed between the '
                              'return value and the filesystem in this run. That is '
                              'not a refutation; it is one sample.'])

        report = '\n'.join(lines)

        try:
            path = os.path.join(directory, 'probe-archive-extension.txt')
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(report)
                handle.write('\n')
        except Exception:
            pass

        ui.messageBox(report)

    except Exception:
        if ui:
            ui.messageBox('Probe failed:\n{}'.format(traceback.format_exc()))

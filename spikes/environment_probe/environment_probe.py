"""
SPEC §14.3 and §14.10 — what can the API see of this account and this Fusion?

§14.3: the API documents personal and team Hub types and is silent on enterprise
Hubs. This lists every Hub the API returns, with its type and project count.
Compare it with the Hubs at the top of Fusion's Data Panel: a Hub there but not
here is invisible to the exporter, and the dialog must say so.

§14.10: the unattended start uses ``Application.isStartupComplete`` when it exists
and otherwise waits for the Hub to become visible. This records whether it exists
on this Fusion, and what it says once Fusion is fully up.

Also records the readings the M7 instrumentation takes after every Design
(``currentUser``, ``isOffLine``), so an implausible one is caught here rather than
discovered in a tuning report.

Reads only. Opens nothing, closes nothing, saves nothing. The report deliberately
holds no user name or e-mail address, only whether someone is signed in, and only
the last six characters of each id, so it can be passed on as it is.
"""

import os
import traceback

import adsk.core


def _hub_type_names():
    names = {}
    for attribute in dir(adsk.core.HubTypes):
        if attribute.startswith('_'):
            continue
        value = getattr(adsk.core.HubTypes, attribute)
        if isinstance(value, int):
            names[value] = attribute
    return names


def _reading(read):
    try:
        return repr(read())
    except Exception as error:
        return 'raised: {}'.format(error)


def run(context):
    ui = None
    try:
        app = adsk.core.Application.get()
        ui = app.userInterface
        lines = ['SPEC 14.3 / 14.10 -- environment probe', '']

        lines.append('Fusion version:       {}'.format(_reading(lambda: app.version)))
        lines.append('isStartupComplete:    {}'.format(
            _reading(lambda: app.isStartupComplete)
            if hasattr(app, 'isStartupComplete') else 'ABSENT on this Fusion'))
        lines.append('signed in:            {}'.format(
            _reading(lambda: bool(app.currentUser))
            if hasattr(app, 'currentUser') else 'currentUser ABSENT'))
        lines.append('isOffLine:            {}'.format(
            _reading(lambda: app.isOffLine)
            if hasattr(app, 'isOffLine') else 'ABSENT'))
        lines.append('')

        type_names = _hub_type_names()
        lines.append('Hub types this API knows: {}'.format(
            ', '.join('{}={}'.format(v, k) for k, v in sorted(type_names.items()))
            or 'none listed'))
        lines.append('')
        lines.append('Hubs returned by app.data.dataHubs:')
        hubs = app.data.dataHubs
        for index in range(hubs.count):
            hub = hubs.item(index)
            try:
                hub_type = hub.hubType
                type_text = '{} ({})'.format(type_names.get(hub_type, '?'), hub_type)
            except Exception as error:
                type_text = 'raised: {}'.format(error)
            try:
                projects = str(hub.dataProjects.count)
            except Exception as error:
                projects = 'raised: {}'.format(error)
            lines.append('  {:<40} type {:<28} projects {:<6} id ...{}'.format(
                hub.name[:40], type_text, projects, hub.id[-6:]))
        lines.append('')
        lines.append('Now compare with the Hubs listed at the top of the Data Panel.')
        lines.append('Any Hub there but missing above is invisible to the exporter')
        lines.append('(answers SPEC 14.3). Note which, and what kind of Hub it is.')

        folder_dialog = ui.createFolderDialog()
        folder_dialog.title = 'Pick a folder for the probe report'
        report = '\n'.join(lines) + '\n'
        if folder_dialog.showDialog() == adsk.core.DialogResults.DialogOK:
            path = os.path.join(folder_dialog.folder, 'probe-environment.txt')
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(report)
            report += '\nWritten to {}'.format(path)
        ui.messageBox(report, 'Environment probe')
    except Exception:
        if ui:
            ui.messageBox('Probe failed:\n{}'.format(traceback.format_exc()))

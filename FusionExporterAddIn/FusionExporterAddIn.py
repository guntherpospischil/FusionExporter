"""Fusion Exporter add-in (PLAN.md M5): a button, a dialog, and a deferred run.

The button sits in the Utilities tab's Add-Ins panel. It opens a dialog that edits
the configuration file (SPEC.md section 5): the Hub and Fusion Project lists come
live from Fusion, and the Export Target is chosen with Fusion's folder picker, so
nothing is typed but a choice.

Two platform constraints shape the code:

* Documents cannot be closed inside a command's event handlers (SPEC.md section
  3.9, 4.2), and every export closes one. So the dialog's OK handler only saves
  the configuration and fires a custom event. The export runs in that event's
  handler, after the command has finished.
* Fusion holds event handlers weakly. Every handler is kept in ``_handlers`` for
  the add-in's lifetime, or it would be collected and silently never fire.

Loading at start-up creates the button, and does one more thing only if the
supervisor asked for it: when a fresh run request is waiting, it starts one chunk
of the configured export, unattended (fusion_exporter.fusion.unattended). An
ordinary start-up finds no request and starts nothing -- even if an interactive run
was left in progress (SPEC.md section 10.2).

Everything that can be tested outside Fusion lives elsewhere: validation in
fusion_exporter.core.config, the run in fusion_exporter.fusion.runner, the
progress dialog in fusion_exporter.fusion.progress. This file is wiring.

Install: Utilities -> Scripts and Add-Ins -> Add-Ins -> + -> Add-in from folder,
and pick this folder. Keep it inside the repository: it finds the fusion_exporter
package one directory up.
"""

import os
import sys
import traceback

import adsk.core

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

COMMAND_ID = 'FusionExporter_Export'
COMMAND_NAME = 'Fusion Exporter'
COMMAND_TOOLTIP = ('Export Fusion Projects to a local folder as Fusion Archives '
                   'and STEP files.')
START_EVENT_ID = 'FusionExporter_StartRun'
UNATTENDED_EVENT_ID = 'FusionExporter_Unattended'
WORKSPACE_ID = 'FusionSolidEnvironment'
PANEL_ID = 'SolidScriptsAddinsPanel'
TITLE = 'Fusion Exporter'

_app = None
_ui = None
_handlers = []   # Fusion holds handlers weakly: keep every one alive here
_dialog_handlers = []  # the open dialog's own handlers, released when it closes
_pending = {}    # the configuration the deferred run will use
_dialog = {}     # what the open dialog is showing: hubs, projects, target


# -- add-in lifetime ---------------------------------------------------------------

def run(context):
    global _app, _ui
    try:
        _app = adsk.core.Application.get()
        _ui = _app.userInterface
        _drop_cached_modules()

        definition = _ui.commandDefinitions.itemById(COMMAND_ID)
        if definition is None:
            definition = _ui.commandDefinitions.addButtonDefinition(
                COMMAND_ID, COMMAND_NAME, COMMAND_TOOLTIP, '')
        created = _CommandCreated()
        definition.commandCreated.add(created)
        _handlers.append(created)

        panel = _panel()
        if panel is not None and panel.controls.itemById(COMMAND_ID) is None:
            panel.controls.addCommand(definition)

        start_event = _app.registerCustomEvent(START_EVENT_ID)
        started = _StartRun()
        start_event.add(started)
        _handlers.append(started)

        # Supervised start-up. Deferred through a custom event, like the dialog's
        # run, so it begins once Fusion is idle rather than inside start-up.
        from fusion_exporter.core import handshake
        unattended_event = _app.registerCustomEvent(UNATTENDED_EVENT_ID)
        unattended = _StartUnattended()
        unattended_event.add(unattended)
        _handlers.append(unattended)
        if os.path.isfile(handshake.request_path()):
            _app.fireCustomEvent(UNATTENDED_EVENT_ID, '')
    except Exception:
        _fail('starting the add-in')


def stop(context):
    try:
        panel = _panel()
        control = panel.controls.itemById(COMMAND_ID) if panel else None
        if control:
            control.deleteMe()
        definition = _ui.commandDefinitions.itemById(COMMAND_ID)
        if definition:
            definition.deleteMe()
        _app.unregisterCustomEvent(START_EVENT_ID)
        _app.unregisterCustomEvent(UNATTENDED_EVENT_ID)
    except Exception:
        _fail('stopping the add-in')
    finally:
        _handlers.clear()
        _dialog_handlers.clear()


def _panel():
    workspace = _ui.workspaces.itemById(WORKSPACE_ID)
    return workspace.toolbarPanels.itemById(PANEL_ID) if workspace else None


def _drop_cached_modules():
    """Fusion keeps imported modules for the session; dropping ours makes a
    reloaded add-in pick up edited code. Never touches adsk or the stdlib."""
    for name in [n for n in sys.modules if n.split('.')[0] == 'fusion_exporter']:
        del sys.modules[name]


def _set_button_enabled(enabled):
    """Grey the button out while a run is going. The runner refuses a second run
    anyway; this stops anyone being offered one."""
    try:
        definition = _ui.commandDefinitions.itemById(COMMAND_ID)
        if definition:
            definition.controlDefinition.isEnabled = enabled
    except Exception:
        pass


def _export_running():
    from fusion_exporter.fusion import runner
    return runner.is_running()


def _fail(doing):
    if _ui:
        _ui.messageBox('{} failed while {}:\n\n{}'.format(
            TITLE, doing, traceback.format_exc()))


# -- reading the dialog --------------------------------------------------------------

def _find(inputs, input_id):
    """An input by id, searching inside groups too."""
    found = inputs.itemById(input_id)
    if found:
        return found
    for index in range(inputs.count):
        children = getattr(inputs.item(index), 'children', None)
        if children is not None:
            found = _find(children, input_id)
            if found:
                return found
    return None


def _checked(inputs, input_id):
    found = _find(inputs, input_id)
    return bool(found.value) if found else False


def _config_from_inputs(inputs):
    """The RunConfig the dialog currently describes. Settings the dialog does not
    show -- chunk size, timeouts -- are kept from the saved file."""
    from fusion_exporter.core.config import ProjectRef

    saved = _dialog['saved']
    hubs = _dialog.get('hubs', [])
    hub_input = _find(inputs, 'hub')
    hub = None
    if hubs and hub_input and hub_input.selectedItem:
        hub = hubs[hub_input.selectedItem.index]

    projects = []
    group = _find(inputs, 'projects')
    if group is not None:
        for index in range(group.children.count):
            child = group.children.item(index)
            if child.id.startswith('project_') and child.value:
                project = _dialog['projects'][int(child.id.split('_', 1)[1])]
                projects.append(ProjectRef(project.id, project.name))

    extension = _find(inputs, 'step_extension')
    return saved.replace(
        export_target=_dialog.get('target') or '',
        hub_id=hub.id if hub else '',
        hub_name=hub.name if hub else '',
        projects=tuple(projects),
        force_visibility=_checked(inputs, 'force_visibility'),
        step_want_temp_ids=_checked(inputs, 'want_temp_ids'),
        step_extension=(extension.selectedItem.name
                        if extension and extension.selectedItem else '.step'),
        full_reexport=_checked(inputs, 'full_reexport'),
        open_visibly=_checked(inputs, 'open_visibly'),
        show_progress_dialog=_checked(inputs, 'show_progress'),
    )


def _fill_projects(inputs, hub_index, checked_ids):
    """Replace the project checkboxes with the chosen Hub's projects."""
    from fusion_exporter.fusion import traversal

    group = _find(inputs, 'projects')
    children = group.children
    for index in range(children.count - 1, -1, -1):
        children.item(index).deleteMe()
    hubs = _dialog.get('hubs', [])
    projects = traversal.list_projects(hubs[hub_index]) if hubs else []
    _dialog['projects'] = projects
    for index, project in enumerate(projects):
        children.addBoolValueInput('project_{}'.format(index), project.name, True,
                                   '', project.id in checked_ids)


# -- the dialog ----------------------------------------------------------------------

class _CommandCreated(adsk.core.CommandCreatedEventHandler):

    def notify(self, args):
        try:
            from fusion_exporter.core import config as config_store
            from fusion_exporter.fusion import traversal

            if _export_running():
                _ui.messageBox('An export is already running. Wait for it to '
                               'finish before starting another.', TITLE)
                return

            saved = config_store.RunConfig()
            try:
                saved = config_store.load(config_store.default_path())
            except config_store.ConfigError as error:
                _ui.messageBox(
                    'Your saved settings could not be read and are shown empty:\n\n'
                    '{}\n\nPressing Export will replace them.'.format(
                        '\n'.join(error.problems)), TITLE)

            hubs = traversal.list_hubs(_app)
            _dialog.clear()
            _dialog.update(hubs=hubs, projects=[], target=saved.export_target,
                           saved=saved)

            command = args.command
            command.okButtonText = 'Export'
            inputs = command.commandInputs

            inputs.addTextBoxCommandInput(
                'target', 'Export Target', saved.export_target or '(not chosen yet)',
                1, True)
            inputs.addBoolValueInput('browse', 'Choose folder...', False, '', False)

            hub_input = inputs.addDropDownCommandInput(
                'hub', 'Hub', adsk.core.DropDownStyles.TextListDropDownStyle)
            selected_hub = next((i for i, h in enumerate(hubs)
                                 if h.id == saved.hub_id), 0)
            for index, hub in enumerate(hubs):
                hub_input.listItems.add(hub.name, index == selected_hub, '')

            inputs.addBoolValueInput('select_all', 'Select all projects', True, '',
                                     False)
            inputs.addGroupCommandInput('projects', 'Fusion Projects')
            if hubs:
                _fill_projects(inputs, selected_hub,
                               {p.id for p in saved.projects})

            options = inputs.addGroupCommandInput('options', 'Options').children
            options.addBoolValueInput(
                'force_visibility', 'Include hidden components in STEP', True, '',
                saved.force_visibility)
            options.addBoolValueInput(
                'want_temp_ids', 'Embed Fusion face and edge ids in STEP', True, '',
                saved.step_want_temp_ids)
            extension = options.addDropDownCommandInput(
                'step_extension', 'STEP extension',
                adsk.core.DropDownStyles.TextListDropDownStyle)
            for value in ('.step', '.stp'):
                extension.listItems.add(value, value == saved.step_extension, '')
            options.addBoolValueInput(
                'full_reexport', 'Re-export everything (this run only)', True, '',
                False)
            options.addBoolValueInput(
                'open_visibly', 'Open documents visibly (slower)', True, '',
                saved.open_visibly)
            options.addBoolValueInput(
                'show_progress', 'Show progress', True, '', saved.show_progress_dialog)

            _dialog_handlers.clear()
            for event, handler in (
                    (command.inputChanged, _InputChanged()),
                    (command.validateInputs, _ValidateInputs()),
                    (command.execute, _Execute()),
                    (command.destroy, _Destroy())):
                event.add(handler)
                _dialog_handlers.append(handler)
        except Exception:
            _fail('opening the dialog')


class _InputChanged(adsk.core.InputChangedEventHandler):

    def notify(self, args):
        try:
            changed = args.input
            inputs = args.inputs
            if changed.id == 'browse' and changed.value:
                changed.value = False
                picker = _ui.createFolderDialog()
                picker.title = 'Export Target'
                if _dialog.get('target'):
                    picker.initialDirectory = _dialog['target']
                if picker.showDialog() == adsk.core.DialogResults.DialogOK:
                    _dialog['target'] = picker.folder
                    _find(inputs, 'target').text = picker.folder
            elif changed.id == 'hub':
                _fill_projects(inputs, changed.selectedItem.index, set())
                _find(inputs, 'select_all').value = False
            elif changed.id == 'select_all':
                group = _find(inputs, 'projects')
                for index in range(group.children.count):
                    group.children.item(index).value = changed.value
        except Exception:
            _fail('updating the dialog')


class _ValidateInputs(adsk.core.ValidateInputsEventHandler):
    """Export stays disabled until the dialog describes a valid run."""

    def notify(self, args):
        try:
            args.areInputsValid = not _config_from_inputs(args.inputs).problems()
        except Exception:
            args.areInputsValid = False


class _Execute(adsk.core.CommandEventHandler):
    """Saves the configuration and defers the run. Nothing is exported here:
    documents cannot be closed inside a command's handlers (SPEC.md 4.2)."""

    def notify(self, args):
        try:
            from fusion_exporter.core import config as config_store

            config = _config_from_inputs(args.command.commandInputs).validated()
            # "Re-export everything" is for this run only, so it is never saved:
            # left in the file by a run that failed before recording it, it would
            # make the next supervised run re-export everything unasked.
            config_store.save(config_store.default_path(),
                              config.replace(full_reexport=False))
            _pending['config'] = config
            _app.fireCustomEvent(START_EVENT_ID, '')
        except Exception:
            _fail('starting the export')


class _Destroy(adsk.core.CommandEventHandler):
    """The dialog has closed. Its handlers are not released here -- Fusion is
    still inside one of them -- but the next dialog's creation replaces them, so
    they do not accumulate over a session."""

    def notify(self, args):
        _dialog.pop('projects', None)


# -- the run ---------------------------------------------------------------------------

class _StartRun(adsk.core.CustomEventHandler):

    def notify(self, args):
        config = _pending.pop('config', None)
        if config is None:
            return
        if _export_running():
            _ui.messageBox('An export is already running. Wait for it to finish '
                           'before starting another.', TITLE)
            return
        _set_button_enabled(False)
        try:
            _run_export(config)
        finally:
            _set_button_enabled(True)


class _StartUnattended(adsk.core.CustomEventHandler):
    """Runs one supervised chunk. Never shows UI: in an unattended run a modal
    dialog is a stall, so failures are reported through the status file only."""

    def notify(self, args):
        if _export_running():
            return  # the supervisor's start-up timeout notices, and says why
        _set_button_enabled(False)
        try:
            from fusion_exporter.fusion import unattended
            unattended.start(_app)
        except Exception:
            pass  # the supervisor's watchdog notices the silence
        finally:
            _set_button_enabled(True)


def _run_export(config):
    from fusion_exporter.core import config as config_store
    from fusion_exporter.core import files
    from fusion_exporter.core.outcomes import Outcome
    from fusion_exporter.core.paths import OutputLayout
    from fusion_exporter.fusion import runner
    from fusion_exporter.fusion.progress import DialogProgress

    progress = (DialogProgress(_ui.createProgressDialog())
                if config.show_progress_dialog else None)
    lines = []

    def started():
        # Once the manifest has recorded a full re-export request, clear it, so
        # a later run -- or a supervised restart -- does not start over.
        if config.full_reexport:
            try:
                config_store.consume_full_reexport(config_store.default_path())
            except Exception:
                lines.append('could not clear the full re-export request: '
                             + traceback.format_exc())

    try:
        results, summary = runner.run(
            _app, config, log=lines.append,
            progress=progress.update if progress else None,
            should_cancel=progress.cancelled if progress else None,
            on_started=started)
    except Exception as error:
        lines.append(traceback.format_exc())
        if progress:
            progress.close()
        _write_log(config, lines, files, OutputLayout)
        _ui.messageBox('The export could not run:\n\n{}'.format(error), TITLE)
        return

    if progress:
        progress.close()
    _write_log(config, lines, files, OutputLayout)

    failed = sum(1 for r in results if r.outcome is Outcome.FAILED)
    warned = sum(1 for r in results if r.outcome is Outcome.EXPORTED_WITH_WARNING)
    parts = []
    if summary.get('stopped'):
        parts.append('STOPPED EARLY: {}\nRun it again to continue where it '
                     'stopped.\n'.format(summary['stopped']))
    if summary.get('downloads_stopped'):
        parts.append('Downloads stopped: {}\n'.format(summary['downloads_stopped']))
    parts.append('Exported now: {} Designs\nUnchanged: {}\nWith warnings: {}\n'
                 'Failed: {}\nOrphaned files: {}'.format(
                     summary.get('exported', 0), summary.get('unchanged', 0),
                     warned, failed, summary.get('orphans', 0)))
    report_path = summary.get('report')
    if report_path and hasattr(os, 'startfile'):
        answer = _ui.messageBox(
            '\n'.join(parts) + '\n\nOpen the Run Report?', TITLE,
            adsk.core.MessageBoxButtonTypes.YesNoButtonType,
            adsk.core.MessageBoxIconTypes.InformationIconType)
        if answer == adsk.core.DialogResults.DialogYes:
            os.startfile(report_path)
    else:
        _ui.messageBox('\n'.join(parts), TITLE)


def _write_log(config, lines, files, OutputLayout):
    """The run's log beside its report. Best effort: the report is the record."""
    try:
        path = os.path.join(OutputLayout(config.export_target).metadata_dir(),
                            'last-run-log.txt')
        files.write_text_atomically(path, '\n'.join(lines) + '\n')
    except Exception:
        pass

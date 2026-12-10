"""Toolbar launcher for the sibling FusionProjectExporter script."""

import importlib.util
import os
import traceback

import adsk.core


COMMAND_ID = 'FusionProjectExporterToolbarButton'
EVENT_ID = 'FusionProjectExporterToolbarLaunch'
PANEL_ID = 'FusionProjectExporterPanel'
WORKSPACE_ID = 'FusionSolidEnvironment'
# Fusion's id for the UTILITIES tab. Its displayed name is translated in
# non-English installs, so the tab has to be found by id.
UTILITIES_TAB_ID = 'ToolsTab'
_handlers = []
_pending_choices = None
_queued_choices = None
_export_running = False
_exporter = None


class ButtonCreated(adsk.core.CommandCreatedEventHandler):
    def notify(self, args):
        inputs = args.command.commandInputs
        scope = inputs.addDropDownCommandInput(
            'scope', 'Files', adsk.core.DropDownStyles.TextListDropDownStyle)
        for index, label in enumerate((
                'Choose a project folder', 'All files in current project',
                'Selected files', 'All projects in active hub')):
            scope.listItems.add(label, index == 0, '')
        fmt = inputs.addDropDownCommandInput(
            'format', 'Design format', adsk.core.DropDownStyles.TextListDropDownStyle)
        for index, label in enumerate(_exporter.DESIGN_FORMATS):
            fmt.listItems.add(label, index == 0, '')
        handler = ButtonExecuted()
        args.command.execute.add(handler)
        _handlers.append(handler)
        handler = ButtonDestroyed()
        args.command.destroy.add(handler)
        _handlers.append(handler)


class ButtonExecuted(adsk.core.CommandEventHandler):
    def notify(self, args):
        global _pending_choices
        if _export_running or _queued_choices is not None:
            return
        inputs = args.command.commandInputs
        _pending_choices = {
            'scope': inputs.itemById('scope').selectedItem.name,
            'format': inputs.itemById('format').selectedItem.name,
        }


class ButtonDestroyed(adsk.core.CommandEventHandler):
    def notify(self, args):
        global _pending_choices, _queued_choices
        if _pending_choices is not None and _queued_choices is None:
            _queued_choices = _pending_choices
            _pending_choices = None
            # Fusion handles this queued event after the dialog command ends.
            adsk.core.Application.get().fireCustomEvent(EVENT_ID)
        else:
            _pending_choices = None


class LaunchExporter(adsk.core.CustomEventHandler):
    def notify(self, args):
        global _queued_choices, _export_running
        if _queued_choices is None or _export_running:
            return
        choices = _queued_choices
        _queued_choices = None
        _export_running = True
        app = adsk.core.Application.get()
        # isEnabled lives on the command definition's ControlDefinition; a
        # CommandControl has no such property.
        definition = app.userInterface.commandDefinitions.itemById(COMMAND_ID)
        button = definition.controlDefinition if definition else None
        try:
            if button:
                button.isEnabled = False
            _exporter.run({}, choices)
        except Exception:
            app.userInterface.messageBox('Could not launch exporter:\n' + traceback.format_exc())
        finally:
            try:
                if button and button.isValid:
                    button.isEnabled = True
            finally:
                _export_running = False


def find_exporter():
    here = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join('FusionProjectExporter', 'FusionProjectExporter.py')
    candidates = [os.path.abspath(candidate) for candidate in (
        # Release layout: both folders next to each other.
        os.path.join(here, '..', script),
        # Fusion's own layout: .../API/AddIns/<add-in> and .../API/Scripts/<script>.
        os.path.join(here, '..', '..', 'Scripts', script),
    )]
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    raise RuntimeError(
        'FusionProjectExporter.py was not found. Keep the FusionProjectExporter '
        'folder next to FusionProjectExporterToolbar.\nLooked in:\n' + '\n'.join(candidates))


def run(context):
    global _exporter
    app = adsk.core.Application.get()
    ui = app.userInterface
    try:
        spec = importlib.util.spec_from_file_location(
            'fusion_project_exporter_core', find_exporter())
        _exporter = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_exporter)
        try:
            # A previous run that did not stop cleanly leaves the event
            # registered, and registering the same id twice fails.
            app.unregisterCustomEvent(EVENT_ID)
        except Exception:
            pass
        event = app.registerCustomEvent(EVENT_ID)
        if not event:
            raise RuntimeError('Could not register export launch event')
        handler = LaunchExporter()
        event.add(handler)
        _handlers.append(handler)

        definition = ui.commandDefinitions.itemById(COMMAND_ID)
        if definition:
            definition.deleteMe()
        definition = ui.commandDefinitions.addButtonDefinition(
            COMMAND_ID, 'Export Project', 'Export Fusion project files locally',
            os.path.join(os.path.dirname(__file__), 'Resources', 'ExportProject'))
        handler = ButtonCreated()
        definition.commandCreated.add(handler)
        _handlers.append(handler)

        workspace = ui.workspaces.itemById(WORKSPACE_ID)
        if not workspace:
            raise RuntimeError('Fusion Design workspace was not found')
        utilities_tab = workspace.toolbarTabs.itemById(UTILITIES_TAB_ID)
        if not utilities_tab:
            for tab in workspace.toolbarTabs:
                if tab.name.strip().upper() == 'UTILITIES':
                    utilities_tab = tab
                    break
        if not utilities_tab:
            raise RuntimeError('Fusion Utilities tab was not found')
        panel = ui.allToolbarPanels.itemById(PANEL_ID)
        if not panel:
            panel = utilities_tab.toolbarPanels.add(PANEL_ID, 'EXPORT')
        if not panel:
            raise RuntimeError('Could not add Export panel to Utilities tab')
        control = panel.controls.itemById(COMMAND_ID)
        if control:
            control.deleteMe()  # Left over from a run that did not stop cleanly.
        control = panel.controls.addCommand(definition)
        control.isPromotedByDefault = True
        control.isPromoted = True
    except Exception:
        ui.messageBox('Could not install exporter button:\n' + traceback.format_exc())


def stop(context):
    app = adsk.core.Application.get()
    ui = app.userInterface
    try:
        panel = ui.allToolbarPanels.itemById(PANEL_ID)
        if panel:
            control = panel.controls.itemById(COMMAND_ID)
            if control:
                control.deleteMe()
            panel.deleteMe()
        definition = ui.commandDefinitions.itemById(COMMAND_ID)
        if definition:
            definition.deleteMe()
    finally:
        # Always release the event and handlers, even if the UI cleanup failed.
        app.unregisterCustomEvent(EVENT_ID)
        _handlers.clear()

"""Export all designs in the current Fusion project, or selected cloud files."""

import os
import json
import re
import traceback
import time
import uuid

import adsk.core
import adsk.fusion


_dialog_handlers = []

DESIGN_FORMATS = {
    'Fusion archive (.f3d/.f3z)': ('archive', '.f3d'),
    '3MF (.3mf)': ('3mf', '.3mf'),
    'IGES (.iges)': ('iges', '.iges'),
    'OBJ (.obj)': ('obj', '.obj'),
    'SAT (.sat)': ('sat', '.sat'),
    'SMT (.smt)': ('smt', '.smt'),
    'STEP (.step)': ('step', '.step'),
    'STL (.stl)': ('stl', '.stl'),
    'USD (.usd)': ('usd', '.usd'),
}


class _DialogCreated(adsk.core.CommandCreatedEventHandler):
    def __init__(self, result):
        super().__init__()
        self.result = result

    def notify(self, args):
        command = args.command
        inputs = command.commandInputs
        scope = inputs.addDropDownCommandInput(
            'scope', 'Files', adsk.core.DropDownStyles.TextListDropDownStyle)
        scope.listItems.add('Choose a project folder', True, '')
        scope.listItems.add('All files in current project', False, '')
        scope.listItems.add('Selected files', False, '')
        scope.listItems.add('All projects in active hub', False, '')
        fmt = inputs.addDropDownCommandInput(
            'format', 'Design format', adsk.core.DropDownStyles.TextListDropDownStyle)
        for index, label in enumerate(DESIGN_FORMATS):
            fmt.listItems.add(label, index == 0, '')
        handler = _DialogExecute(self.result)
        command.execute.add(handler)
        _dialog_handlers.append(handler)
        handler = _DialogDestroy(self.result)
        command.destroy.add(handler)
        _dialog_handlers.append(handler)


class _DialogExecute(adsk.core.CommandEventHandler):
    def __init__(self, result):
        super().__init__()
        self.result = result

    def notify(self, args):
        inputs = args.command.commandInputs
        self.result['scope'] = inputs.itemById('scope').selectedItem.name
        self.result['format'] = inputs.itemById('format').selectedItem.name


class _DialogDestroy(adsk.core.CommandEventHandler):
    def __init__(self, result):
        super().__init__()
        self.result = result

    def notify(self, args):
        self.result['done'] = True


def choose_options(ui):
    result = {'done': False}
    command_id = 'FusionProjectExporterOptions_' + uuid.uuid4().hex
    definition = ui.commandDefinitions.addButtonDefinition(
        command_id, 'Export Fusion project', 'Choose files and export format')
    handler = _DialogCreated(result)
    definition.commandCreated.add(handler)
    _dialog_handlers.append(handler)
    try:
        definition.execute()
        while not result['done']:
            adsk.doEvents()
            time.sleep(0.01)
    finally:
        try:
            if definition.isValid:
                definition.deleteMe()
        except RuntimeError:
            # Fusion can release the definition itself when Cancel ends the command.
            pass
        _dialog_handlers.clear()
    return result if 'scope' in result else None


# Fusion may write a different extension than the one requested, for example
# .f3z instead of .f3d when a design has external references.
ALTERNATE_SUFFIXES = {
    'archive': ('.f3z',),
    'usd': ('.usdz', '.usda', '.usdc'),
}

_RESERVED_NAMES = {'CON', 'PRN', 'AUX', 'NUL'} | {
    prefix + str(number) for prefix in ('COM', 'LPT') for number in range(1, 10)}


def safe_name(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name or '').strip(' .') or 'Untitled'
    # Windows refuses device names such as CON or NUL, with or without an extension.
    if name.split('.')[0].strip().upper() in _RESERVED_NAMES:
        name = '_' + name
    return name


def unique_stem(directory, name, suffix, export_format=None):
    stem = safe_name(name)
    candidate = stem
    index = 2
    extensions = (suffix,) + ALTERNATE_SUFFIXES.get(export_format, ())
    while any(os.path.exists(os.path.join(directory, candidate + ext))
              for ext in extensions):
        candidate = '{} ({})'.format(stem, index)
        index += 1
    return candidate


# Extensions that name the same file type. Used to tell whether a cloud file's
# name already carries the extension Fusion reports for it.
_SAME_TYPE = (
    {'step', 'stp'}, {'iges', 'igs'}, {'jpeg', 'jpg'}, {'tiff', 'tif'}, {'html', 'htm'},
)


def download_filename(name, extension):
    """Return the local filename for a cloud file downloaded in its own format."""
    filename = safe_name(name)
    extension = (extension or '').lower().lstrip('.')
    if not extension:
        return filename
    current = os.path.splitext(filename)[1].lower().lstrip('.')
    if current == extension:
        return filename
    # DataFile.fileExtension can be cut to three characters: a file named
    # "part.step" reports "ste". Appending that gave "part.step.ste", so a name
    # that already ends in the longer form of the extension is left alone.
    if current and len(extension) >= 3 and current.startswith(extension):
        return filename
    if any(current in group and extension in group for group in _SAME_TYPE):
        return filename
    return filename + '.' + extension


def written_path(path, export_format):
    """Return the file Fusion actually wrote for ``path``, or None."""
    if os.path.isfile(path):
        return path
    stem = os.path.splitext(path)[0]
    for suffix in ALTERNATE_SUFFIXES.get(export_format, ()):
        if os.path.isfile(stem + suffix):
            return stem + suffix
    return None


def walk(folder, parts=(), should_stop=None, errors=None):
    """Yield (data_file, local_path_parts) for a cloud folder and its subfolders.

    A folder or file that Fusion cannot read is recorded in ``errors`` (when
    given) and skipped, so one inaccessible item does not end the whole export.
    """
    def stopped():
        if not should_stop:
            return False
        adsk.doEvents()
        return should_stop()

    def record(what, exc):
        if errors is None:
            raise exc
        errors.append('{}: could not read {} ({})'.format('/'.join(parts) or '/', what, exc))

    if stopped():
        return
    try:
        # Each access of dataFiles/dataFolders asks Fusion for a new collection,
        # so fetch them once per folder instead of once per item.
        files = folder.dataFiles
        file_count = files.count
        folders = folder.dataFolders
        folder_count = folders.count
    except Exception as exc:
        record('folder', exc)
        return
    for i in range(file_count):
        if stopped():
            return
        try:
            data_file = files.item(i)
        except Exception as exc:
            record('file #{}'.format(i + 1), exc)
            continue
        if data_file:
            yield data_file, parts
    for i in range(folder_count):
        if stopped():
            return
        try:
            child = folders.item(i)
            child_parts = parts + (safe_name(child.name),)
        except Exception as exc:
            record('subfolder #{}'.format(i + 1), exc)
            continue
        yield from walk(child, child_parts, should_stop, errors)


def folder_parts(folder):
    parts = []
    while folder and not folder.isRoot:
        parts.insert(0, safe_name(folder.name))
        folder = folder.parentFolder
    return tuple(parts)


def data_file_of(document):
    """Return the DataFile of an open document, or None if it was never saved."""
    try:
        # Document.dataFile raises for documents that only exist locally, such
        # as the "Untitled" design Fusion opens at startup.
        return document.dataFile if document and document.isSaved else None
    except Exception:
        return None


def find_open_document(app, file_id):
    documents = app.documents
    for i in range(documents.count):
        existing = documents.item(i)
        existing_file = data_file_of(existing)
        if existing_file and existing_file.id == file_id:
            return existing
    return None


def project_for(app):
    if app.data.activeProject:
        return app.data.activeProject
    data_file = data_file_of(app.activeDocument)
    if data_file:
        return data_file.parentProject
    folder = app.data.activeFolder
    return folder.parentProject if folder else None


def load_manifest(manifest_path):
    try:
        with open(manifest_path, 'r', encoding='utf-8') as manifest_file:
            manifest = json.load(manifest_file)
    except (OSError, ValueError):
        return {}
    return manifest if isinstance(manifest, dict) else {}


def save_manifest(manifest_path, manifest):
    # Write to a temporary file first so an interrupted save cannot leave a
    # truncated manifest behind.
    temporary = manifest_path + '.tmp'
    with open(temporary, 'w', encoding='utf-8') as manifest_file:
        json.dump(manifest, manifest_file, indent=2)
    os.replace(temporary, manifest_path)


def export_file(app, data_file, parts, root, export_format, suffix, manifest, results):
    """Export or download one cloud file. Raises if the file cannot be processed."""
    name = data_file.name
    extension = (data_file.fileExtension or '').lower().lstrip('.')
    target_dir = os.path.join(root, *parts)
    os.makedirs(target_dir, exist_ok=True)
    file_id = data_file.id
    version = data_file.versionId
    manifest_key = file_id + ':' + export_format
    previous = manifest.get(manifest_key)
    if not isinstance(previous, dict):
        previous = {}
    previous_path = os.path.join(root, previous.get('path') or '')
    open_document = find_open_document(app, file_id)
    modified = bool(open_document and open_document.isModified)
    if (previous.get('version') == version and previous.get('path')
            and os.path.isfile(previous_path) and not modified):
        results['unchanged'].append(name)
        return

    if extension not in ('f3d', 'f3z'):
        filename = download_filename(name, extension)
        stem, ext = os.path.splitext(filename)
        path = os.path.join(target_dir, filename)
        index = 2
        while os.path.exists(path):
            path = os.path.join(target_dir, '{} ({}){}'.format(stem, index, ext))
            index += 1
        if not data_file.download(path, None):
            raise RuntimeError('Fusion reported download failure')
        results['exported'].append(name)
        if os.path.isfile(path):
            manifest[manifest_key] = {'version': version,
                                      'path': os.path.relpath(path, root)}
        return

    # Reuse an open document so unsaved user edits are never discarded.
    document = open_document
    opened_here = document is None
    try:
        if opened_here:
            document = app.documents.open(data_file, False)
            if not document:
                raise RuntimeError('Fusion could not open the design')
        fusion_document = adsk.fusion.FusionDocument.cast(document)
        if not fusion_document or not fusion_document.design:
            results['skipped'].append(name + ' (not a design)')
            return
        design = fusion_document.design
        manager = design.exportManager
        # Drop an extension the design name already carries, so a design called
        # "part.step" exported as STEP becomes "part.step", not "part.step.step".
        own_suffixes = ('.f3d', '.f3z', suffix) + ALTERNATE_SUFFIXES.get(export_format, ())
        archive_name = os.path.splitext(name)[0] if name.lower().endswith(own_suffixes) else name
        path = os.path.join(
            target_dir, unique_stem(target_dir, archive_name, suffix, export_format) + suffix)
        if export_format == 'archive':
            options = manager.createFusionArchiveExportOptions(path)
        elif export_format == '3mf':
            options = manager.createC3MFExportOptions(design.rootComponent, path)
        elif export_format == 'obj':
            options = manager.createOBJExportOptions(design.rootComponent, path)
        elif export_format == 'stl':
            options = manager.createSTLExportOptions(design.rootComponent, path)
        else:
            method = {
                'iges': manager.createIGESExportOptions,
                'sat': manager.createSATExportOptions,
                'smt': manager.createSMTExportOptions,
                'step': manager.createSTEPExportOptions,
                'usd': manager.createUSDExportOptions,
            }[export_format]
            options = method(path)
        if not options:
            raise RuntimeError('Fusion could not create export options for ' + export_format)
        if not manager.execute(options):
            raise RuntimeError('Fusion reported export failure')
        results['exported'].append(name)
        actual_path = written_path(path, export_format)
        if actual_path and not modified:
            manifest[manifest_key] = {'version': version,
                                      'path': os.path.relpath(actual_path, root)}
    finally:
        if document and opened_here:
            try:
                document.close(False)
            except Exception:
                # A document that refuses to close must not end the export.
                pass


def run(context, choices=None):
    app = adsk.core.Application.get()
    ui = app.userInterface
    try:
        project = project_for(app)
        if not project and not app.data.activeHub:
            ui.messageBox('Open a saved design or select a project in the Data Panel first.')
            return

        if choices is None:
            choices = choose_options(ui)
        if not choices:
            return
        export_format, suffix = DESIGN_FORMATS[choices['format']]
        scope = choices['scope']
        walk_errors = []
        if scope == 'All projects in active hub':
            hub = app.data.activeHub
            if not hub:
                ui.messageBox('Select a hub in the Data Panel first.')
                return
            entries = None  # Fetch projects only after the local destination is chosen.
            has_entries = True
            root_name = safe_name(hub.name)
        elif scope == 'All files in current project':
            if not project:
                ui.messageBox('Select a project in the Data Panel first.')
                return
            entries = list(walk(project.rootFolder, errors=walk_errors))
            root_name = safe_name(project.name)
        elif scope == 'Choose a project folder':
            if not project:
                ui.messageBox('Select a project in the Data Panel first.')
                return
            folder_picker = ui.createCloudFolderDialog()
            folder_picker.title = 'Choose a Fusion project folder to export'
            folder_picker.initialFolder = app.data.activeFolder or project.rootFolder
            if folder_picker.showDialog() != adsk.core.DialogResults.DialogOK:
                return
            folder = folder_picker.dataFolder
            selected_project = folder.parentProject
            entries = list(walk(folder, folder_parts(folder), errors=walk_errors))
            root_name = safe_name(selected_project.name)
        else:
            if not project:
                ui.messageBox('Select a project in the Data Panel first.')
                return
            picker = ui.createCloudFileDialog()
            picker.title = 'Select files: Shift for a range; Ctrl/Command to add files'
            picker.isMultiSelectEnabled = True
            picker.dataFolder = project.rootFolder
            if picker.showOpen() != adsk.core.DialogResults.DialogOK:
                return
            # CloudFileDialog.dataFiles is a DataFileVector (Python sequence),
            # not the DataFiles collection used by project folders.
            selected_files = list(picker.dataFiles)
            entries = [(data_file, folder_parts(data_file.parentFolder))
                       for data_file in selected_files]
            # The dialog lets the user browse to another project, so name the
            # local folder after the project the files actually belong to.
            selected_project = selected_files[0].parentProject if selected_files else None
            root_name = safe_name((selected_project or project).name)

        if scope != 'All projects in active hub':
            has_entries = bool(entries)
            progress_max = max(1, len(entries))
            entries = ((data_file, parts, index, root_name)
                       for index, (data_file, parts) in enumerate(entries, 1))
        if not has_entries:
            message = 'No files found.'
            if walk_errors:
                message += '\n\n' + '\n'.join(walk_errors[:20])
            ui.messageBox(message)
            return
        destination = ui.createFolderDialog()
        destination.title = 'Choose a local export folder'
        if destination.showDialog() != adsk.core.DialogResults.DialogOK:
            return
        root = os.path.join(destination.folder, root_name)
        os.makedirs(root, exist_ok=True)
        progress = ui.createProgressDialog()
        progress.isCancelButtonShown = True
        progress.cancelButtonText = 'STOP EXPORT'
        if scope == 'All projects in active hub':
            progress.show('Exporting Fusion files', 'Loading projects in hub...', 0, 1)
            try:
                projects = list(hub.dataProjects)
            except Exception:
                progress.hide()
                raise
            if not projects:
                progress.hide()
                ui.messageBox('No projects found in this hub.')
                return

            def hub_entries():
                for index, data_project in enumerate(projects, 1):
                    # A project the user cannot open is reported and skipped
                    # instead of ending the export of the remaining projects.
                    try:
                        project_name = data_project.name
                        root_folder = data_project.rootFolder
                    except Exception as exc:
                        walk_errors.append('Project #{}: could not read project ({})'.format(
                            index, exc))
                        continue
                    for data_file, parts in walk(
                            root_folder, (safe_name(project_name),),
                            lambda: progress.wasCancelled, walk_errors):
                        yield data_file, parts, index, project_name

            entries = hub_entries()
            progress_max = len(projects)
            progress.maximumValue = progress_max
            progress.message = 'Projects loaded. Starting export...'
        else:
            progress.show('Exporting Fusion files', 'Preparing export...', 0, progress_max)
        manifest_path = os.path.join(root, '.fusion-export-manifest.json')
        manifest = load_manifest(manifest_path)

        results = {'exported': [], 'unchanged': [], 'skipped': [], 'failed': []}
        cancelled = False
        processed = 0
        manifest_error = None
        try:
            for data_file, parts, step, project_name in entries:
                # Everything that touches the cloud file stays inside this try, so
                # a single unreadable or unexportable file is reported as failed
                # and the export carries on with the next one.
                name = '(unknown file)'
                try:
                    name = data_file.name
                    progress.progressValue = min(step - 1, progress_max)
                    progress.message = 'Project: {}\nFile: {}'.format(project_name, name)
                    adsk.doEvents()
                    if progress.wasCancelled:
                        cancelled = True
                        break
                    export_file(app, data_file, parts, root, export_format, suffix,
                                manifest, results)
                except Exception as exc:
                    results['failed'].append('{}: {}'.format(name, exc))

                processed += 1
                if processed % 10 == 0:
                    try:
                        save_manifest(manifest_path, manifest)
                    except OSError:
                        pass  # Retried below, where a failure is reported.
        finally:
            cancelled = cancelled or progress.wasCancelled
            progress.hide()
            # Save even when the loop ended with an error, so files that were
            # already exported are skipped on the next run.
            try:
                save_manifest(manifest_path, manifest)
            except OSError as exc:
                manifest_error = exc

        exported = results['exported']
        unchanged = results['unchanged']
        skipped = results['skipped']
        failed = results['failed'] + walk_errors
        report = 'Exported: {}\nAlready current: {}\nSkipped: {}\nFailed: {}\nFolder: {}'.format(
            len(exported), len(unchanged), len(skipped), len(failed), root)
        if cancelled:
            report = 'Cancelled. Completed files were kept.\n\n' + report
        if skipped:
            report += '\n\nSkipped:\n' + '\n'.join(skipped[:20])
            if len(skipped) > 20:
                report += '\n... and {} more'.format(len(skipped) - 20)
        if failed:
            report += '\n\nFailed:\n' + '\n'.join(failed[:20])
            if len(failed) > 20:
                report += '\n... and {} more'.format(len(failed) - 20)
        if manifest_error:
            report += ('\n\nCould not save the export manifest, so the next run will '
                       'export these files again:\n{}'.format(manifest_error))
        ui.messageBox(report)
    except Exception:
        ui.messageBox('Export stopped:\n' + traceback.format_exc())

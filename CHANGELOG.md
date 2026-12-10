# Changelog

## Unreleased

- Fixed downloaded files being saved with a doubled, cut-off extension such as `part.step.ste`. Fusion can report a file's extension truncated to three characters; a name that already ends in the full extension is now kept as it is.
- A design whose name already ends in the chosen export extension is no longer saved as `name.step.step`.
- Fixed the export stopping with a traceback when an unsaved document (such as Fusion's startup "Untitled" design) was open.
- A file, folder, or project that Fusion cannot read, open, or export is now reported under **Failed** and the export continues with the rest, instead of ending the whole run.
- The manifest is now saved even when the export ends with an error, and is written atomically, so completed files are skipped on the next run.
- The toolbar add-in finds the UTILITIES tab by id, so the button also installs when Fusion's interface language is not English.
- The **Export Project** button is now actually disabled while an export runs.
- The add-in recovers from a previous run that did not stop cleanly (stale custom event or toolbar control).
- The add-in also finds the exporter script in Fusion's standard `API/Scripts` folder when installed under `API/AddIns`.
- **Selected files** exports into a folder named after the project the files belong to, not the project active in the Data Panel.
- Local names that Windows reserves (`CON`, `NUL`, `COM1`, ...) are prefixed with an underscore.
- Folder listings are fetched once per folder instead of once per file, which speeds up walking large projects.

## 0.1.0 — 2026-09-20

- Added a Fusion Utilities toolbar add-in with light and dark export icons.
- Added project folder, current project, selected files, and active hub scopes.
- Added Fusion archive, 3MF, IGES, OBJ, SAT, SMT, STEP, STL, and USD design exports.
- Preserved project folder structure and kept existing local files.
- Added version-based skipping for repeat exports.
- Added progress reporting and a STOP EXPORT control for large exports.

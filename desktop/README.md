# Video Subtitle Extractor desktop

## Run from the repository root

Install the [Tauri prerequisites](https://v2.tauri.app/start/prerequisites/) for
your platform and choose a [PaddlePaddle profile](../README_en.md#run-from-source-with-uv).
These commands use the CUDA profile.

```powershell
uv sync --locked --group cuda
npm --prefix desktop ci
npm --prefix desktop run dev:desktop
```

## Build the executable

```powershell
npm --prefix desktop run build:desktop
```

On Windows, run `desktop/src-tauri/target/release/vse-desktop.exe`. Cargo keeps
its build cache and intermediate files under `target/`. The executable embeds
the frontend and starts the Python engine from the VSE directory.

VSE searches for the engine from the executable directory and the working
directory at launch. Set `VSE_PROJECT_ROOT` to an absolute path to the VSE
directory if you launch the executable elsewhere. It uses `.venv` there
by default. Set `VSE_PYTHON` to an absolute interpreter path for another
prepared environment. A standalone distribution would also need Python,
its dependencies and the engine files and models.

## Extract subtitles

1. Use **Settings** to choose the interface language, extraction defaults and
   output directory. New tasks inherit the extraction defaults and directory
   when you add them.
2. Select **Add videos**. Open **Task options** from a file's action menu in
   **Queue** to change its extraction settings.
3. Drag on the preview to draw a region. Drag inside the region to move it, or
   drag an edge or corner to resize it. Right-click the preview or use its
   action button for presets and numeric coordinates.
4. Use **Run queue** in the top toolbar to process pending tasks one at a time.
   **Stop queue** stops the batch and leaves the remaining tasks pending.
   Open **Logs** in the activity panel to see extraction messages.
5. Select the video in **Queue** to review subtitles during extraction.
   Click a row to select it. After extraction, double-click a row to seek to
   its start. To edit a closed row, use **Edit text** in its context menu
   or press **F2**.
   Press **Enter** to apply, **Shift+Enter** for a new line, or **Escape**
   to cancel. Clicking away applies valid text and keeps invalid drafts
   available for correction.
6. To remove a subtitle, use its context menu or press **Delete** on the
   selected row. Use **Undo subtitle change** or **Ctrl+Z** in the table to
   undo an edit or removal. A successful extraction saves the SRT with the
   edits and deletions already made. Use **Save subtitles** to update that
   file after further edits. An asterisk by **Subtitles** marks unsaved
   changes.

## Add an interface language

Put a UTF-8 JSON catalog in [`desktop/locales`](locales) in the VSE directory
and restart the app. Use a canonical BCP 47 tag for both the filename and
`locale`, an endonym for `name`, and `ltr` or `rtl` for `direction`.
Use the [English catalog](locales/en.json) for message keys and placeholders.
Missing messages fall back to English. VSE skips invalid catalogs.

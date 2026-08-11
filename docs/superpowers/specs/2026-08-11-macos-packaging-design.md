# macOS Packaging — Design

**Date:** 2026-08-11
**Backlog item:** 3 (macOS packaging) · **Plan step:** `GROUNDSCOPE_PLAN.md` G8
**Status:** Approved — ready for implementation planning

## Goal

Turn `packaging/groundscope.spec` — written during Phase G, never built or verified — into a
`Groundscope.app` that launches on macOS and runs a real analysis. One documented build
command, one scripted smoke check, one branded icon.

## Starting state

- `packaging/groundscope.spec` exists (commit `302994b8`). It has never been executed.
  `BACKLOG.md` item 3 claims "Nothing started" — stale, corrected by this spec.
- Two defects in that spec block a usable bundle:
  - `hiddenimports=collect_submodules("PySide6")` forces the entire 1.1 GB PySide6 install
    (Qt3D, QtWebEngine, QtQuick, QtCharts, QtMultimedia) into the bundle. The app imports only
    `QtCore`, `QtGui`, `QtWidgets`.
  - `upx=True`, with UPX not installed, and UPX corrupts dylibs on arm64.
- `groundscope/qt/theme.py:27` resolves the stylesheet with
  `Path(__file__).resolve().parents[2] / "resources" / "styles" / "groundscope.qss"`. That
  path does not survive freezing.
- No `.icns` exists anywhere in the repo.
- `alembic` was declared in `pyproject.toml` but never imported: no `alembic.ini`, no
  `versions/` directory. Schema comes from SQLAlchemy `create_all`. Removed from the
  dependency list on 2026-08-11 (with `mako` and `markupsafe`, which it pulled in); suite
  green at 412 afterward. Nothing to bundle, and nothing to exclude.
- `groundscope/data/storage.py` resolves the data directory through
  `platformdirs.user_data_path`, honoring the `GROUNDSCOPE_DATA_DIR` override. The app never
  writes inside its own bundle.

## Scope

In: frozen-resource fix, spec rewrite, icon generation, build documentation, smoke script.

Out, deliberately: DMG installer, Developer ID signing, notarization, a macOS CI job, and
deleting the local untracked `App/` directory (385 MB, reclaimable — the user's call, not the
build's).

## Components

| Component | Responsibility |
|---|---|
| `groundscope/resources/styles/groundscope.qss` | The stylesheet, relocated inside the package. Repo-root `resources/` is removed. |
| `groundscope/qt/theme.py` | Loads QSS through `importlib.resources.files("groundscope.resources.styles")`. One code path, frozen or not. Because the package name lives in a *string*, PyInstaller's module graph cannot see it: the spec must declare the file in `datas` and the packages in `hiddenimports` (see "Spec rewrite"). |
| `packaging/make_icon.py` | Draws the mark at every `.iconset` size (16–1024 px, 1× and 2×), shells out to `iconutil`, emits `packaging/Groundscope.icns`. Script and output both committed. |
| `packaging/groundscope.spec` | Rewritten: no `collect_submodules`, explicit `excludes`, icon and `info_plist` wired, `upx=False`. |
| `packaging/smoke_bundle.sh` | Launches the built binary headless, asserts it survives startup with clean stderr, kills it. |
| `pyproject.toml` | Gains `[tool.setuptools.package-data]` for the QSS so wheel and editable installs keep working. |

### The icon

Placeholder-quality by design: a flat geometric mark drawn with Pillow in the existing brand
colors — accent `#5C3A1E` on the app background `#FAFAF7`, both already defined in
`groundscope/qt/theme.py`. No new palette is introduced. Because the generator is committed
and re-runnable, swapping in real artwork later means editing one drawing function, not
reverse-engineering a binary.

### Why the QSS moves into the package

`importlib.resources` behaves identically frozen and unfrozen. The alternative —
a `sys._MEIPASS` branch — adds a code path that only ever executes inside a real bundle, so
unit tests can only fake it. Moving the file costs one `git mv`, one `pyproject.toml` line,
and two declarations in the spec (`datas` + `hiddenimports`, per the correction above), and it
deletes the untestable branch entirely.

## Build flow

```sh
uv run --extra dev python packaging/make_icon.py          # regenerates Groundscope.icns
uv run --extra dev pyinstaller packaging/groundscope.spec --noconfirm
bash packaging/smoke_bundle.sh dist/Groundscope.app
```

The spec resolves paths from `Path.cwd()`, so it must be run from the repository root. The
documented command above pins that.

### Spec rewrite, concretely

- **No `collect_submodules("PySide6")`.** PyInstaller ships its own PySide6 hook, which collects
  the required Qt plugins (`platforms/libqcocoa`, `styles`); `collect_submodules` only adds the
  addons back. Nothing PySide6-related belongs in `hiddenimports` — its only entries are the two
  stylesheet packages named below.
- `excludes` covering `tkinter`, `PyQt5`, `PyQt6`, the unused PySide6 addon modules
  (`QtWebEngineCore`, `Qt3D*`, `QtQuick*`, `QtCharts`, `QtMultimedia`, …) and matplotlib's
  Tk backends.
- `datas=collect_data_files("groundscope")` plus
  `hiddenimports=["groundscope.resources", "groundscope.resources.styles"]` for the stylesheet.
  **Corrected during implementation:** this design originally said `datas=[]` on the assumption
  that package data rides along via the module graph. It does not. `theme.py` names its package
  in a string and reaches it with `importlib.resources`; PyInstaller's modulegraph is a static
  AST walker and cannot see through a string, so the built bundle contained no `.qss` at all and
  ran unstyled. Both declarations are needed — the data file for the bytes, the hidden imports
  because `importlib.resources.files()` requires the package to be importable.
- `icon="packaging/Groundscope.icns"`.
- `info_plist={"NSHighResolutionCapable": True, "CFBundleShortVersionString": "3.0.0"}`.
- `upx=False`.

Expected result: a bundle in the low hundreds of MB rather than multiple GB. The exact figure
is an outcome to measure and record, not a target to assert in advance.

## Failure modes

| Risk | Handling |
|---|---|
| QSS missing from the bundle | `theme.py` keeps warn-and-continue — a user's app must not hard-crash over styling. The smoke script greps stderr for that warning, so the **build** fails loudly even though the app would not. |
| Qt platform plugin missing | Smoke asserts `Contents/**/platforms/libqcocoa.dylib` exists as a file check, since a headless run cannot exercise cocoa. |
| Hidden-import miss surfacing late | Smoke exercises real startup, which constructs the full `MainWindow` — that is where the app's imports actually happen. |
| Bundle writing inside itself | Already safe via `platformdirs`. Smoke additionally points `GROUNDSCOPE_DATA_DIR` at a temporary directory so it never touches the real library. |
| Over-trimmed `excludes` | Caught by smoke, not by unit tests. If matplotlib needs something that was cut, startup dies. |

## Verification

The smoke script runs with `QT_QPA_PLATFORM=offscreen`: headless, steals no focus, works over
SSH. It launches the bundled binary, waits for startup, asserts the process is alive, asserts
stderr carries no traceback, no `ModuleNotFoundError`, and no QSS warning, then terminates it.

**Corrected during implementation:** "waits for startup" was first built as a fixed `sleep 20`.
That is too short — PyInstaller's `pyi_rth_mplconfig` hook repoints `MPLCONFIGDIR` at a fresh
temp directory on each launch, so matplotlib rebuilds its font cache every run and the app needs
roughly half a minute to reach `MainWindow`. The sleep version passed a bundle that had no
stylesheet in it: the greps ran against a log the app had not written to yet, so they matched
nothing and every check was vacuous. The script now polls for the SQLite file the app creates
during `MainWindow` construction (capped by `STARTUP_TIMEOUT`, default 180s), then dwells and
re-checks liveness before grepping.

**Stated limit:** offscreen proves that modules, resources, and Qt plugins load. It does not
prove cocoa rendering or that the UI looks correct. A manual pass by the user closes that gap:
open the `.app`, drop an image, run an analysis, confirm the styling is applied.

## Testing

- New unit test: `theme` resolves the QSS through `importlib.resources` and reads non-empty
  text. Guards the file move against breaking the normal, unfrozen app.
- The existing 412 tests stay green; the QSS relocation touches an import path several of them
  reach through.
- The smoke script is not a pytest test. It requires a built bundle, and pytest must not
  depend on one.

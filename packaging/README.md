# Packaging Groundscope for macOS

Produces a `Groundscope.app` that is ad-hoc signed — not Developer ID signed, not
notarized. Run everything from the repository root.

```sh
uv run --extra dev python packaging/make_icon.py          # only when the icon changes
uv run --extra dev pyinstaller packaging/groundscope.spec --noconfirm
bash packaging/smoke_bundle.sh dist/Groundscope.app
```

The result lands at `dist/Groundscope.app` (gitignored). It measured 144 MB on the
Intel host used to validate this build; the size varies with the build host's
architecture (see the architecture gotcha below).

## What the smoke check covers

`smoke_bundle.sh` launches the bundled binary with `QT_QPA_PLATFORM=offscreen` and a
throwaway `GROUNDSCOPE_DATA_DIR`, waits for startup, and fails on a dead process, a
traceback, a `ModuleNotFoundError`, a missing stylesheet, or a Qt platform-plugin
error. It also checks that the cocoa and offscreen plugins, `Info.plist` and the icon
are present in the bundle.

Startup takes about half a minute (see the gotcha below), so the script waits for the
app to signal readiness rather than sleeping a fixed amount. `STARTUP_TIMEOUT`
(default 180, seconds) caps that wait — raise it on a slower machine, lower it if you
want a failing build to give up sooner.

It does **not** prove cocoa rendering or that the UI looks right. After it passes,
open the app and do one real pass: drop an image, run an analysis, confirm the
styling is applied.

## Gatekeeper

The bundle is **ad-hoc signed** (PyInstaller does this by default on macOS —
`codesign --verify --deep --strict` exits 0), but it is **not Developer ID signed and
not notarized**, which is what Gatekeeper actually wants. So on another Mac it must
still be opened via right-click → Open the first time. Whoever picks up the signing
follow-up is *replacing* an existing ad-hoc signature, not starting from an unsigned
bundle. Signing and notarization are deliberate follow-ups, not part of this build.

## Files

| File | Role |
|---|---|
| `groundscope.spec` | PyInstaller spec. Resolves paths from the current working directory, so it must be run from the repository root. |
| `make_icon.py` | Draws `Groundscope.icns` deterministically with Pillow + `iconutil`. |
| `Groundscope.icns` | The app icon, and the only committed binary in the repo. **Generated** by `make_icon.py` — regenerate it rather than editing it, so the icon stays reproducible from source. |
| `smoke_bundle.sh` | Post-build verification described above. |

## Gotchas

- **Do not add `collect_submodules("PySide6")` back.** The app uses only QtCore,
  QtGui and QtWidgets; PyInstaller's built-in hook collects what is needed. The
  earlier spec forced all 1.1 GB of PySide6 in.

- **Keep `upx=False`.** UPX corrupts dylibs on arm64.

- **The bundle is built for whatever architecture the build host is.** The spec sets
  `target_arch=None`, so PyInstaller produces a thin binary matching the machine you
  build on — no `universal2`, no cross-compilation. The validated artifact and every
  measurement committed here (144 MB, ~24s startup) come from a **native Intel Mac**
  (`x86_64`, nothing under Rosetta). A contributor on Apple Silicon running the same
  three commands gets an `arm64` bundle instead, of a different size; that is expected,
  not a regression. Check what you actually built with
  `lipo -archs dist/Groundscope.app/Contents/MacOS/Groundscope`. Handing an `x86_64`
  bundle to an M-series Mac means running it under Rosetta 2. Whether the project
  should ship per-host builds, a `universal2` bundle, or Intel-only-plus-Rosetta is
  **undecided** — tracked in `BACKLOG.md` item 5.

- **The stylesheet needs both `datas` *and* hidden imports — the module graph cannot
  find it.** `groundscope/qt/theme.py` holds its package name in a string
  (`_QSS_PACKAGE = "groundscope.resources.styles"`) and loads the file through
  `importlib.resources`. PyInstaller's modulegraph is a static AST walker; it does not
  see through a string. Built with `datas=[]`, the `.qss` was collected nowhere — zero
  hits across every build TOC, and a PYZ dump showed 56 `groundscope.*` modules but not
  one `groundscope.resources*` — and the bundled app started completely unstyled. The
  spec therefore carries both halves of the fix: `collect_data_files("groundscope")`
  (which evaluates to exactly the one `.qss`, since `__pycache__` is excluded by
  default) for the file, and `hiddenimports=["groundscope.resources",
  "groundscope.resources.styles"]` for the packages, because
  `importlib.resources.files()` needs the package *importable*, not merely the data
  file present on disk.

- **`Analysis` script paths must be absolute.** PyInstaller resolves a relative script
  path against the spec file's own directory — `packaging/` here — not the build cwd
  (`PyInstaller/building/build_main.py:473-484`). Hence
  `[str(ROOT / "groundscope" / "__main__.py")]`.

- **The smoke check must wait for a readiness signal, never a fixed sleep.** The
  bundled app takes roughly half a minute to reach `MainWindow`: PyInstaller's
  `pyi_rth_mplconfig` runtime hook repoints `MPLCONFIGDIR` at a fresh temp directory on
  every launch, so matplotlib rebuilds its font cache each run. An earlier `sleep 20`
  version of the script passed a bundle that had no stylesheet in it — every grep
  pattern matched, because the app had not written to the log yet. The script now polls
  for the SQLite file the app creates during `MainWindow` construction, then dwells and
  re-checks liveness before grepping.

- The old top-level `App/` directory is stale pre-Groundscope output and is not a
  source of truth for anything here.

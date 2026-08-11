# macOS Packaging Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Produce a `Groundscope.app` that launches on macOS, carries its own stylesheet and icon, and is verified by a scripted smoke check.

**Architecture:** The stylesheet moves inside the `groundscope` package and is read through `importlib.resources`, so one code path serves both the frozen and unfrozen app. The PyInstaller spec is rewritten to stop forcing all of PySide6 into the bundle. A committed Pillow script generates the `.icns`. A bash smoke script launches the built binary headless and fails the build on any startup defect.

**Tech Stack:** Python 3.12.6, PySide6 6.11.0, PyInstaller 6.20.0, Pillow, macOS `iconutil`, uv.

**Spec:** `docs/superpowers/specs/2026-08-11-macos-packaging-design.md`

## Global Constraints

- Run every command from the repository root. The PyInstaller spec resolves paths via `Path.cwd()`.
- Test command: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q`. Baseline is **412 passed**; it must not drop.
- Lint command: `uv run --extra dev ruff check .` — must stay clean. Line length 120, rules `E,F,W,I` (import sorting is enforced).
- Do **not** modify existing tests. If one appears to need changing, stop and log it in `.claude/test-change-log.md` per `CLAUDE.md`.
- Every commit message ends with: `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`
- Brand colors come from `groundscope/qt/theme.py` and are not redefined: accent `#5C3A1E`, app background `#FAFAF7`.
- Out of scope, do not add: DMG, code-signing, notarization, macOS CI job. Do not delete the local `App/` directory.
- Append a `.claude/work-log.md` entry per `CLAUDE.md` when the plan completes (Task 4).

---

### Task 1: Move the stylesheet into the package

The frozen app cannot find `resources/styles/groundscope.qss` because `theme.py` locates it with `Path(__file__).resolve().parents[2]`. Moving the file inside the package and reading it with `importlib.resources` removes the filesystem assumption entirely.

**Files:**
- Create: `groundscope/resources/__init__.py`
- Create: `groundscope/resources/styles/__init__.py`
- Move: `resources/styles/groundscope.qss` → `groundscope/resources/styles/groundscope.qss`
- Modify: `groundscope/qt/theme.py:1-45`
- Modify: `pyproject.toml` (add `[tool.setuptools.package-data]`)
- Test: `tests/qt/test_theme_resources.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `groundscope.qt.theme.load_qss() -> str` — returns the stylesheet text, or `""` when missing. `groundscope.qt.theme.apply(app: QApplication) -> None` keeps its existing signature. Task 3's smoke script greps stderr for the literal warning text `Groundscope QSS not found`.

- [x] **Step 1: Write the failing test**

Create `tests/qt/test_theme_resources.py`:

```python
"""The stylesheet ships as package data so it survives PyInstaller freezing."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from groundscope.qt import theme


def test_load_qss_returns_stylesheet_text():
    qss = theme.load_qss()

    assert qss.strip(), "stylesheet loaded as package data should not be empty"
    assert "QWidget" in qss


def test_load_qss_warns_and_degrades_when_missing(monkeypatch, caplog):
    """A packaging slip must not crash the app - it loses styling and says so."""

    def _boom(_package):
        raise ModuleNotFoundError("no such package")

    monkeypatch.setattr(theme.resources, "files", _boom)

    with caplog.at_level("WARNING"):
        assert theme.load_qss() == ""

    assert "Groundscope QSS not found" in caplog.text
```

- [x] **Step 2: Run the test to verify it fails**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_theme_resources.py -v`
Expected: FAIL with `AttributeError: module 'groundscope.qt.theme' has no attribute 'load_qss'`.

- [x] **Step 3: Move the stylesheet and create the resource packages**

```bash
mkdir -p groundscope/resources/styles
git mv resources/styles/groundscope.qss groundscope/resources/styles/groundscope.qss
rmdir resources/styles resources
```

Create `groundscope/resources/__init__.py`:

```python
"""Non-code assets shipped with the package so they survive freezing."""
```

Create `groundscope/resources/styles/__init__.py`:

```python
"""Qt stylesheets loaded via importlib.resources."""
```

- [x] **Step 4: Rewrite the loader in `groundscope/qt/theme.py`**

Replace the `from pathlib import Path` import with `from importlib import resources`, delete the `_QSS_PATH` module constant, and replace the body of `apply`'s stylesheet block. The final state of the changed regions:

```python
"""Groundscope Qt theme: palette + QSS loader."""

import logging
from importlib import resources

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication
```

```python
_QSS_PACKAGE = "groundscope.resources.styles"
_QSS_NAME = "groundscope.qss"


def load_qss() -> str:
    """Return the Groundscope stylesheet, or an empty string if it is missing.

    Reads through ``importlib.resources`` so the lookup behaves identically in a
    PyInstaller bundle and in a source checkout.

    Missing styling must never take a user's app down, so this degrades to an
    unstyled window and warns. ``packaging/smoke_bundle.sh`` greps for that
    warning, which turns a packaging slip into a loud build failure instead of a
    silently unstyled app.
    """
    try:
        return resources.files(_QSS_PACKAGE).joinpath(_QSS_NAME).read_text(encoding="utf-8")
    except (FileNotFoundError, ModuleNotFoundError, OSError):
        logging.getLogger(__name__).warning("Groundscope QSS not found (%s/%s)", _QSS_PACKAGE, _QSS_NAME)
        return ""


def apply(app: QApplication) -> None:
    app.setStyle("Fusion")

    font = QFont()
    font.setFamilies(["Inter", "SF Pro Text"])
    font.setPointSize(13)
    app.setFont(font)

    app.setStyleSheet(load_qss())
```

Leave every color constant (`BG_APP` through `SERIES`) exactly as it is.

- [x] **Step 5: Declare the package data in `pyproject.toml`**

Add immediately after the `[tool.setuptools.packages.find]` block:

```toml
[tool.setuptools.package-data]
"groundscope.resources.styles" = ["*.qss"]
```

- [x] **Step 6: Run the new test to verify it passes**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_theme_resources.py -v`
Expected: PASS, 2 tests.

- [x] **Step 7: Run the full suite and lint**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q && uv run --extra dev ruff check .`
Expected: `414 passed` (412 baseline + 2 new) and `All checks passed!`.

If anything fails, fix the implementation — not the tests.

- [x] **Step 8: Commit**

```bash
git add groundscope/resources groundscope/qt/theme.py pyproject.toml tests/qt/test_theme_resources.py
git commit -m "fix: load stylesheet as package data so it survives freezing

theme.py resolved the QSS through Path(__file__).parents[2], which does not
exist inside a PyInstaller bundle. Moving the file into the package and
reading it with importlib.resources gives one code path frozen or not, with
no sys._MEIPASS branch that only real bundles could exercise.

Missing QSS still degrades to an unstyled window rather than crashing; the
warning it emits is what the packaging smoke check greps for.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 2: Generate the app icon

**Files:**
- Create: `packaging/make_icon.py`
- Create (generated, committed): `packaging/Groundscope.icns`
- Test: `tests/packaging/test_make_icon.py` — covers the pure Pillow drawing. The `iconutil`
  shell-out and the `.icns` output are checked by the manual steps below instead, since they
  are macOS-only and would not run in CI.

**Interfaces:**
- Consumes: nothing.
- Produces: `packaging/Groundscope.icns`, referenced by Task 3's spec as `icon="packaging/Groundscope.icns"`.

- [x] **Step 1: Write the generator**

Create `packaging/make_icon.py`:

```python
"""Generate ``packaging/Groundscope.icns`` from a flat, code-drawn mark.

Run from the repository root::

    uv run --extra dev python packaging/make_icon.py

The mark is placeholder-quality on purpose: a rounded square in the brand accent
with a scatter of ground particles across it. Because it is drawn from literals
rather than randomness, re-running produces byte-identical output. Swapping in
real artwork later means editing ``_draw_mark`` - not reverse-engineering a
binary.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

# Mirrors groundscope.qt.theme; duplicated so the generator has no Qt import.
ACCENT = "#5C3A1E"
BG_APP = "#FAFAF7"

#: Supersampling factor. Draw large, downsample once, get clean curves.
_SUPERSAMPLE = 4

#: (center_x, center_y, radius), as fractions of the canvas. Loosely a grind
#: distribution: a few boulders, many fines.
_PARTICLES: tuple[tuple[float, float, float], ...] = (
    (0.32, 0.30, 0.105),
    (0.63, 0.26, 0.072),
    (0.75, 0.47, 0.045),
    (0.50, 0.45, 0.058),
    (0.28, 0.55, 0.050),
    (0.44, 0.66, 0.078),
    (0.66, 0.68, 0.036),
    (0.22, 0.74, 0.030),
    (0.78, 0.74, 0.026),
    (0.55, 0.79, 0.022),
    (0.36, 0.42, 0.024),
    (0.70, 0.36, 0.020),
    (0.42, 0.20, 0.018),
    (0.60, 0.56, 0.016),
)

#: macOS iconset contents: (filename, pixel size).
_ICONSET: tuple[tuple[str, int], ...] = (
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024),
)

_MASTER_SIZE = 1024


def _draw_mark(size: int) -> Image.Image:
    """Draw the mark at ``size`` px square, supersampled then downsampled."""
    canvas = size * _SUPERSAMPLE
    image = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    # macOS rounded-square silhouette; 22% corner radius reads as native.
    draw.rounded_rectangle(
        (0, 0, canvas - 1, canvas - 1),
        radius=int(canvas * 0.22),
        fill=ACCENT,
    )

    for fraction_x, fraction_y, fraction_r in _PARTICLES:
        center_x = fraction_x * canvas
        center_y = fraction_y * canvas
        radius = fraction_r * canvas
        draw.ellipse(
            (center_x - radius, center_y - radius, center_x + radius, center_y + radius),
            fill=BG_APP,
        )

    return image.resize((size, size), Image.LANCZOS)


def build_icns(destination: Path) -> Path:
    """Render every iconset size and pack them into ``destination``."""
    if shutil.which("iconutil") is None:
        raise RuntimeError("iconutil not found; this script only runs on macOS")

    master = _draw_mark(_MASTER_SIZE)

    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "Groundscope.iconset"
        iconset.mkdir()

        for name, size in _ICONSET:
            resized = master if size == _MASTER_SIZE else master.resize((size, size), Image.LANCZOS)
            resized.save(iconset / name, format="PNG")

        destination.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["iconutil", "--convert", "icns", str(iconset), "--output", str(destination)],
            check=True,
        )

    return destination


def main() -> int:
    output = build_icns(Path(__file__).resolve().parent / "Groundscope.icns")
    print(f"wrote {output} ({output.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [x] **Step 2: Write the drawing tests**

`packaging/` is not an importable package, so the test loads the module by path. Create
`tests/packaging/__init__.py` (empty) and `tests/packaging/test_make_icon.py`:

```python
"""The icon generator's drawing must be deterministic - rebuilds must not churn the binary."""

import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("PIL")

_MODULE_PATH = Path(__file__).resolve().parents[2] / "packaging" / "make_icon.py"
_spec = importlib.util.spec_from_file_location("make_icon", _MODULE_PATH)
make_icon = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make_icon)


def test_draw_mark_returns_requested_size_and_mode():
    image = make_icon._draw_mark(128)

    assert image.size == (128, 128)
    assert image.mode == "RGBA"


def test_draw_mark_is_deterministic():
    """Positions are literals, not random, so two calls must be byte-identical."""
    first = make_icon._draw_mark(128)
    second = make_icon._draw_mark(128)

    assert first.tobytes() == second.tobytes()


def test_iconset_covers_every_size_macos_requires():
    names = {name for name, _ in make_icon._ICONSET}

    assert names == {
        "icon_16x16.png",
        "icon_16x16@2x.png",
        "icon_32x32.png",
        "icon_32x32@2x.png",
        "icon_128x128.png",
        "icon_128x128@2x.png",
        "icon_256x256.png",
        "icon_256x256@2x.png",
        "icon_512x512.png",
        "icon_512x512@2x.png",
    }
    assert max(size for _, size in make_icon._ICONSET) == make_icon._MASTER_SIZE


def test_particles_stay_inside_the_canvas():
    for center_x, center_y, radius in make_icon._PARTICLES:
        assert 0.0 < center_x - radius and center_x + radius < 1.0
        assert 0.0 < center_y - radius and center_y + radius < 1.0
```

Run: `uv run --extra dev pytest tests/packaging/test_make_icon.py -v`
Expected: FAIL — `packaging/make_icon.py` does not exist yet. Write it (Step 1 above), then this
passes with 4 tests.

- [x] **Step 3: Run the generator**

Run: `uv run --extra dev python packaging/make_icon.py`
Expected: prints `wrote /…/packaging/Groundscope.icns (<N> bytes)` with a non-zero byte count.

- [x] **Step 4: Verify the output is a real icns and is reproducible**

```bash
file packaging/Groundscope.icns
shasum packaging/Groundscope.icns
uv run --extra dev python packaging/make_icon.py
shasum packaging/Groundscope.icns
```

Expected: `file` reports `Mac OS X icon`, and the two `shasum` values are identical (determinism check).

If the hashes differ, the drawing is picking up nondeterminism — fix it before continuing rather than committing an icon that churns on every build.

- [x] **Step 5: Run the full suite and lint**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q && uv run --extra dev ruff check .`
Expected: `418 passed` (412 baseline + 2 from Task 1 + 4 here) and `All checks passed!`

- [x] **Step 6: Commit**

```bash
git add packaging/make_icon.py packaging/Groundscope.icns tests/packaging
git commit -m "feat: generate the Groundscope app icon from a committed script

Draws a flat mark in the existing brand colors at every iconset size and
packs it with iconutil. Output is deterministic - particle positions are
literals - so rebuilds do not churn the binary.

Placeholder-quality by design; swapping in real artwork means editing one
drawing function.

Tests cover the pure Pillow drawing - size, mode, determinism, iconset
coverage, particle bounds. The iconutil shell-out stays manual: it is
macOS-only and would not run in CI.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 3: Rewrite the PyInstaller spec, build, and smoke-check

The committed spec has never been executed. Its `hiddenimports=collect_submodules("PySide6")` forces the whole 1.1 GB PySide6 install into the bundle when the app imports only `QtCore`, `QtGui`, and `QtWidgets`; `upx=True` is set with UPX absent, and UPX corrupts arm64 dylibs. The smoke script and the spec rewrite land together because the script's own correctness is only demonstrable against a real bundle.

**Files:**
- Modify: `packaging/groundscope.spec` (full rewrite)
- Create: `packaging/smoke_bundle.sh`
- Build output (gitignored): `dist/Groundscope.app`, `build/`

**Interfaces:**
- Consumes: `packaging/Groundscope.icns` (Task 2); the `Groundscope QSS not found` warning string from `groundscope/qt/theme.py` (Task 1).
- Produces: `dist/Groundscope.app`; `packaging/smoke_bundle.sh <path-to-app>` exiting 0 on success, non-zero with a diagnostic on failure.

- [x] **Step 1: Rewrite `packaging/groundscope.spec`**

> **Shipped differently — read `packaging/groundscope.spec` for the real thing.** Two of this
> step's literals were wrong and were corrected during implementation:
> - `datas=[]` / `hiddenimports=[]` shipped as `collect_data_files("groundscope")` plus
>   `["groundscope.resources", "groundscope.resources.styles"]`. The claim below that the
>   `.qss` "rides along as package data collected via the module graph" is **false**:
>   `theme.py` names its package in a string and loads it via `importlib.resources`, which
>   PyInstaller's static module graph cannot follow. With `datas=[]` the stylesheet was
>   collected nowhere and the bundled app started unstyled.
> - `["groundscope/__main__.py"]` shipped absolute, as `[str(ROOT / "groundscope" / "__main__.py")]`.
>   PyInstaller resolves a relative script path against the spec file's own directory, not the
>   build cwd, so the relative form aborted the build before analysis began.

Replace the file's entire contents:

```python
# PyInstaller spec for Groundscope.
#
# Build from the repository root:
#   uv run --extra dev pyinstaller packaging/groundscope.spec --noconfirm
#
# Then smoke-check the result:
#   bash packaging/smoke_bundle.sh dist/Groundscope.app
#
# ruff: noqa: F821

from pathlib import Path

ROOT = Path.cwd()

# The app imports only QtCore, QtGui and QtWidgets. PyInstaller's built-in
# PySide6 hook collects those plus the Qt plugins they need (platforms, styles),
# so hiddenimports stays empty on purpose: an earlier
# `collect_submodules("PySide6")` here dragged the entire 1.1GB install
# (Qt3D, WebEngine, Quick, Charts) into the bundle.
#
# The excludes below are belt-and-braces against a transitive import pulling an
# addon back in. Over-trimming shows up as a startup crash, which
# packaging/smoke_bundle.sh catches.
EXCLUDES = [
    # Rival bindings and the Tk stack matplotlib would otherwise offer.
    "tkinter",
    "_tkinter",
    "PyQt5",
    "PyQt6",
    "matplotlib.backends.backend_tkagg",
    "matplotlib.backends.backend_tkcairo",
    # Test/dev tooling that has no business in a shipped bundle.
    "pytest",
    "PySide6.QtTest",
    "PySide6.QtDesigner",
    "PySide6.QtUiTools",
    "PySide6.QtHelp",
    # Unused PySide6 addons, largest first.
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuick3D",
    "PySide6.QtQml",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DExtras",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtSpatialAudio",
    "PySide6.QtTextToSpeech",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtStateMachine",
    "PySide6.QtVirtualKeyboard",
    "PySide6.QtWebSockets",
    "PySide6.QtHttpServer",
    "PySide6.QtNetworkAuth",
    "PySide6.QtOpcUa",
]


a = Analysis(
    ["groundscope/__main__.py"],
    pathex=[str(ROOT)],
    binaries=[],
    # The stylesheet rides along as package data (groundscope/resources/styles),
    # collected via the module graph. Nothing to list here.
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Groundscope",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    # UPX is not installed here, and it corrupts dylibs on arm64.
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Groundscope",
)
app = BUNDLE(
    coll,
    name="Groundscope.app",
    icon=str(ROOT / "packaging" / "Groundscope.icns"),
    bundle_identifier="app.groundscope.Groundscope",
    version="3.0.0",
    info_plist={
        "CFBundleName": "Groundscope",
        "CFBundleDisplayName": "Groundscope",
        "CFBundleShortVersionString": "3.0.0",
        "CFBundleVersion": "3.0.0",
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "11.0",
        "NSHumanReadableCopyright": "Groundscope. Originally by Jonathan Gagne, MIT 2018.",
    },
)
```

- [x] **Step 2: Write the smoke script**

> **Shipped differently — read `packaging/smoke_bundle.sh` for the real thing.** The
> `STARTUP_SECONDS=20` + `sleep` design below is **vacuous** and was replaced. The bundled app
> needs ~26s to reach MainWindow (PyInstaller's `pyi_rth_mplconfig` hook repoints
> `MPLCONFIGDIR` at a fresh temp dir every launch, so matplotlib rebuilds its font cache each
> run). At the 20s mark the app was still importing, so all four grep patterns matched an
> empty log — the script printed PASS on a bundle with no stylesheet in it. The shipped
> version polls for the SQLite file the app creates during MainWindow construction
> (`STARTUP_TIMEOUT`, default 180), then dwells and re-checks liveness before grepping so a
> traceback thrown after startup cannot be missed.

Create `packaging/smoke_bundle.sh`:

```bash
#!/usr/bin/env bash
#
# Smoke-check a built Groundscope.app.
#
#   bash packaging/smoke_bundle.sh dist/Groundscope.app
#
# Launches the bundled binary headless (QT_QPA_PLATFORM=offscreen), lets it get
# through full MainWindow construction, then asserts it is still alive with
# nothing alarming on stderr. That covers the entire class of PyInstaller
# defects: missing modules, missing resources, missing Qt plugins.
#
# What it does NOT cover: cocoa rendering and whether the UI looks right. Those
# need a human to open the .app. The cocoa plugin is checked for presence only.
set -euo pipefail

APP="${1:-dist/Groundscope.app}"
BIN="$APP/Contents/MacOS/Groundscope"
STARTUP_SECONDS="${STARTUP_SECONDS:-20}"

fail() { printf '\nFAIL: %s\n' "$1" >&2; exit 1; }
ok() { printf '  ok  %s\n' "$1"; }

printf 'Smoke-checking %s\n' "$APP"

[ -d "$APP" ] || fail "no bundle at $APP - build it first with: uv run --extra dev pyinstaller packaging/groundscope.spec --noconfirm"
[ -x "$BIN" ] || fail "no executable at $BIN"
ok "bundle and executable exist"

for plugin in libqcocoa.dylib libqoffscreen.dylib; do
    found="$(find "$APP/Contents" -name "$plugin" -print -quit)"
    [ -n "$found" ] || fail "Qt platform plugin $plugin is missing from the bundle"
done
ok "Qt platform plugins present (cocoa, offscreen)"

/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$APP/Contents/Info.plist" >/dev/null 2>&1 \
    || fail "Info.plist has no CFBundleIdentifier"
[ -f "$APP/Contents/Resources/Groundscope.icns" ] || fail "icon missing from Contents/Resources"
ok "Info.plist and icon in place"

WORKDIR="$(mktemp -d)"
LOG="$WORKDIR/startup.log"
PID=""
cleanup() {
    if [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; then
        kill "$PID" 2>/dev/null || true
        wait "$PID" 2>/dev/null || true
    fi
    rm -rf "$WORKDIR"
}
trap cleanup EXIT

# Point the app at a throwaway data dir so smoke runs never touch the real library.
QT_QPA_PLATFORM=offscreen \
GROUNDSCOPE_DATA_DIR="$WORKDIR/data" \
    "$BIN" >"$LOG" 2>&1 &
PID=$!

printf '  ..  waiting %ss for startup\n' "$STARTUP_SECONDS"
sleep "$STARTUP_SECONDS"

if ! kill -0 "$PID" 2>/dev/null; then
    printf '\n--- captured output ---\n' >&2
    cat "$LOG" >&2
    fail "the app exited during startup"
fi
ok "process survived startup"

while IFS='|' read -r pattern description; do
    if grep -qF "$pattern" "$LOG"; then
        printf '\n--- captured output ---\n' >&2
        cat "$LOG" >&2
        fail "$description"
    fi
done <<'PATTERNS'
Traceback (most recent call last)|the app raised an exception during startup
ModuleNotFoundError|a module was excluded that the app actually needs
Groundscope QSS not found|the stylesheet did not make it into the bundle
could not find or load the Qt platform plugin|Qt platform plugin failed to load
PATTERNS
ok "startup output is clean"

printf '\nPASS  %s (%s)\n' "$APP" "$(du -sh "$APP" | cut -f1)"
printf 'Note: headless check. Cocoa rendering and visual correctness still need a manual pass.\n'
```

Then: `chmod +x packaging/smoke_bundle.sh`

- [x] **Step 3: Build the bundle**

Run: `uv run --extra dev pyinstaller packaging/groundscope.spec --noconfirm`
Expected: completes with `Building BUNDLE ... completed successfully`, producing `dist/Groundscope.app`.

If the build fails on a missing module, add it to `hiddenimports` in the spec (do not re-add `collect_submodules`) and rebuild.

- [x] **Step 4: Run the smoke check**

Run: `bash packaging/smoke_bundle.sh dist/Groundscope.app`
Expected: every `ok` line, then `PASS dist/Groundscope.app (<size>)`.

If it fails on `ModuleNotFoundError`, the excludes list is too aggressive — remove the named module from `EXCLUDES`, rebuild, re-run. If it fails on the QSS warning, Task 1's package-data declaration did not take effect.

- [x] **Step 5: Record the measured bundle size**

Run: `du -sh dist/Groundscope.app`

Note the number for the work-log entry in Task 4. This is an outcome to report, not a target to defend.

- [x] **Step 6: Confirm the source app and tests are unaffected**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q && uv run --extra dev ruff check .`
Expected: `418 passed`, `All checks passed!`

- [x] **Step 7: Confirm build output is not staged**

Run: `git status --short`
Expected: `dist/` and `build/` do not appear (both are already in `.gitignore`). If they do, stop and fix `.gitignore` rather than force-adding.

- [x] **Step 8: Commit**

```bash
git add packaging/groundscope.spec packaging/smoke_bundle.sh
git commit -m "fix: make the PyInstaller spec produce a working bundle

The Phase G spec was committed but never executed, and could not have worked
as written: collect_submodules(\"PySide6\") forced the entire 1.1GB install
into the bundle for an app that imports only QtCore/QtGui/QtWidgets, and
upx=True was set with UPX absent (it also corrupts arm64 dylibs).

Drops collect_submodules in favour of PyInstaller's own PySide6 hook, adds
explicit excludes for unused addons, wires the icon and Info.plist, and turns
UPX off.

Adds smoke_bundle.sh: launches the built binary headless with a throwaway data
dir, asserts it survives startup with clean stderr, and checks the Qt plugins,
Info.plist and icon are present. Headless by design - cocoa rendering still
needs a human.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 4: Document the build and close out the plan

**Files:**
- Create: `packaging/README.md`
- Modify: `README.md` (add a packaging pointer)
- Modify: `BACKLOG.md` (item 3)
- Modify: `GROUNDSCOPE_PLAN.md` (step G8)
- Modify: `CLAUDE.md` (Known Issues)
- Modify: `.claude/work-log.md` (append)

**Interfaces:**
- Consumes: the measured bundle size from Task 3 Step 5; the commands from Tasks 2 and 3.
- Produces: nothing downstream.

- [x] **Step 1: Write `packaging/README.md`**

> **Shipped differently — read `packaging/README.md` for the real thing.** The Gotchas section
> in the template below is **false** where it says the stylesheet "is collected via the module
> graph — it does not belong in the spec's `datas`." It does belong there. `theme.py` names its
> package in a string and loads it through `importlib.resources`, which PyInstaller's static
> module graph cannot follow, so the shipped spec needs `collect_data_files("groundscope")`
> **and** `hiddenimports=["groundscope.resources", "groundscope.resources.styles"]` — the data
> file for the bytes, the hidden imports because `importlib.resources.files()` needs the package
> importable. Built the template's way, the bundle contained no `.qss` and started unstyled.
> The shipped README says this correctly and carries two further gotchas the template lacks:
> `Analysis` script paths must be absolute, and the smoke check polls for a readiness signal
> instead of sleeping a fixed interval.

```markdown
# Packaging Groundscope for macOS

Produces an unsigned `Groundscope.app`. Run everything from the repository root.

```sh
uv run --extra dev python packaging/make_icon.py          # only when the icon changes
uv run --extra dev pyinstaller packaging/groundscope.spec --noconfirm
bash packaging/smoke_bundle.sh dist/Groundscope.app
```

The result lands at `dist/Groundscope.app` (gitignored).

## What the smoke check covers

`smoke_bundle.sh` launches the bundled binary with `QT_QPA_PLATFORM=offscreen` and a
throwaway `GROUNDSCOPE_DATA_DIR`, waits for startup, and fails on a dead process, a
traceback, a `ModuleNotFoundError`, a missing stylesheet, or a Qt platform-plugin
error. It also checks that the cocoa and offscreen plugins, `Info.plist` and the icon
are present in the bundle.

It does **not** prove cocoa rendering or that the UI looks right. After it passes,
open the app and do one real pass: drop an image, run an analysis, confirm the
styling is applied.

## Gatekeeper

The bundle is unsigned and un-notarized. On another Mac it must be opened via
right-click → Open the first time. Signing and notarization are deliberate
follow-ups, not part of this build.

## Files

| File | Role |
|---|---|
| `groundscope.spec` | PyInstaller spec. Resolves paths from the current working directory, so it must be run from the repository root. |
| `make_icon.py` | Draws `Groundscope.icns` deterministically with Pillow + `iconutil`. |
| `smoke_bundle.sh` | Post-build verification described above. |

## Gotchas

- **Do not add `collect_submodules("PySide6")` back.** The app uses only QtCore,
  QtGui and QtWidgets; PyInstaller's built-in hook collects what is needed. The
  earlier spec forced all 1.1 GB of PySide6 in.
- **Keep `upx=False`.** UPX corrupts dylibs on arm64.
- The stylesheet ships as package data under `groundscope/resources/styles/`. It is
  collected via the module graph — it does not belong in the spec's `datas`.
- The old top-level `App/` directory is stale pre-Groundscope output and is not a
  source of truth for anything here.
```

- [x] **Step 2: Add a pointer from the top-level `README.md`**

Add a `## Packaging` section near the end of `README.md`:

```markdown
## Packaging

To build an unsigned macOS `.app`, see [`packaging/README.md`](packaging/README.md).
```

- [x] **Step 3: Update `BACKLOG.md` item 3**

Replace the body of `### 3. macOS packaging` with a shipped marker in the same style items 1 and 2 use, keeping the original text below it:

```markdown
### 3. macOS packaging — SHIPPED 2026-08-11

Done: spec `docs/superpowers/specs/2026-08-11-macos-packaging-design.md`, plan
`docs/superpowers/plans/2026-08-11-macos-packaging.md`. Build instructions in
`packaging/README.md`. The bundle is unsigned — signing and notarization remain a
follow-up. Original item text kept below for context.

Listed as a Known Issue in `CLAUDE.md`. Produce an app bundle from the current Groundscope
packaging (`pyproject.toml`, entry point `groundscope.qt.app:main`). Do **not** treat the old
`App/` artifacts as a source of truth. Nothing started.
```

- [x] **Step 4: Check off G8 in `GROUNDSCOPE_PLAN.md`**

Change the `- [ ] **G8**` line back to `- [x] **G8**`, and replace the second correction sub-bullet (the one beginning "Resumed under") with:

```markdown
  - Completed 2026-08-11 under `docs/superpowers/specs/2026-08-11-macos-packaging-design.md`.
    `dist/Groundscope.app` builds and passes `packaging/smoke_bundle.sh`.
```

Leave the first sub-bullet (the correction record) in place — it is the history of why this was wrongly marked complete once already.

- [x] **Step 5: Update the Known Issues section of `CLAUDE.md`**

Replace:

```markdown
- macOS packaging remains optional/follow-up unless Phase G time permits.
```

with:

```markdown
- macOS `.app` packaging is done (`packaging/README.md`). The bundle is unsigned:
  code-signing and notarization are the remaining follow-up.
```

- [x] **Step 6: Verify the docs are accurate**

Re-run the three commands exactly as `packaging/README.md` prints them, from the repository root. Every one must succeed. A build doc that has not been run end-to-end is not a build doc.

- [x] **Step 7: Append the work-log entry**

Append to `.claude/work-log.md`, filling in the real measured size from Task 3 Step 5:

```markdown

[YYYY-MM-DD HH:MM] - macOS packaging: shipped

### Context
BACKLOG item 3 / GROUNDSCOPE_PLAN.md G8. Executed
docs/superpowers/plans/2026-08-11-macos-packaging.md (Tasks 1-4).

### Actions Taken
- Task 1: QSS moved to groundscope/resources/styles/, theme.load_qss() via
  importlib.resources, package-data declared; 2 new tests.
- Task 2: packaging/make_icon.py + packaging/Groundscope.icns (deterministic).
- Task 3: packaging/groundscope.spec rewritten; packaging/smoke_bundle.sh added;
  dist/Groundscope.app builds and passes smoke. Measured size: <SIZE>.
- Task 4: packaging/README.md, README pointer, BACKLOG/plan/CLAUDE.md updated.

### Decisions
- <record any exclude added back, hiddenimport needed, or deviation from the plan>

### Issues / Blockers
- None. / <blockers>

### Status
- ✅ Completed

### Next Steps
- Manual GUI pass by the user: open dist/Groundscope.app, drop an image, analyze,
  confirm styling. Smoke is headless and cannot cover this.
- Remaining follow-ups: code-signing + notarization, DMG, macOS CI job,
  Continuity Camera capture (BACKLOG item 4).

### Plan Tracking
- docs/superpowers/plans/2026-08-11-macos-packaging.md — Tasks 1-4 complete.
- GROUNDSCOPE_PLAN.md G8 — re-checked, now genuinely verified.
```

- [x] **Step 8: Commit**

```bash
git add packaging/README.md README.md BACKLOG.md GROUNDSCOPE_PLAN.md CLAUDE.md .claude/work-log.md
git commit -m "docs: macOS build instructions, close out packaging plan

Adds packaging/README.md with the three-command build, what the smoke check
does and does not cover, the unsigned-bundle Gatekeeper caveat, and the two
gotchas that made the original spec unusable.

Re-checks plan step G8 - this time against a bundle that actually builds and
passes smoke - and marks BACKLOG item 3 shipped.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

## Done when

- [x] `uv run --extra dev pyinstaller packaging/groundscope.spec --noconfirm` produces `dist/Groundscope.app`. — verified, ~39s, bundle measures 144M.
- [x] `bash packaging/smoke_bundle.sh dist/Groundscope.app` exits 0. — verified, startup ~24s. Also verified to FAIL correctly when the `.qss` is removed from the built bundle and when the app is killed after startup.
- [x] `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q` reports 418 passed.
- [x] `uv run --extra dev ruff check .` is clean.
- [ ] The user has done one manual GUI pass — the one thing none of the above can prove. **Still outstanding.** It matters more than it looks: the missing-stylesheet defect was invisible to the headless check until the smoke script itself was fixed.

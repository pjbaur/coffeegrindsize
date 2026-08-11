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

from PyInstaller.utils.hooks import collect_data_files

ROOT = Path.cwd()

# groundscope/qt/theme.py names its stylesheet package in a *string*
# ("groundscope.resources.styles") and reaches it through importlib.resources.
# PyInstaller's module graph cannot see through that, so without the two
# declarations below neither the package nor groundscope.qss is collected and
# the bundled app silently runs unstyled.
QSS_DATAS = collect_data_files("groundscope")
QSS_HIDDENIMPORTS = ["groundscope.resources", "groundscope.resources.styles"]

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
    # Absolute: PyInstaller resolves relative script paths against the spec
    # file's directory (packaging/), not the build cwd.
    [str(ROOT / "groundscope" / "__main__.py")],
    pathex=[str(ROOT)],
    binaries=[],
    # The stylesheet is package data reached by name at runtime; see above.
    datas=QSS_DATAS,
    hiddenimports=QSS_HIDDENIMPORTS,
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
    # Keep the three version strings below in sync with `version` in pyproject.toml.
    # Nothing enforces this: a stale value ships silently and surfaces only in Finder's
    # Get Info and the About dialog.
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

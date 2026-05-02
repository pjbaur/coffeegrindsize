# PyInstaller spec for Groundscope.
#
# Build from repository root:
#   uv run --extra dev pyinstaller packaging/groundscope.spec
# ruff: noqa: F821

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path.cwd()


a = Analysis(
    ["groundscope/__main__.py"],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[("resources/styles/groundscope.qss", "resources/styles")],
    hiddenimports=collect_submodules("PySide6"),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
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
    upx=True,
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
    upx=True,
    upx_exclude=[],
    name="Groundscope",
)
app = BUNDLE(
    coll,
    name="Groundscope.app",
    icon=None,
    bundle_identifier="app.groundscope.Groundscope",
)

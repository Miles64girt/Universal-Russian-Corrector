# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve()
ICON = str(ROOT / "assets" / "app.ico")
MANIFEST = str(ROOT / "assets" / "app.manifest")
VERSION = str(ROOT / "version_info.txt")

datas = [
    (str(ROOT / "assets"), "assets"),
    (str(ROOT / "resources" / "ru_frequency.tsv.gz"), "resources"),
]
datas += collect_data_files("pymorphy3")
datas += collect_data_files("pymorphy3_dicts_ru")
datas += collect_data_files("dawg2_python")

hiddenimports = [
    "comtypes",
    "comtypes.client",
    "comtypes.gen",
    "uiautomation",
]
hiddenimports += collect_submodules("comtypes.gen")
hiddenimports += collect_submodules("uiautomation")
datas += collect_data_files("comtypes")

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineQuick",
        "PySide6.QtQuick",
        "PySide6.QtQml",
        "PySide6.Qt3DCore",
        "PySide6.QtMultimedia",
        "PySide6.QtPdf",
        "PySide6.QtCharts",
        "PySide6.QtDataVisualization",
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="UniversalRussianCorrector",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=ICON,
    manifest=MANIFEST,
    version=VERSION,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="UniversalRussianCorrector",
)

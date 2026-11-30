# -*- mode: python ; coding: utf-8 -*-
# the console: uv run pyinstaller console.spec
# dist/iras-console/. FFmpeg isn't bundled, it has to be installed. the TTS key
# isn't either, see iras/speaker.py
from pathlib import Path

# read only, what the console writes goes to the user's folder (iras/__init__.py)
datas = [
    ("announcers/sounds", "announcers/sounds"),
    ("stations.json", "."),  # copied to the user's folder on first run
]
for name in ("stations_geo", "nsg_data"):
    datas.append((f"dataset/station/{name}.json", "dataset/station"))
if Path("anns/cache").exists():
    # fixed phrases already spoken, so a new install doesn't ask TTS for them again
    datas.append(("anns/cache", "anns/cache"))

a = Analysis(
    ["console.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["PySide6", "qasync"],  # the console runs without Qt
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="iras-console",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="assets/icon.png",
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="iras-console",
)

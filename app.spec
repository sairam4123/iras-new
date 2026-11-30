# -*- mode: python ; coding: utf-8 -*-
# the dashboard: uv run pyinstaller app.spec
# dist/IRAS.app on macOS, dist/IRAS/ elsewhere. FFmpeg isn't bundled, it has to
# be installed. the TTS key isn't either, see iras/speaker.py
from pathlib import Path

# read only, what the app writes goes to the user's folder (iras/__init__.py)
datas = [
    ("assets", "assets"),
    ("announcers/sounds", "announcers/sounds"),
    ("stations.json", "."),  # copied to the user's folder on first run
    ("pyproject.toml", "."),  # the About window's version
]
for name in ("stations_geo", "nsg_data", "india_outline", "state_borders", "rail_lines"):
    datas.append((f"dataset/station/{name}.json", "dataset/station"))
if Path("anns/cache").exists():
    # fixed phrases already spoken, so a new install doesn't ask TTS for them again
    datas.append(("anns/cache", "anns/cache"))

a = Analysis(
    ["app.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=[],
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
    name="IRAS",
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
    icon="assets/icon.png",  # PyInstaller turns it into .icns / .ico with Pillow
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="IRAS",
)
app = BUNDLE(
    coll,
    name="IRAS.app",
    icon="assets/icon.png",
    bundle_identifier="com.sairam4123.iras",
    info_plist={
        "CFBundleDisplayName": "IRAS",
        "CFBundleShortVersionString": "0.1.0",
        "NSHighResolutionCapable": True,
    },
)

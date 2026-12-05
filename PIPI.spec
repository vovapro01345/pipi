# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# Several of these packages import backends dynamically. Collecting their
# submodules avoids missing imports in frozen builds.
hiddenimports = []
for package in ("textual", "rich", "pygame", "mutagen", "PIL", "yt_dlp"):
    hiddenimports += collect_submodules(package)
hiddenimports += ["numpy", "imageio_ffmpeg"]

datas = []
for package in ("textual", "rich", "imageio_ffmpeg"):
    datas += collect_data_files(package)

# Keep a bundled copy for one-file builds; PIPI.py also prefers an external
# ./plugins folder so users can install plugins without rebuilding the EXE.
datas += [("plugins", "plugins")]

a = Analysis(
    ["PIPI.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "scipy", "pandas"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="pipi",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    icon="icon.ico" if __import__("os").path.exists("icon.ico") else None,
)

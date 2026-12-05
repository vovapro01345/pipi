# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

hiddenimports = (
    collect_submodules("textual")
    + collect_submodules("rich")
    + ["pygame", "mutagen", "mutagen.id3", "PIL", "PIL._tkinter_finder",
       "numpy", "requests", "cryptography", "cryptography.fernet",
       "imageio_ffmpeg", "yt_dlp"]
)
datas = collect_data_files("textual") + collect_data_files("rich")
datas += collect_data_files("imageio_ffmpeg")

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
    upx=True,
    console=True,          # ← оставь True для отладки; для релиза можешь False
    disable_windowed_traceback=False,
    icon="icon.ico" if __import__("os").path.exists("icon.ico") else None,
)
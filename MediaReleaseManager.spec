# -*- mode: python ; coding: utf-8 -*-
"""Empacotamento PyInstaller do Media Release Manager (Windows, one-dir).

Uso:
    pyinstaller --clean --noconfirm MediaReleaseManager.spec
ou simplesmente execute empacotar.bat.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve()

# config/defaults.json precisa ir para _MEIPASS/config; resources (ícone etc.) idem.
datas = [(str(ROOT / "config" / "defaults.json"), "config")]
if (ROOT / "resources").is_dir():
    datas.append((str(ROOT / "resources"), "resources"))

# customtkinter carrega temas/fontes JSON em runtime.
datas += collect_data_files("customtkinter")
hiddenimports = collect_submodules("customtkinter")
hiddenimports += ["PIL._tkinter_finder", "PIL.ImageTk"]

# libtorrent é opcional: só inclui se estiver instalado no ambiente de build.
if importlib.util.find_spec("libtorrent") is not None:
    hiddenimports.append("libtorrent")

icon_path = ROOT / "resources" / "icons" / "app.ico"

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "unittest", "tkinter.test", "test"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MediaReleaseManager",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(icon_path) if icon_path.is_file() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="MediaReleaseManager",
)

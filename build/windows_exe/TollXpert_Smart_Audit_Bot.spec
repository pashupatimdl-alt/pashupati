# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for TollXpert_Smart_Audit_Bot.exe (Windows 10/11)."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_all

project_root = Path(SPECPATH).resolve().parents[1]
icon_file = project_root / "assets" / "icons" / "tollxpert_bot.ico"

pw_datas, pw_binaries, pw_hiddenimports = collect_all("playwright")

datas = [
    (str(project_root / "assets"), "assets"),
    (str(project_root / "tests" / "mock_tollxpert_page.html"), "tests"),
] + pw_datas

hiddenimports = [
    "PySide6.QtSvg",
    "playwright.sync_api",
    "cv2",
    "numpy",
    "pytesseract",
    "openpyxl",
    "pandas",
    "sqlite3",
] + pw_hiddenimports

a = Analysis(
    [str(project_root / "main.py")],
    pathex=[str(project_root)],
    binaries=pw_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="TollXpert_Smart_Audit_Bot",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,  # No terminal window in GUI mode
    disable_windowed_traceback=False,
    icon=str(icon_file) if icon_file.exists() else None,
)

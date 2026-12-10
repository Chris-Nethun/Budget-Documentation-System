# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller specification for Budget Documentation System (app 2.0).
Bundles desktop_api.py, backend.py, budget_loader.py, and all required libraries
into dist/backend/desktop_api.exe so the installed Windows app needs no Python.
"""

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

hiddenimports = [
    "backend",
    "budget_loader",
    "msoffcrypto",
    "msoffcrypto.format.ooxml",
    "olefile",
    "cryptography",
    "cryptography.hazmat.backends.openssl",
    "_cffi_backend",
    "openpyxl",
    "openpyxl.cell._writer",
    "pandas",
    "pandas._libs.tslibs.base",
    "docx",
    "docx.oxml",
    "docx2pdf",
    "lxml",
    "lxml.etree",
    "lxml._elementpath",
    "pythoncom",
    "pywintypes",
    "win32com",
    "win32com.client",
    "win32api",
    "win32con",
    "tqdm",
]
hiddenimports += collect_submodules("msoffcrypto")
hiddenimports += collect_submodules("openpyxl")
hiddenimports += collect_submodules("docx")

datas = []
datas += collect_data_files("docx")

excludes = [
    "tkinter",
    "matplotlib",
    "scipy",
    "pytest",
    "IPython",
    "jupyter",
    "notebook",
    "PyQt5",
    "PyQt6",
    "PySide2",
    "PySide6",
]

a = Analysis(
    ["desktop_api.py"],
    pathex=["."],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="desktop_api",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    # console=True keeps stdin/stdout pipes active; Electron spawns with windowsHide: true.
    console=True,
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
    name="backend",
)

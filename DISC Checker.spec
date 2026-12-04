# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['app\\desktop.py'],
    pathex=[],
    binaries=[],
    datas=[('DISC.xlsx', '.'), ('template.JPEG', '.'), ('app\\config\\answer_boxes.json', 'app\\config')],
    hiddenimports=['win32com.client', 'pythoncom', 'PySide6.QtPdf', 'PySide6.QtPdfWidgets', 'PySide6.QtPrintSupport'],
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
    name='DISC Checker',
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
    name='DISC Checker',
)

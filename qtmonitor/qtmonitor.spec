# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec file for qtmonitor
Usage: pyinstaller qtmonitor.spec --clean
"""

import sys
import os
sys.setrecursionlimit(sys.getrecursionlimit() * 5)

from PyInstaller.building.build_main import Analysis, PYZ, EXE, COLLECT

block_cipher = None

base_dir = os.path.abspath(SPECPATH)

# 自动探测 PyQt6 的 Qt 目录，用于强制收集所有 DLL 和插件
pyqt6_dir = None
for p in sys.path:
    qt_candidate = os.path.join(p, 'PyQt6', 'Qt6')
    if os.path.isdir(qt_candidate):
        pyqt6_dir = qt_candidate
        break

binaries = []
if pyqt6_dir:
    qt_bin = os.path.join(pyqt6_dir, 'bin')
    qt_plugins = os.path.join(pyqt6_dir, 'plugins')
    if os.path.isdir(qt_bin):
        binaries.append((qt_bin, 'PyQt6/Qt6/bin'))
    if os.path.isdir(qt_plugins):
        binaries.append((qt_plugins, 'PyQt6/Qt6/plugins'))

a = Analysis(
    ['main.py'],
    pathex=[base_dir],
    binaries=binaries,
    datas=[
        ('styles', 'styles'),
        ('ssl', 'ssl'),
        ('settings.json', '.'),
        ('utils', 'utils'),
        ('data', 'data'),
        ('ui', 'ui'),
        ('widgets', 'widgets'),
    ],
    hiddenimports=[
        'PyQt6.sip',
        'PyQt6.QtCore',
        'PyQt6.QtGui',
        'PyQt6.QtWidgets',
        'pymongo',
        'pymongo.mongo_client',
        'pymongo.auth',
        'pymongo.ssl_support',
        'pymongo.server_api',
        'bson',
        'bson.raw_bson',
        'bson._cbson',
        'redis',
        'cryptography',
        'cffi',
        '_cffi_backend',
        'pandas',
        'numpy',
        'akshare',
        'curl_cffi',
        'websocket',
    ],
    hookspath=[],
    hooksconfig={
        'pyinstaller-hooks-contrib': {
            'collect_all': ['PyQt6'],
        }
    },
    runtime_hooks=[],
    excludes=[
        'matplotlib',
        'tkinter',
        'unittest',
        'pytest',
        'sphinx',
        'IPython',
        'jupyter',
        'notebook',
        'tensorflow',
        'torch',
        'torchvision',
        'torchaudio',
        'keras',
        'sklearn',
        'scipy',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

# 单目录模式（稳定）
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='qtmonitor',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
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
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='qtmonitor',
)

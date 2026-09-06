# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec file for qtmonitor（分发版）
Usage: pyinstaller qtmonitor.spec --clean

代码保护说明：
- Python 源码（data/ ui/ widgets/ utils/）不进入 datas，
  只以编译后的字节码打进 PYZ，dist 目录中不出现 .py 源码文件。
- 敏感文件（.env、ssl/redis.key 私钥、ssl/ca.crt、tests、*.bak）一律不打包。
- 仅携带前端必需资源：样式表、WS 服务端公钥证书、默认配置。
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
        # 只打包运行必需的资源文件，绝不打包 .py 源码和密钥
        ('styles/dark_theme.qss', 'styles'),       # 界面样式表（不带 .bak）
        ('certs/ws/server.crt', 'ssl/ws'),       # WS 服务端公钥证书（真实文件，ssl/ 是本机软链不入库）
        ('settings.json', '.'),                    # 默认配置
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
    # 分发版：不弹出控制台黑窗口（排错时可改回 True）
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
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='qtmonitor',
)

# macOS：打包成 .app 应用包（仅 mac 上构建时生效）
if sys.platform == 'darwin':
    from PyInstaller.building.osx import BUNDLE
    app = BUNDLE(
        coll,
        name='qtmonitor.app',
        icon=None,
        bundle_identifier='com.qtmonitor.app',
        info_plist={
            'NSHighResolutionCapable': 'True',
            'CFBundleShortVersionString': '1.0.0',
        },
    )

# -*- mode: python ; coding: utf-8 -*-
# 构建：python -m PyInstaller "B站缓存合并工具.spec" --noconfirm
#
# 相比旧版的变化：
#   1. 不再整目录打包 Bin（旧版把没用到的 ffprobe.exe 也打进去了，白占 ~38MB）
#   2. 显式排除 numpy（代码里没有任何 import numpy，是构建环境残留）
#   3. 关闭 UPX（省不了多少体积，反而更容易被杀软误报）
#   4. 补上版本信息资源，文件属性页不再是一片空白
#   5. favicon.ico 进包，窗口/任务栏图标和 exe 图标统一

a = Analysis(
    ['BiliMergeTool.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('Bin/ffmpeg.exe', 'bin'),
        ('Bin/yt-dlp.exe', 'bin'),
        ('Bin/DanmakuFactory.exe', 'bin'),
        ('favicon.ico', '.'),
    ],
    hiddenimports=['qrcode'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'numpy', 'numpy.*',
        'pandas', 'scipy', 'matplotlib', 'cv2', 'av', 'faster_whisper', 'ctranslate2',
        'IPython', 'pytest', 'setuptools', 'pip',
        # 运行环境里装了但本程序用不到的包，避免被 hook 收进来白占体积
        'cryptography', 'brotli', 'brotlicffi',
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='B站缓存合并工具',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['favicon.ico'],
    version='version_info.txt',
)

# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: серверный движок WOSB Vault (onefile, windowed).

Сборка:
    pyinstaller --clean --noconfirm WOSB_Vault_Server.spec
"""

a = Analysis(
    ['app.py'],
    pathex=['.'],
    binaries=[],
    datas=[('www', 'www'), ('models', 'models')],
    hiddenimports=[
        'app', 'llm_providers', 'onnx_engine', 'wosb_auth',
        'requests', 'urllib3', 'certifi',
        'fastapi', 'starlette', 'uvicorn',
        'uvicorn.logging', 'uvicorn.loops', 'uvicorn.loops.auto',
        'uvicorn.protocols', 'uvicorn.protocols.http', 'uvicorn.protocols.http.auto',
        'uvicorn.protocols.websockets', 'uvicorn.protocols.websockets.auto',
        'uvicorn.lifespan', 'uvicorn.lifespan.on',
        'onnxruntime', 'tokenizers', 'numpy',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'torch', 'torchvision', 'tensorflow', 'transformers',
        'scipy', 'matplotlib', 'pandas', 'sklearn',
        'tkinter', 'PIL', 'PyQt5', 'PySide6',
        'IPython', 'jupyter', 'notebook', 'pytest',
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
    name='WOSB_Vault_Server',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

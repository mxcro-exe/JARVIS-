# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller one-folder build specification for JARVIS Desktop AI."""

import os
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

datas = [
    (os.path.join(ROOT, "config.yaml"), "."),
    (os.path.join(ROOT, "plugins"), "plugins"),
    (os.path.join(ROOT, "README.md"), "."),
    (os.path.join(ROOT, "install_ollama.ps1"), "."),
    (os.path.join(ROOT, "setup_voice.ps1"), "."),
]
for pkg in ("openwakeword", "piper", "rapidocr_onnxruntime", "mediapipe", "faster_whisper", "certifi"):
    try:
        datas += collect_data_files(pkg)
    except Exception:
        pass

hiddenimports = [
    "jarvis",
    "jarvis.core",
    "jarvis.brain",
    "jarvis.audio",
    "jarvis.tools",
    "jarvis.tools.android",
    "jarvis.plugins",
    "jarvis.ui",
    "pycaw",
    "comtypes",
    "win32com.client",
    "keyring.backends.Windows",
    "pywinauto",
    "ddgs",
    "trafilatura",
    "adbutils",
    "googleapiclient",
    "google_auth_oauthlib",
    "httpx",
    "httpcore",
    "h11",
    "pygame",
]
for pkg in ("jarvis", "faster_whisper", "openwakeword", "piper"):
    try:
        hiddenimports += collect_submodules(pkg)
    except Exception:
        pass

a = Analysis(
    [os.path.join(ROOT, "jarvis_app.py")],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[os.path.join(ROOT, "packaging", "hooks")],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "torch", "pandas", "seaborn",
        "PySide6.QtWebEngine", "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
        "selenium", "playwright",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Jarvis",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Jarvis",
)

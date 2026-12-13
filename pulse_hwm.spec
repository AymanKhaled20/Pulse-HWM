# -*- mode: python ; coding: utf-8 -*-
# Pulse-HWM — PyInstaller spec (onedir, windowed)
# Build:  .venv\Scripts\pyinstaller.exe pulse_hwm.spec

import os
from glob import glob
from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs, collect_data_files

# certifi's cacert.pem MUST be bundled: httpx builds its SSL context from
# certifi.where() at startup — if the file is missing the app crashes with
# FileNotFoundError before the window opens.
certifi_datas = collect_data_files("certifi")

datas = [
    ("pulse_hwm\\assets\\fonts", "pulse_hwm\\assets\\fonts"),
    ("pulse_hwm\\assets\\icons", "pulse_hwm\\assets\\icons"),
    ("pulse_hwm\\assets\\openrgb", "pulse_hwm\\assets\\openrgb"),
    ("pulse_hwm\\ui\\theme.qss", "pulse_hwm\\ui"),
    # licence notices must travel WITH the binaries we redistribute (MIT
    # for Pulse itself, MPL-2.0 for LibreHardwareMonitorLib, and the
    # third-party credits); font licences ship inside assets\fonts
    ("LICENSE", "licenses"),
    ("THIRD_PARTY.md", "licenses"),
    ("pulse_hwm\\assets\\lhm\\MPL-2.0.txt", "licenses"),
] + certifi_datas
if os.path.isdir("pulse_hwm\\assets\\lhm_runtime"):
    datas.append(("pulse_hwm\\assets\\lhm_runtime", "lhm_runtime"))

# pythonnet / .NET Framework runtime needs its native bootstrap pieces
clr_datas, clr_binaries, clr_hidden = collect_all("clr_loader")
py_datas, py_binaries, py_hidden = collect_all("pythonnet")
datas = datas + clr_datas + py_datas
extra_binaries = []
for entry in clr_binaries + py_binaries:
    if len(entry) == 2:
        extra_binaries.append((entry[0], entry[1], "BINARY"))
    else:
        extra_binaries.append(tuple(entry))
hiddenimports = [
    "wmi",
    "httpx",
    "win32api",
    "win32con",
    "pywintypes",
    "winotify",
    "pynvml",
    "psutil",
    "httpx",
    "dotenv",
    "pyqtgraph",
    "clr",
    "clr_loader",
    "pythonnet",
] + clr_hidden + py_hidden

a = Analysis(
    ["pulse_hwm\\__main__.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # nothing in Pulse (or pyqtgraph's import path) uses these; PyInstaller
    # only drags them in through optional imports of other packages
    excludes=[
        "tkinter",
        "pyqtgraph.opengl",
        "pyqtgraph.examples",
        "PIL",
        "yaml",
        "click",
        "tomli",
        "setuptools",
        "pythonwin",
        "win32ui",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtPdf",
    ],
    noarchive=False,
    optimize=1,
)

# Size trim (~60 MB). Each pattern is a Qt piece the app never loads:
#   * opengl32sw.dll: software OpenGL fallback; Pulse draws with QPainter
#   * Qml/Quick/Pdf/VirtualKeyboard: pulled in only by the virtual-keyboard
#     and PDF image plugins, which a desktop monitor has no use for
#   * translations: Qt's own UI strings; Pulse's UI is English only
#   * dxcompiler/dxil: Direct3D shader compiler next to OpenRGB.exe; the
#     headless --server never renders (verified: detection identical)
_UNUSED = (
    "opengl32sw.dll",
    "qt6qml",
    "qt6quick",
    "qt6pdf",
    "qt6virtualkeyboard",
    "qtvirtualkeyboardplugin",
    "qpdf.dll",
    "pyside6\\translations",
    "dxcompiler.dll",
    "dxil.dll",
)


def _keep(entry) -> bool:
    dest, src = entry[0].lower(), str(entry[1]).lower()
    if any(pattern in dest for pattern in _UNUSED):
        return False
    # PyInstaller scans OpenRGB.exe's imports and copies its Qt/libusb DLLs
    # a SECOND time into the bundle root. OpenRGB only loads the copies
    # beside itself, and a stray Qt6Core.dll at the root risks shadowing
    # PySide6's own Qt build, so the root duplicates are dropped.
    if "assets\\openrgb" in src and not dest.startswith("pulse_hwm"):
        return False
    return True


a.binaries = [entry for entry in a.binaries if _keep(entry)]
a.datas = [entry for entry in a.datas if _keep(entry)]
pyz = PYZ(a.pure)

binaries = a.binaries + extra_binaries

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PulseHWM",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="pulse_hwm\\assets\\icons\\pulse.ico",
)
coll = COLLECT(
    exe,
    binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="PulseHWM",
)

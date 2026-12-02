# PyInstaller spec for Friday. Build with:  uv run --group build pyinstaller packaging/friday.spec --noconfirm
# Produces dist/Friday/ (Linux, Windows) or dist/Friday.app (macOS).
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).parent
IS_LINUX = sys.platform.startswith("linux")
IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform == "win32"

try:
    from friday._version import version as VERSION
except ImportError:
    VERSION = "0.0.0"

datas = [
    (str(ROOT / "friday" / "overlay" / "*.qml"), "friday/overlay"),
    (str(ROOT / "friday" / "default_config.toml"), "friday"),
    (str(ROOT / "friday" / "default.env"), "friday"),
    (str(ROOT / "LICENSE"), "."),  # the GPL requires the licence text to travel with the program
]
binaries = []
hiddenimports = collect_submodules("friday") + collect_submodules("pynput") + collect_submodules("openai")

# Packages that ship data files or native libraries PyInstaller can't discover by itself
# (Whisper's VAD model, Piper's espeak data, ONNX / CTranslate2 runtimes, PortAudio on Windows/macOS).
for package in ("faster_whisper", "piper", "ctranslate2", "onnxruntime", "tokenizers", "_sounddevice_data", "certifi",
                "kokoro_onnx", "espeakng_loader", "phonemizer", "language_tags", "segments", "csvw",
                "ddgs", "primp", "lxml"):
    try:
        d, b, h = collect_all(package)
    except Exception:
        continue  # not installed on this platform
    datas += d
    binaries += b
    hiddenimports += h
if IS_WIN:
    hiddenimports += collect_submodules("pycaw") + ["comtypes.stream"]

# Qt ships far more than a QML HUD needs (the web engine alone is ~200 MB). Drop what Friday never loads.
UNUSED_QT = (
    "WebEngine", "Quick3D", "Qt3D", "Charts", "DataVisualization", "Pdf", "Graphs", "Location", "Positioning",
    "Sensors", "Bluetooth", "Nfc", "SerialPort", "Sql", "RemoteObjects", "Scxml", "SpatialAudio", "Multimedia",
    "TextToSpeech", "WebChannel", "WebSockets", "WebView", "Designer", "Qt6Help", "VirtualKeyboard", "QuickTest",
    "Qt5Compat", "HttpServer", "NetworkAuth", "Lottie", "translations",
)


# Piper bundles Hebrew and Arabic helper models (~25 MB) that English voices never load.
UNUSED_DATA = ("piper/hebrew/nakdimon.onnx", "piper/tashkeel/model.onnx")


def keep(entry):
    name = entry[0].lower().replace("\\", "/")
    if any(part.lower() in name for part in UNUSED_DATA):
        return False
    # Only filter inside PySide6's own folder, so e.g. Python's sqlite3 isn't caught by "Sql".
    return not ("pyside6/" in name and any(part.lower() in name for part in UNUSED_QT))


a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    # "av" (video decoding, ~125 MB) is only used by faster-whisper to decode audio *files*; Friday passes
    # arrays, so packaged builds use a stub (see packaging/entry.py).
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "PyInstaller", "PySide6.QtWidgets", "PySide6.QtTest", "av"],
    noarchive=False,
)
a.binaries = [e for e in a.binaries if keep(e)]
a.datas = [e for e in a.datas if keep(e)]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Friday",
    console=IS_LINUX,          # Linux runs from menus and terminals; Windows/macOS are windowed apps
    icon=str(ROOT / "packaging" / "icon.png"),
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="Friday")

if IS_MAC:
    app = BUNDLE(
        coll,
        name="Friday.app",
        icon=str(ROOT / "packaging" / "icon.png"),
        bundle_identifier="com.friday.assistant",
        version=VERSION,
        info_plist={
            "CFBundleName": "Friday",
            "CFBundleDisplayName": "Friday",
            "CFBundleShortVersionString": VERSION,
            "NSHighResolutionCapable": True,
            "NSMicrophoneUsageDescription": "Friday listens for your voice commands.",
            "NSHumanReadableCopyright": "Friday contributors. Licensed under the GNU GPL v3 or later.",
        },
    )

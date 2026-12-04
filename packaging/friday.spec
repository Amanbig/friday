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
hiddenimports = collect_submodules("friday") + collect_submodules("openai")
# The MCP client is imported lazily. Skip its command-line tools: they exit on import without the [cli] extra.
hiddenimports += collect_submodules("mcp", filter=lambda name: not name.startswith("mcp.cli") and "__main__" not in name)
hiddenimports += collect_submodules("mcp_types")
# pynput picks its backend at run time. collect_submodules() finds modules by importing them, and the X11 backend
# can't be imported on a build machine without a display, so it was silently left out ("No module named
# 'pynput.keyboard._xorg'"). Name each platform's backend explicitly instead.
hiddenimports += ["pynput", "pynput.keyboard", "pynput.mouse", "pynput._util"]
if IS_LINUX:
    hiddenimports += ["pynput._util.xorg", "pynput._util.xorg_keysyms", "pynput.keyboard._xorg", "pynput.mouse._xorg"]
    hiddenimports += collect_submodules("Xlib")
elif IS_WIN:
    hiddenimports += ["pynput._util.win32", "pynput._util.win32_vks", "pynput.keyboard._win32", "pynput.mouse._win32"]
elif IS_MAC:
    hiddenimports += ["pynput._util.darwin", "pynput._util.darwin_vks", "pynput.keyboard._darwin", "pynput.mouse._darwin"]

# Packages that ship data files or native libraries PyInstaller can't discover by itself
# (Whisper's VAD model, Piper's espeak data, ONNX / CTranslate2 runtimes, PortAudio on Windows/macOS).
for package in ("faster_whisper", "piper", "ctranslate2", "onnxruntime", "tokenizers", "_sounddevice_data", "certifi",
                "kokoro_onnx", "espeakng_loader", "phonemizer", "language_tags", "segments", "csvw",
                "ddgs", "primp", "lxml", "jsonschema_specifications"):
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
    # Control styles other than Basic (the only one Friday loads), dialogs, Qt 3D and other unused Quick parts.
    "Controls2Imagine", "Controls/Imagine", "Controls2Material", "Controls/Material", "Controls2Universal",
    "Controls/Universal", "Controls2Fusion", "Controls/Fusion", "Controls2FluentWinUI3", "Controls/FluentWinUI3",
    "Controls2IOS", "Controls/iOS", "Controls2MacOS", "Controls/macOS", "Controls2Windows", "Controls/Windows",
    "LabsStyleKit", "labs/StyleKit", "QuickDialogs2", "QtQuick/Dialogs", "3DRender", "3DCore", "3DInput", "3DLogic",
    "3DAnimation", "3DExtras", "3DQuick", "Qt6Test", "QtTest", "StateMachine", "QuickParticles", "QtQuick/Particles",
    "QuickTimeline", "QtQuick/Timeline", "VectorImage", "ShapesDesignHelpers", "WaylandCompositor", "QtWayland/Compositor",
    # Plugins for modules Friday never imports, whose own dependencies are excluded above.
    "LocalStorage", "Scene3D", "Scene2D", "Controls2Native", "Controls/Native",
    # The GTK theme plugin pulls in GTK, cairo and pango (16 MB); Friday has its own style.
    "libqgtk3",
)


# Piper bundles Hebrew and Arabic helper models (~25 MB) that English voices never load.
UNUSED_DATA = ("piper/hebrew/nakdimon.onnx", "piper/tashkeel/model.onnx")


# Libraries only the GTK theme plugin needs. PyInstaller collects a dropped plugin's dependencies anyway and puts
# them at the top of the bundle, so they are removed by name too. Nothing else in the bundle links to them.
GTK_ONLY = ("libgtk-3", "libgdk-3", "libgdk_pixbuf", "libcairo", "libpango", "libatk-1", "libatk-bridge", "libatspi",
            "libepoxy")


def keep(entry):
    name = entry[0].lower().replace("\\", "/")
    base = name.rsplit("/", 1)[-1]
    if any(part.lower() in name for part in UNUSED_DATA) or base.startswith(GTK_ONLY):
        return False
    # Qt parts: inside PySide6's folder, or Qt libraries collected at the top as dependencies. (Matching only
    # these keeps e.g. Python's sqlite3 from being caught by "Sql".)
    is_qt = "pyside6/" in name or base.startswith(("libqt6", "qt6")) or ".framework" in name
    return not (is_qt and any(part.lower() in name for part in UNUSED_QT))


a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    # "av" (video decoding, ~125 MB) is only used by faster-whisper to decode audio *files*; Friday passes
    # arrays, so packaged builds use a stub (see packaging/entry.py).
    # hf_xet only speeds up model downloads (11 MB); without it they use plain HTTPS (see packaging/entry.py).
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "PyInstaller", "PySide6.QtWidgets", "PySide6.QtTest", "av",
              "hf_xet"],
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

"""Entry point for packaged builds (PyInstaller)."""
import sys
import types

if getattr(sys, "frozen", False):
    import os

    # The download accelerator hf_xet is left out of the bundle; tell huggingface_hub to use plain HTTPS.
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    # faster-whisper imports `av` at module level but only uses it to decode audio files, which Friday
    # never does (it passes numpy arrays). The real package is left out of the bundle to save ~125 MB.
    try:
        import av  # noqa: F401
    except ImportError:
        sys.modules["av"] = types.ModuleType("av")

from friday.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())

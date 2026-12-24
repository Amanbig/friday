"""Shared fixtures: every test gets its own empty config and data folders."""
import os

import pytest

for _name in ("GROQ_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY", "GEMINI_API_KEY",
              "FRIDAY_PROVIDER", "FRIDAY_MODEL", "FRIDAY_FAST_MODEL", "FRIDAY_VISION_MODEL"):
    os.environ.pop(_name, None)


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Point Friday at throwaway folders so tests never touch the real config, data or autostart."""
    monkeypatch.setenv("FRIDAY_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("FRIDAY_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    for name in ("GROQ_API_KEY", "FRIDAY_PROVIDER", "FRIDAY_MODEL", "FRIDAY_FAST_MODEL", "FRIDAY_VISION_MODEL"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def _real_files():
    """The user's real config and data files (as they were before any test changed the environment)."""
    import platformdirs
    from pathlib import Path

    config = Path(platformdirs.user_config_dir("friday", appauthor=False))
    data = Path(platformdirs.user_data_dir("friday", appauthor=False))
    return [config / "config.toml", config / ".env", data / "logs" / "audit.jsonl", data / "memory" / "friday.db"]


def _stamp():
    return {str(p): (p.stat().st_mtime_ns if p.exists() else None) for p in _real_files()}


_BEFORE = _stamp()


def pytest_sessionfinish(session, exitstatus):
    changed = [p for p, t in _stamp().items() if _BEFORE.get(p) != t]
    if changed:
        session.exitstatus = 1
        print("\nERROR: tests changed the user's real files: " + ", ".join(changed))

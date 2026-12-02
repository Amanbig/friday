"""Shared fixtures: every test gets its own empty config and data folders."""
import os

import pytest

for _name in ("GROQ_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY", "GEMINI_API_KEY",
              "FRIDAY_PROVIDER", "FRIDAY_MODEL", "FRIDAY_VISION_MODEL"):
    os.environ.pop(_name, None)


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Point Friday at throwaway folders so tests never touch the real config, data or autostart."""
    monkeypatch.setenv("FRIDAY_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("FRIDAY_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    for name in ("GROQ_API_KEY", "FRIDAY_PROVIDER", "FRIDAY_MODEL", "FRIDAY_VISION_MODEL"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path

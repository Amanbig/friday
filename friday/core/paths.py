"""Where Friday keeps its files, using each OS's normal location (via platformdirs).

Linux:   ~/.config/friday and ~/.local/share/friday (XDG)
macOS:   ~/Library/Application Support/friday
Windows: %LOCALAPPDATA%\\friday

Inside the config folder: config.toml (settings), .env (API keys). Inside the data folder:
      memory/friday.db   facts, rated requests, skills
      logs/              audit.jsonl, friday.log
      tools/             tools Friday wrote (its own private git repo)
      models/piper/      text-to-speech voices

Override with FRIDAY_CONFIG_DIR / FRIDAY_DATA_DIR (useful for tests or a portable install).
"""
from __future__ import annotations

import os
from pathlib import Path

import platformdirs


def _base(env_override: str, per_os_dir) -> Path:
    if os.environ.get(env_override):
        return Path(os.environ[env_override]).expanduser()
    return Path(per_os_dir("friday", appauthor=False))


def config_dir() -> Path:
    return _base("FRIDAY_CONFIG_DIR", platformdirs.user_config_dir)


def data_dir() -> Path:
    return _base("FRIDAY_DATA_DIR", platformdirs.user_data_dir)


def config_file() -> Path:
    return config_dir() / "config.toml"


def env_file() -> Path:
    return config_dir() / ".env"


def db_path() -> Path:
    return data_dir() / "memory" / "friday.db"


def logs_dir() -> Path:
    return data_dir() / "logs"


def audit_log() -> Path:
    return logs_dir() / "audit.jsonl"


def tools_dir() -> Path:
    return data_dir() / "tools"


def models_dir() -> Path:
    return data_dir() / "models"

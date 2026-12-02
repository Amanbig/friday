"""Where Friday keeps its files, following the XDG layout used by most CLI tools.

  ~/.config/friday/   config.toml (settings), .env (API keys)
  ~/.local/share/friday/
      memory/friday.db   facts, rated requests, skills
      logs/              audit.jsonl, friday.log
      tools/             tools Friday wrote (its own private git repo)
      models/piper/      text-to-speech voices

Override with FRIDAY_CONFIG_DIR / FRIDAY_DATA_DIR (useful for tests or a portable install).
"""
from __future__ import annotations

import os
from pathlib import Path


def _base(env_override: str, xdg_var: str, fallback: str) -> Path:
    if os.environ.get(env_override):
        return Path(os.environ[env_override]).expanduser()
    root = os.environ.get(xdg_var) or str(Path.home() / fallback)
    return Path(root) / "friday"


def config_dir() -> Path:
    return _base("FRIDAY_CONFIG_DIR", "XDG_CONFIG_HOME", ".config")


def data_dir() -> Path:
    return _base("FRIDAY_DATA_DIR", "XDG_DATA_HOME", ".local/share")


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

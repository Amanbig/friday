"""Read and change the user's settings (what the Settings window uses).

Values are written back to ~/.config/friday/config.toml (comments are preserved) and API keys
to ~/.config/friday/.env (mode 600).
"""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

import tomlkit

from friday.core import config, paths


def get_state() -> dict:
    """Everything the Settings window shows."""
    config.load_env()
    data = config.read_config()
    providers = {}
    for name, p in data.get("providers", {}).items():
        key_env = p.get("api_key_env", "")
        providers[name] = {
            "model": p.get("model", ""),
            "vision_model": p.get("vision_model", ""),
            "api_key_env": key_env,
            "has_key": bool(key_env and os.environ.get(key_env)),
            "base_url": p.get("base_url", ""),
        }
    return {
        "provider": data["llm"]["provider"],
        "providers": providers,
        "provider_names": list(providers),
        "hotkey": data.get("control", {}).get("stop_hotkey", ""),
        "config_file": str(paths.config_file()),
        "data_dir": str(paths.data_dir()),
    }


def _validate_hotkey(combo: str) -> str | None:
    try:
        from pynput import keyboard

        keyboard.HotKey.parse(combo)
    except ValueError:
        return "That hotkey isn't valid. Use a format like <ctrl>+<shift>+<f12>."
    except ImportError:
        pass  # can't check; the listener will report if it fails
    return None


def _write_atomic(path: Path, text: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _set_env_var(name: str, value: str) -> None:
    """Set NAME=value in the .env file, replacing an existing or commented-out line."""
    path = paths.env_file()
    lines = path.read_text().splitlines() if path.exists() else []
    out, done = [], False
    for line in lines:
        if line.strip().lstrip("#").strip().startswith(name + "="):
            if not done:
                out.append(f"{name}={value}")
                done = True
            continue
        out.append(line)
    if not done:
        out.append(f"{name}={value}")
    _write_atomic(path, "\n".join(out) + "\n", mode=0o600)
    os.environ[name] = value  # take effect now (real env was set by load_env with setdefault)


def save(provider: str, model: str, vision_model: str, api_key: str, hotkey: str) -> tuple[bool, str]:
    """Validate and store settings. Returns (ok, message)."""
    config.ensure_user_files()
    path = paths.config_file()
    doc = tomlkit.parse(path.read_text())
    provider, model, vision_model = provider.strip(), model.strip(), vision_model.strip()
    api_key, hotkey = api_key.strip(), hotkey.strip()

    if provider not in doc.get("providers", {}):
        return False, f"Unknown provider '{provider}'."
    if not model:
        return False, "The model name can't be empty."
    section = doc["providers"][provider]
    key_env = str(section.get("api_key_env", ""))
    if api_key and re.search(r"\s|[\"']", api_key):
        return False, "The API key can't contain spaces or quotes."
    config.load_env()
    if key_env and not api_key and not os.environ.get(key_env):
        return False, f"{provider} needs an API key."
    if hotkey:
        error = _validate_hotkey(hotkey)
        if error:
            return False, error

    doc["llm"]["provider"] = provider
    section["model"] = model
    section["vision_model"] = vision_model
    if hotkey:
        if "control" not in doc:
            doc["control"] = tomlkit.table()
        doc["control"]["stop_hotkey"] = hotkey
    _write_atomic(path, tomlkit.dumps(doc))
    if api_key and key_env:
        _set_env_var(key_env, api_key)

    overridden = [v for v in ("FRIDAY_PROVIDER", "FRIDAY_MODEL", "FRIDAY_VISION_MODEL") if os.environ.get(v)]
    if overridden:
        return True, f"Saved, but {', '.join(overridden)} is set in your environment and still takes priority."
    return True, "Saved."

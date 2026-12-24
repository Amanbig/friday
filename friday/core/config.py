"""Load the user's config (~/.config/friday/config.toml) and resolve the active LLM provider."""
from __future__ import annotations

import os
import shutil
import tomllib
from dataclasses import dataclass
from pathlib import Path

from friday.core import paths, personality

PACKAGE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = PACKAGE_DIR / "default_config.toml"
DEFAULT_ENV = PACKAGE_DIR / "default.env"


@dataclass
class LLMConfig:
    provider: str
    base_url: str
    model: str
    api_key: str
    max_tool_rounds: int
    vision_model: str = ""
    system_prompt: str = ""  # empty = use the built-in prompt
    address_as: str = "sir"
    personality: str = ""  # the personality part of the system prompt (personality.section)
    stream: bool = True    # speak replies while they are still being written
    tool_routing: bool = True  # send core + relevant tools instead of every tool schema each call
    tool_top_k: int = 8        # max extra routed tools beyond the core set
    model_routing: bool = True # route simple turns to fast_model when configured
    fast_model: str = ""       # optional cheaper/faster model for simple single-intent turns
    max_turn_tokens: int = 0   # optional per-turn total token cap (0 = unlimited)
    assistant_name: str = "F.R.I.D.A.Y"  # HUD & prompt identity name (app itself stays Friday)


def ensure_user_files() -> None:
    """Create config.toml and .env from the packaged templates on first run, and add new providers later."""
    for target, template in ((paths.config_file(), DEFAULT_CONFIG), (paths.env_file(), DEFAULT_ENV)):
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(template, target)
            if target.name == ".env":
                target.chmod(0o600)  # holds API keys
    _add_new_providers()


_checked_providers = False

# Defaults that providers have retired. A user's value is only replaced if it is still the old default,
# so models the user picked themselves are never touched.
RETIRED_DEFAULTS = {
    "groq": {"model": ("llama-3.3-70b-versatile", "openai/gpt-oss-120b"),
             "vision_model": ("meta-llama/llama-4-scout-17b-16e-instruct", "qwen/qwen3.8-27b")},
    "openrouter": {"model": ("anthropic/claude-3.5-haiku", "anthropic/claude-haiku-4.5"),
                   "vision_model": ("anthropic/claude-3.5-haiku", "anthropic/claude-haiku-4.5")},
    "gemini": {"model": ("gemini-2.0-flash", "gemini-2.5-flash"), "vision_model": ("gemini-2.0-flash", "gemini-2.5-flash")},
    "deepseek": {"model": ("deepseek-chat", "deepseek-flash")},
}


def _add_new_providers() -> None:
    """Providers added in a newer version appear in the user's config, and retired default models are replaced.
    Only missing sections and untouched old defaults are changed; nothing the user chose."""
    global _checked_providers
    if _checked_providers:
        return
    _checked_providers = True
    try:
        import tomlkit

        path = paths.config_file()
        doc = tomlkit.parse(path.read_text(encoding="utf-8"))
        defaults = tomlkit.parse(DEFAULT_CONFIG.read_text(encoding="utf-8"))
        mine = doc.setdefault("providers", tomlkit.table(is_super_table=True))
        missing = [name for name in defaults["providers"] if name not in mine]
        changed = bool(missing)
        for name in missing:
            mine[name] = defaults["providers"][name]
        for name, fields in RETIRED_DEFAULTS.items():
            for field, (old, new) in fields.items():
                if name in mine and str(mine[name].get(field, "")) == old:
                    mine[name][field] = new
                    changed = True
        if not changed:
            return
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(tomlkit.dumps(doc), encoding="utf-8")
        tmp.replace(path)
    except Exception:  # a hand-edited file we can't parse: leave it alone, read_config will report it
        pass


def load_env() -> None:
    """Read KEY=VALUE lines from the user's .env into os.environ (real environment wins)."""
    ensure_user_files()
    for line in paths.env_file().read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and value:
            os.environ.setdefault(key, value)


def read_config(path: Path | None = None) -> dict:
    """Parse the user's config.toml, creating it from the template if it doesn't exist."""
    ensure_user_files()
    with open(path or paths.config_file(), "rb") as f:
        return tomllib.load(f)


def load_llm_config(path: Path | None = None) -> LLMConfig:
    load_env()
    data = read_config(path)
    llm = data["llm"]
    # FRIDAY_PROVIDER lets you switch without editing the file.
    name = os.environ.get("FRIDAY_PROVIDER", llm["provider"])
    try:
        p = data["providers"][name]
    except KeyError:
        raise SystemExit(f"Unknown provider '{name}' in {paths.config_file()}") from None
    key_env = p.get("api_key_env", "")
    api_key = os.environ.get(key_env, "") if key_env else "not-needed"
    if key_env and not api_key:
        raise SystemExit(
            f"Provider '{name}' needs {key_env}. Add it in Settings (right-click the HUD) "
            f"or in {paths.env_file()}."
        )
    return LLMConfig(
        provider=name,
        base_url=p["base_url"],
        model=os.environ.get("FRIDAY_MODEL", p["model"]),
        api_key=api_key,
        max_tool_rounds=int(llm.get("max_tool_rounds", 8)),
        stream=bool(llm.get("stream", True)),
        system_prompt=str(llm.get("system_prompt", "")).strip(),
        address_as=str(voice_settings(data)["address_as"]),
        personality=personality.section(personality_settings(data), str(voice_settings(data)["address_as"])),
        vision_model=os.environ.get("FRIDAY_VISION_MODEL", p.get("vision_model", "")),
        tool_routing=bool(llm.get("tool_routing", True)),
        tool_top_k=max(0, int(llm.get("tool_top_k", 8))),
        model_routing=bool(llm.get("model_routing", True)),
        fast_model=os.environ.get("FRIDAY_FAST_MODEL", str(p.get("fast_model") or llm.get("fast_model") or "")).strip(),
        max_turn_tokens=max(0, int(llm.get("max_turn_tokens", 0))),
        assistant_name=str(ui_settings(data).get("assistant_name", "F.R.I.D.A.Y")).strip() or "F.R.I.D.A.Y",
    )


STOP_HOTKEY = "<ctrl>+<shift>+<f12>"
TEXT_BAR_MODES = ("always", "hotkey", "hidden")
HUD_STYLES = ("reactor", "orb", "compact", "minimal")
VOICE_DEFAULTS = {
    "stt_model": "base.en",      # speech recognition (faster-whisper model name)
    "stt_language": "en",        # "en" or "auto"
    "tts_voice": "en_GB-jenny_dioco-medium",   # female; male voices are in Settings
    "wake_words": ["friday", "fry day", "fri day"],
    "speak_replies": True,
    "tts_speed": 1.0,            # 1.0 = normal
    "tts_engine": "piper",       # piper (fast, small) | kokoro (more natural, ~350 MB)
    "kokoro_voice": "bf_emma",   # used when tts_engine = "kokoro"
    "address_as": "sir",         # how Friday greets you; empty = no name
    "input_device": "",          # microphone name; empty = system default
    "barge_in": True,            # saying "Friday" (or "stop") while she talks makes her stop
    "output_device": "",         # speaker name; empty = system default
}
UI_DEFAULTS = {
    "text_bar": "always",
    "text_bar_hotkey": "<ctrl>+<shift>+<f9>",
    "hud_style": "reactor",
    "assistant_name": "F.R.I.D.A.Y",
    "show_name": True,
    "show_state": True,
    "show_usage": True,
    "show_transcript": True,
}


def voice_settings(data: dict | None = None) -> dict:
    """Voice options from config.toml, with defaults for anything missing."""
    data = data if data is not None else read_config()
    return {**VOICE_DEFAULTS, **dict(data.get("voice", {}))}


def ui_settings(data: dict | None = None) -> dict:
    data = data if data is not None else read_config()
    return {**UI_DEFAULTS, **dict(data.get("ui", {}))}


def personality_settings(data: dict | None = None) -> dict:
    data = data if data is not None else read_config()
    return {**personality.DEFAULTS, **dict(data.get("personality", {}))}


def stop_hotkey(data: dict | None = None) -> str:
    data = data if data is not None else read_config()
    return data.get("control", {}).get("stop_hotkey", STOP_HOTKEY)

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

from friday import assets, autostart
from friday.core import audio, config, desktop, mcp_client, paths, personality, tts_engines, updates
from friday.core.prompt import DEFAULT_SYSTEM_PROMPT

STT_MODELS = ["tiny.en", "base.en", "small.en", "medium.en", "tiny", "base", "small", "medium"]
STT_LANGUAGES = ["en", "auto"]
# Voices offered in the picker (any valid Piper voice id can also be typed in).
SUGGESTED_VOICES = [
    # female
    "en_GB-jenny_dioco-medium", "en_GB-alba-medium", "en_US-amy-medium", "en_US-lessac-medium",
    # male
    "en_GB-alan-medium", "en_GB-northern_english_male-medium", "en_US-ryan-medium", "en_US-joe-medium",
]
MAX_PROMPT_CHARS = 8000


def get_state() -> dict:
    """Everything the Settings window shows."""
    config.load_env()
    data = config.read_config()
    providers = {}
    for name, p in data.get("providers", {}).items():
        key_env = p.get("api_key_env", "")
        providers[name] = {
            "model": p.get("model", ""),
            "fast_model": p.get("fast_model", ""),
            "vision_model": p.get("vision_model", ""),
            "api_key_env": key_env,
            "has_key": bool(key_env and os.environ.get(key_env)),
            "base_url": p.get("base_url", ""),
        }
    llm, voice, ui = data["llm"], config.voice_settings(data), config.ui_settings(data)
    installed = assets.installed_voices()
    return {
        "provider": llm["provider"],
        "providers": providers,
        "provider_names": list(providers),
        "system_prompt": str(llm.get("system_prompt", "")).strip() or DEFAULT_SYSTEM_PROMPT,
        "default_system_prompt": DEFAULT_SYSTEM_PROMPT,
        "max_tool_rounds": int(llm.get("max_tool_rounds", 8)),
        "tool_routing": bool(llm.get("tool_routing", True)),
        "tool_top_k": int(llm.get("tool_top_k", 8)),
        "model_routing": bool(llm.get("model_routing", True)),
        "max_turn_tokens": int(llm.get("max_turn_tokens", 0)),
        "stop_hotkey": config.stop_hotkey(data),
        "shell_confirm": data.get("control", {}).get("shell_confirm", "risky"),
        **_personality_state(data),
        "search_engine": data.get("web", {}).get("search_engine", "auto"),
        "text_bar": ui["text_bar"],
        "text_bar_hotkey": ui["text_bar_hotkey"],
        "hud_style": ui["hud_style"] if ui["hud_style"] in config.HUD_STYLES else "reactor",
        "hud_styles": list(config.HUD_STYLES),
        "assistant_name": str(ui.get("assistant_name", "F.R.I.D.A.Y")),
        "show_name": bool(ui.get("show_name", True)),
        "show_state": bool(ui.get("show_state", True)),
        "show_usage": bool(ui.get("show_usage", True)),
        "show_transcript": bool(ui.get("show_transcript", True)),
        "stt_model": voice["stt_model"],
        "stt_language": voice["stt_language"],
        "tts_voice": voice["tts_voice"],
        "wake_words": list(voice["wake_words"]),
        "speak_replies": bool(voice["speak_replies"]),
        "tts_speed": float(voice["tts_speed"]),
        "tts_engine": voice["tts_engine"],
        "kokoro_voice": voice["kokoro_voice"],
        "kokoro_voices": tts_engines.KOKORO_VOICES,
        "kokoro_installed": assets.kokoro_installed(),
        "kokoro_download_mb": assets.KOKORO_DOWNLOAD_MB,
        "address_as": str(voice["address_as"]),
        "input_device": voice["input_device"],
        "barge_in": bool(voice["barge_in"]),
        "output_device": voice["output_device"],
        "input_devices": audio.list_devices("input"),
        "output_devices": audio.list_devices("output"),
        "autostart": autostart.is_enabled(),
        "update_check": bool(updates.settings(data)["check"]),
        "active_window": bool(desktop.settings(data)["active_window"]),
        "computer_enabled": bool(_computer_settings(data)["enabled"]),
        "computer_confirm": _computer_settings(data)["confirm"],
        "prefer_accessibility": bool(_computer_settings(data).get("prefer_accessibility", True)),
        "update": updates.pending() or {},
        "mcp_servers": mcp_state(data),
        "mcp_confirm_modes": list(mcp_client.CONFIRM_MODES),
        "stt_models": STT_MODELS,
        "stt_languages": STT_LANGUAGES,
        "text_bar_modes": list(config.TEXT_BAR_MODES),
        "voices": installed + [v for v in SUGGESTED_VOICES if v not in installed],
        "installed_voices": installed,
        "config_file": str(paths.config_file()),
        "data_dir": str(paths.data_dir()),
    }


# Model ids that are clearly not chat models (embeddings, speech, images, moderation...).
_NOT_CHAT = re.compile(r"embed|whisper|tts|dall-e|moderation|transcribe|realtime|audio|image|rerank|guard|davinci|babbage|ocr|voxtral", re.I)


def _capabilities(card: dict) -> tuple[bool | None, bool | None, bool]:
    """(can call tools, can read images, is a chat model) from whatever the provider reports. None = unknown."""
    caps = card.get("capabilities")
    if isinstance(caps, dict):  # Mistral
        chat = caps.get("completion_chat", True) is not False
        return caps.get("function_calling"), caps.get("vision"), chat
    params = card.get("supported_parameters")
    arch = card.get("architecture") or {}
    if isinstance(params, list):  # OpenRouter
        inputs = arch.get("input_modalities") or []
        return "tools" in params, ("image" in inputs) if inputs else None, "text" in (arch.get("output_modalities") or ["text"])
    return None, None, True


_MODEL_CACHE: dict[tuple, tuple[float, dict]] = {}
MODEL_CACHE_S = 600  # free plans count every request, including this one, so don't ask more than needed


def list_models(provider: str, api_key: str = "", force: bool = False) -> dict:
    """Ask a provider which models it offers (OpenAI-style GET /models). Raises on network or auth errors.

    Returns {"models": chat models that can use tools (or unknown), "vision": models that can read images
    (or unknown)}. `api_key` is the key typed in Settings; if empty, the saved key is used.
    """
    from openai import OpenAI

    config.load_env()
    p = config.read_config().get("providers", {}).get(provider)
    if p is None:
        raise ValueError(f"Unknown provider '{provider}'.")
    key_env = p.get("api_key_env", "")
    key = api_key.strip() or (os.environ.get(key_env, "") if key_env else "not-needed")
    if not key:
        raise ValueError(f"Enter the {provider} API key first.")
    import hashlib
    import time

    cache_key = (provider, p["base_url"], hashlib.sha256(key.encode()).hexdigest())
    cached = _MODEL_CACHE.get(cache_key)
    if cached and not force and time.monotonic() - cached[0] < MODEL_CACHE_S:
        return cached[1]
    client = OpenAI(base_url=p["base_url"], api_key=key, timeout=20, max_retries=0)
    chat, vision = set(), set()
    for model in client.models.list():
        card = model.model_dump() if hasattr(model, "model_dump") else {}
        mid = str(model.id).removeprefix("models/")  # Gemini prefixes ids with "models/"
        if not mid or _NOT_CHAT.search(mid):
            continue
        tools, sees, is_chat = _capabilities(card)
        if not is_chat:
            continue
        if tools is not False:   # Friday needs tool calling; skip models the provider says can't do it
            chat.add(mid)
        if sees is not False:
            vision.add(mid)
    order = lambda ids: sorted(ids, key=str.lower)  # noqa: E731
    result = {"models": order(chat), "vision": order(vision)}
    _MODEL_CACHE[cache_key] = (time.monotonic(), result)
    return result


def _personality_state(data: dict) -> dict:
    mine = config.personality_settings(data)
    return {
        "personality_preset": mine["preset"] if mine["preset"] in personality.PRESETS else "friday",
        "personality_description": personality.description(mine),
        "personality_humour": mine["humour"] if mine["humour"] in personality.HUMOUR else "light",
        "personality_length": mine["length"] if mine["length"] in personality.LENGTH else "normal",
        "personality_presets": [
            {"key": key, "label": p["label"], "description": p["description"], "humour": p["humour"], "length": p["length"]}
            for key, p in personality.PRESETS.items()
        ],
        "humour_levels": [{"key": k, "label": v} for k, v in personality.HUMOUR_LABELS.items()],
        "reply_lengths": [{"key": k, "label": v} for k, v in personality.LENGTH_LABELS.items()],
    }


def _validate_hotkey(combo: str) -> str | None:
    if not combo:
        return None  # blank turns the shortcut off
    try:
        from pynput import keyboard

        keyboard.HotKey.parse(combo)
    except ValueError:
        return f"'{combo}' isn't a valid hotkey. Use a format like <ctrl>+<shift>+<f12>."
    except ImportError:
        pass  # can't check; the listener will report if it fails
    return None


def _write_atomic(path: Path, text: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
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
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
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


def _computer_settings(data: dict) -> dict:
    from friday.tools import computer

    return computer.settings(data)


def mcp_state(data: dict | None = None) -> list[dict]:
    """The configured MCP servers and how each is doing, for Settings > MCP."""
    running = mcp_client.manager.status()
    out = []
    for name, spec in mcp_client.server_specs(data).items():
        problem = mcp_client.spec_error(name, spec)
        live = running.get(name, {})
        if problem:
            status, detail = "error", problem
        elif not spec["enabled"]:
            status, detail = "off", ""
        else:
            status, detail = live.get("status", "not started"), live.get("error", "")
        out.append({"name": name, "target": mcp_client.target_text(spec), "enabled": spec["enabled"],
                    "confirm": spec["confirm"], "status": status, "error": detail, "tools": live.get("tools", 0)})
    return out


def _parse_mcp(raw) -> list[dict] | str:
    """Servers from the Settings window: [{name, target, enabled, confirm}]. Returns them, or an error."""
    if not isinstance(raw, list):
        return "The MCP server list is malformed."
    servers, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            return "The MCP server list is malformed."
        name = str(item.get("name", "")).strip()
        target = str(item.get("target", "")).strip()
        if name.lower() in seen:
            return f"There are two MCP servers called '{name}'."
        seen.add(name.lower())
        try:
            spec = mcp_client.parse_target(target)
        except ValueError:
            return f"I can't read the command for '{name}' (check the quotes)."
        problem = mcp_client.spec_error(name, spec)
        if problem:
            return f"MCP server '{name or '(no name)'}': {problem}"
        enabled = item.get("enabled", True)
        enabled = enabled if isinstance(enabled, bool) else str(enabled).lower() in ("true", "1", "yes")
        confirm = str(item.get("confirm", "destructive"))
        if confirm not in mcp_client.CONFIRM_MODES:
            return f"MCP server '{name}': confirm must be one of {', '.join(mcp_client.CONFIRM_MODES)}."
        servers.append({"name": name, "spec": spec, "target": target, "enabled": enabled, "confirm": confirm})
    return servers


def _write_mcp(doc, servers: list[dict]) -> None:
    """Update [mcp.servers.*] in place: other keys of a server (env, headers) and comments are kept."""
    mine = _table(doc, "mcp")
    if "servers" not in mine:
        mine["servers"] = tomlkit.table(is_super_table=True)
    table = mine["servers"]
    wanted = {s["name"]: s for s in servers}
    for name in [n for n in table if n not in wanted]:
        del table[name]
    for name, server in wanted.items():
        if name not in table:
            table[name] = tomlkit.table()
        entry = table[name]
        old = mcp_client.server_specs({"mcp": {"servers": {name: dict(entry)}}}).get(name, {})
        if not old or mcp_client.target_text(old) != server["target"]:
            spec = server["spec"]
            for key in ("url", "command", "args"):
                if key in entry:
                    del entry[key]
            if spec["url"]:
                entry["url"] = spec["url"]
            else:
                entry["command"] = spec["command"]
                entry["args"] = spec["args"]
        entry["enabled"] = server["enabled"]
        entry["confirm"] = server["confirm"]


def _table(doc, name: str):
    if name not in doc:
        doc[name] = tomlkit.table()
    return doc[name]


def _parse_wake_words(raw) -> list[str] | str:
    """Accept a list or a comma-separated string. Returns the cleaned list, or an error string."""
    items = raw if isinstance(raw, list) else str(raw).split(",")
    words = [" ".join(str(w).split()).lower() for w in items if str(w).strip()]
    if not words:
        return "Add at least one wake word."
    if len(words) > 6:
        return "Use at most 6 wake words."
    for w in words:
        if not re.fullmatch(r"[a-z' ]{3,24}", w):
            return f"'{w}' isn't a usable wake word. Use 3-24 letters."
    return words


def save(values: dict) -> tuple[bool, str]:
    """Validate and store settings. Keys not in `values` keep their current value. Returns (ok, message)."""
    config.ensure_user_files()
    path = paths.config_file()
    doc = tomlkit.parse(path.read_text(encoding="utf-8"))
    current = get_state()

    provider = str(values.get("provider", current["provider"])).strip()
    if provider not in doc.get("providers", {}):
        return False, f"Unknown provider '{provider}'."
    section = doc["providers"][provider]
    model = str(values.get("model", section.get("model", ""))).strip()
    fast_model = str(values.get("fast_model", section.get("fast_model", ""))).strip()
    vision_model = str(values.get("vision_model", section.get("vision_model", ""))).strip()
    api_key = str(values.get("api_key", "")).strip()
    if not model:
        return False, "The model name can't be empty."
    key_env = str(section.get("api_key_env", ""))
    if api_key and re.search(r"\s|[\"']", api_key):
        return False, "The API key can't contain spaces or quotes."
    config.load_env()
    if key_env and not api_key and not os.environ.get(key_env):
        return False, f"{provider} needs an API key."

    prompt = str(values.get("system_prompt", current["system_prompt"])).strip()
    if len(prompt) > MAX_PROMPT_CHARS:
        return False, f"The system prompt is too long (max {MAX_PROMPT_CHARS} characters)."
    if prompt == DEFAULT_SYSTEM_PROMPT.strip():
        prompt = ""  # store nothing, so updates to the built-in prompt still apply

    try:
        rounds = int(values.get("max_tool_rounds", current["max_tool_rounds"]))
    except (TypeError, ValueError):
        return False, "Max steps must be a number."
    if not 1 <= rounds <= 20:
        return False, "Max steps must be between 1 and 20."
    tool_routing = values.get("tool_routing", current["tool_routing"])
    tool_routing = tool_routing if isinstance(tool_routing, bool) else str(tool_routing).lower() in ("true", "1", "yes")
    try:
        tool_top_k = int(values.get("tool_top_k", current["tool_top_k"]))
    except (TypeError, ValueError):
        return False, "Extra routed tools must be a number."
    if not 0 <= tool_top_k <= 30:
        return False, "Extra routed tools must be between 0 and 30."
    model_routing = values.get("model_routing", current["model_routing"])
    model_routing = model_routing if isinstance(model_routing, bool) else str(model_routing).lower() in ("true", "1", "yes")
    try:
        max_turn_tokens = int(values.get("max_turn_tokens", current["max_turn_tokens"]))
    except (TypeError, ValueError):
        return False, "Token cap must be a number."
    if not 0 <= max_turn_tokens <= 500_000:
        return False, "Token cap must be between 0 (unlimited) and 500000."

    from friday.core.permissions import SHELL_POLICIES

    preset = str(values.get("personality_preset", current["personality_preset"])).strip()
    if preset not in personality.PRESETS:
        return False, f"Unknown personality '{preset}'."
    if "personality_description" in values:
        behaviour = str(values["personality_description"]).strip()
    elif preset == current["personality_preset"]:
        behaviour = str(config.personality_settings().get("description", "")).strip()  # keep the user's own text
    else:
        behaviour = ""  # a different preset: use its own description
    if len(behaviour) > personality.MAX_DESCRIPTION:
        return False, f"The personality description is too long (max {personality.MAX_DESCRIPTION} characters)."
    if preset == "custom" and not behaviour and "personality_description" not in values:
        behaviour = current["personality_description"]  # switching to custom starts from the current text
    if preset == "custom" and not behaviour:
        return False, "Describe the custom personality, or pick a preset."
    humour = str(values.get("personality_humour", current["personality_humour"])).strip()
    length = str(values.get("personality_length", current["personality_length"])).strip()
    if humour not in personality.HUMOUR:
        return False, f"Humour must be one of: {', '.join(personality.HUMOUR)}."
    if length not in personality.LENGTH:
        return False, f"Reply length must be one of: {', '.join(personality.LENGTH)}."
    if behaviour == personality.PRESETS[preset]["description"]:
        behaviour = ""  # store nothing, so improvements to the preset's text still reach the user

    from friday.tools.everyday import SEARCH_ENGINES

    search_engine = str(values.get("search_engine", current["search_engine"])).strip()
    if search_engine not in SEARCH_ENGINES:
        return False, f"Search engine must be one of: {', '.join(SEARCH_ENGINES)}."
    shell_confirm = str(values.get("shell_confirm", current["shell_confirm"])).strip()
    if shell_confirm not in SHELL_POLICIES:
        return False, f"Shell confirmation must be one of: {', '.join(SHELL_POLICIES)}."
    stop_hotkey = str(values.get("stop_hotkey", current["stop_hotkey"])).strip()
    bar_hotkey = str(values.get("text_bar_hotkey", current["text_bar_hotkey"])).strip()
    for combo in (stop_hotkey, bar_hotkey):
        error = _validate_hotkey(combo)
        if error:
            return False, error
    if stop_hotkey and stop_hotkey == bar_hotkey:
        return False, "The stop hotkey and the text bar hotkey must be different."
    text_bar = str(values.get("text_bar", current["text_bar"])).strip()
    if text_bar not in config.TEXT_BAR_MODES:
        return False, f"Text bar must be one of: {', '.join(config.TEXT_BAR_MODES)}."
    hud_style = str(values.get("hud_style", current["hud_style"])).strip()
    if hud_style not in config.HUD_STYLES:
        return False, f"HUD style must be one of: {', '.join(config.HUD_STYLES)}."
    assistant_name = " ".join(str(values.get("assistant_name", current["assistant_name"])).split())
    if len(assistant_name) > 24:
        return False, "HUD assistant name must be 24 characters or fewer."
    show_name = values.get("show_name", current["show_name"])
    show_name = show_name if isinstance(show_name, bool) else str(show_name).lower() in ("true", "1", "yes")
    show_state = values.get("show_state", current["show_state"])
    show_state = show_state if isinstance(show_state, bool) else str(show_state).lower() in ("true", "1", "yes")
    show_usage = values.get("show_usage", current["show_usage"])
    show_usage = show_usage if isinstance(show_usage, bool) else str(show_usage).lower() in ("true", "1", "yes")
    show_transcript = values.get("show_transcript", current["show_transcript"])
    show_transcript = (show_transcript if isinstance(show_transcript, bool)
                       else str(show_transcript).lower() in ("true", "1", "yes"))

    stt_model = str(values.get("stt_model", current["stt_model"])).strip()
    stt_language = str(values.get("stt_language", current["stt_language"])).strip()
    if stt_model not in STT_MODELS:
        return False, f"Speech model must be one of: {', '.join(STT_MODELS)}."
    if stt_language not in STT_LANGUAGES:
        return False, "Language must be 'en' or 'auto'."
    if stt_model.endswith(".en") and stt_language != "en":
        return False, f"{stt_model} only understands English. Pick a model without '.en' for auto language."
    tts_engine = str(values.get("tts_engine", current["tts_engine"])).strip()
    if tts_engine not in tts_engines.ENGINES:
        return False, "Voice engine must be piper or kokoro."
    kokoro_voice = str(values.get("kokoro_voice", current["kokoro_voice"])).strip()
    if kokoro_voice not in tts_engines.KOKORO_VOICES:
        return False, f"'{kokoro_voice}' isn't a Kokoro voice."
    tts_voice = str(values.get("tts_voice", current["tts_voice"])).strip()
    if not assets.VOICE_ID_RE.match(tts_voice):
        return False, "Voice must be a Piper voice id, like en_GB-jenny_dioco-medium."
    wake_words = _parse_wake_words(values.get("wake_words", current["wake_words"]))
    if isinstance(wake_words, str):
        return False, wake_words
    speak = values.get("speak_replies", current["speak_replies"])
    speak = speak if isinstance(speak, bool) else str(speak).lower() in ("true", "1", "yes")
    try:
        speed = round(float(values.get("tts_speed", current["tts_speed"])), 2)
    except (TypeError, ValueError):
        return False, "Speech speed must be a number."
    if not 0.6 <= speed <= 1.6:
        return False, "Speech speed must be between 0.6 and 1.6."
    address_as = " ".join(str(values.get("address_as", current["address_as"])).split())
    if len(address_as) > 30 or re.search(r"[{}<>\"]", address_as):
        return False, "'Address me as' must be a short name (up to 30 characters)."
    devices = {}
    for kind in ("input", "output"):
        name = str(values.get(f"{kind}_device", current[f"{kind}_device"])).strip()
        # A saved device that is currently unplugged stays valid, so unplugging a USB mic never blocks saving.
        if name and name not in current[f"{kind}_devices"] and name != current[f"{kind}_device"]:
            return False, f"I can't find the {'microphone' if kind == 'input' else 'speaker'} '{name}'."
        devices[kind] = name
    barge_in = values.get("barge_in", current["barge_in"])
    barge_in = barge_in if isinstance(barge_in, bool) else str(barge_in).lower() in ("true", "1", "yes")
    computer_enabled = values.get("computer_enabled", current["computer_enabled"])
    computer_enabled = computer_enabled if isinstance(computer_enabled, bool) else str(computer_enabled).lower() in ("true", "1", "yes")
    computer_confirm = str(values.get("computer_confirm", current["computer_confirm"]))
    if computer_confirm not in ("risky", "always"):
        return False, "Mouse and keyboard confirmation must be 'risky' or 'always'."
    prefer_accessibility = values.get("prefer_accessibility", current["prefer_accessibility"])
    prefer_accessibility = (prefer_accessibility if isinstance(prefer_accessibility, bool)
                            else str(prefer_accessibility).lower() in ("true", "1", "yes"))
    active_window = values.get("active_window", current["active_window"])
    active_window = active_window if isinstance(active_window, bool) else str(active_window).lower() in ("true", "1", "yes")
    update_check = values.get("update_check", current["update_check"])
    update_check = update_check if isinstance(update_check, bool) else str(update_check).lower() in ("true", "1", "yes")
    mcp_servers = _parse_mcp(values["mcp_servers"]) if "mcp_servers" in values else None
    if isinstance(mcp_servers, str):
        return False, mcp_servers
    want_autostart = values.get("autostart", current["autostart"])
    want_autostart = want_autostart if isinstance(want_autostart, bool) else str(want_autostart).lower() in ("true", "1", "yes")

    # ---- everything valid: write ----
    doc["llm"]["provider"] = provider
    doc["llm"]["max_tool_rounds"] = rounds
    doc["llm"]["tool_routing"] = tool_routing
    doc["llm"]["tool_top_k"] = tool_top_k
    doc["llm"]["model_routing"] = model_routing
    doc["llm"]["max_turn_tokens"] = max_turn_tokens
    if prompt:
        doc["llm"]["system_prompt"] = tomlkit.string(prompt, multiline=True)
    elif "system_prompt" in doc["llm"]:
        del doc["llm"]["system_prompt"]
    section["model"] = model
    if fast_model:
        section["fast_model"] = fast_model
    elif "fast_model" in section:
        del section["fast_model"]
    section["vision_model"] = vision_model
    _table(doc, "control")["stop_hotkey"] = stop_hotkey
    doc["control"]["shell_confirm"] = shell_confirm
    _table(doc, "web")["search_engine"] = search_engine
    mine = _table(doc, "personality")
    mine["preset"], mine["humour"], mine["length"] = preset, humour, length
    mine["description"] = tomlkit.string(behaviour, multiline=True) if "\n" in behaviour else behaviour
    ui = _table(doc, "ui")
    ui["text_bar"], ui["text_bar_hotkey"], ui["hud_style"] = text_bar, bar_hotkey, hud_style
    ui["assistant_name"] = assistant_name or "F.R.I.D.A.Y"
    ui["show_name"], ui["show_state"], ui["show_usage"] = show_name, show_state, show_usage
    ui["show_transcript"] = show_transcript
    voice = _table(doc, "voice")
    voice["stt_model"], voice["stt_language"], voice["tts_voice"] = stt_model, stt_language, tts_voice
    voice["wake_words"], voice["speak_replies"] = wake_words, speak
    voice["tts_speed"] = speed
    voice["tts_engine"], voice["kokoro_voice"] = tts_engine, kokoro_voice
    voice["address_as"] = address_as
    voice["input_device"], voice["output_device"] = devices["input"], devices["output"]
    voice["barge_in"] = barge_in
    _table(doc, "updates")["check"] = update_check
    _table(doc, "context")["active_window"] = active_window
    computer_table = _table(doc, "computer")
    computer_table["enabled"], computer_table["confirm"] = computer_enabled, computer_confirm
    computer_table["prefer_accessibility"] = prefer_accessibility
    if mcp_servers is not None:
        _write_mcp(doc, mcp_servers)
    _write_atomic(path, tomlkit.dumps(doc))
    if api_key and key_env:
        _set_env_var(key_env, api_key)

    notes = []
    if want_autostart != current["autostart"]:
        try:
            autostart.set_enabled(want_autostart)
        except OSError as exc:
            notes.append(f"I couldn't change the start-at-login setting: {exc}.")
    if stt_model != current["stt_model"]:
        notes.append("The new speech model loads the next time you speak (it downloads on first use).")
    if tts_engine == "kokoro" and not current["kokoro_installed"]:
        notes.append(f"Kokoro downloads in the background (about {assets.KOKORO_DOWNLOAD_MB} MB, once). "
                     "Friday keeps her current voice until it's ready.")
    elif tts_engine == "piper" and tts_voice != current["tts_voice"] and tts_voice not in current["installed_voices"]:
        notes.append("The new voice downloads in the background.")
    overridden = [v for v in ("FRIDAY_PROVIDER", "FRIDAY_MODEL", "FRIDAY_FAST_MODEL", "FRIDAY_VISION_MODEL") if os.environ.get(v)]
    if overridden:
        notes.append(f"{', '.join(overridden)} is set in your environment and still takes priority.")
    return True, " ".join(["Saved."] + notes)

"""Load config.toml and resolve the active LLM provider."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config.toml"


@dataclass
class LLMConfig:
    provider: str
    base_url: str
    model: str
    api_key: str
    max_tool_rounds: int
    vision_model: str = ""


def load_llm_config(path: Path = CONFIG_PATH) -> LLMConfig:
    with open(path, "rb") as f:
        data = tomllib.load(f)
    llm = data["llm"]
    # FRIDAY_PROVIDER lets you switch without editing the file.
    name = os.environ.get("FRIDAY_PROVIDER", llm["provider"])
    try:
        p = data["providers"][name]
    except KeyError:
        raise SystemExit(f"Unknown provider '{name}' in {path}") from None
    key_env = p.get("api_key_env", "")
    api_key = os.environ.get(key_env, "") if key_env else "not-needed"
    if key_env and not api_key:
        raise SystemExit(f"Provider '{name}' needs the {key_env} environment variable.")
    return LLMConfig(
        provider=name,
        base_url=p["base_url"],
        model=os.environ.get("FRIDAY_MODEL", p["model"]),
        api_key=api_key,
        max_tool_rounds=int(llm.get("max_tool_rounds", 8)),
        vision_model=os.environ.get("FRIDAY_VISION_MODEL", p.get("vision_model", "")),
    )

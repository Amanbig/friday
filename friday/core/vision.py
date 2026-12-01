"""Screen capture and image questions for a vision-capable model."""
from __future__ import annotations

import base64
import io
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from friday.core.config import LLMConfig

MAX_WIDTH = 1280
SCREENSHOT_DIR = Path.home() / "Pictures" / "friday_screenshots"


def grab_screen():
    """Capture the primary monitor. Returns a Pillow image."""
    import mss
    from PIL import Image

    ctor = getattr(mss, "MSS", None) or mss.mss  # mss.mss is deprecated in newer releases
    with ctor() as sct:
        monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        shot = sct.grab(monitor)
    return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def save_screenshot() -> Path:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SCREENSHOT_DIR / f"screenshot_{time.strftime('%Y%m%d_%H%M%S')}.png"
    grab_screen().save(path)
    return path


def screen_as_jpeg(max_width: int = MAX_WIDTH) -> bytes:
    """Capture and shrink the screen to keep uploads small and fast."""
    img = grab_screen()
    if img.width > max_width:
        img = img.resize((max_width, round(img.height * max_width / img.width)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    return buf.getvalue()


def is_local(base_url: str) -> bool:
    host = urlparse(base_url).hostname or ""
    return host in {"localhost", "127.0.0.1", "::1"}


def ask_about_image(jpeg: bytes, question: str, config: LLMConfig, client: Any = None) -> str:
    if not config.vision_model:
        return "Error: this provider has no vision_model set in config.toml, so I can't read the screen."
    if client is None:
        from openai import OpenAI

        client = OpenAI(base_url=config.base_url, api_key=config.api_key, timeout=90)
    data_uri = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    prompt = (
        "This is a screenshot of the user's computer screen. "
        f"{question.strip() or 'Describe what is on the screen.'} "
        "Answer briefly and concretely, in plain text."
    )
    reply = client.chat.completions.create(
        model=config.vision_model,
        messages=[{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": data_uri}},
        ]}],
        max_tokens=400,
    )
    return (reply.choices[0].message.content or "").strip() or "I couldn't make anything out."

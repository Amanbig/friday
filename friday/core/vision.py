"""Screen capture and image questions for a vision-capable model."""
from __future__ import annotations

import base64
import io
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from friday.core import usage as usage_mod
from friday.core.config import LLMConfig

MAX_WIDTH = 1280
THUMB_SIZE = (64, 36)
DEFAULT_DIFF_THRESHOLD = 12   # per-pixel grayscale delta (0..255) counted as changed
DEFAULT_UNCHANGED_RATIO = 0.008  # <0.8% pixels changed => effectively static screen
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


def encode_jpeg(img, max_width: int = MAX_WIDTH, quality: int = 80) -> bytes:
    """Resize down to max_width and encode a Pillow image as JPEG bytes."""
    if img.width > max_width:
        img = img.resize((max_width, round(img.height * max_width / img.width)))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def screen_as_jpeg(max_width: int = MAX_WIDTH) -> bytes:
    """Capture and shrink the screen to keep uploads small and fast."""
    return encode_jpeg(grab_screen(), max_width=max_width, quality=80)


def thumbnail(img, size: tuple[int, int] = THUMB_SIZE):
    """Tiny grayscale numpy array for fast (<0.5ms) perceptual frame diffing."""
    import numpy as np

    return np.asarray(img.convert("L").resize(size), dtype=np.int16)


def frame_diff(
    prev_thumb,
    curr_thumb,
    pixel_threshold: int = DEFAULT_DIFF_THRESHOLD,
) -> tuple[float, tuple[float, float, float, float] | None]:
    """Compare two thumbnails. Returns (changed_ratio, normalized_bbox_or_None)."""
    if prev_thumb is None or curr_thumb is None or prev_thumb.shape != curr_thumb.shape:
        return 1.0, (0.0, 0.0, 1.0, 1.0)
    import numpy as np

    mask = np.abs(curr_thumb - prev_thumb) > pixel_threshold
    total = mask.size
    changed = int(mask.sum())
    if not total or changed == 0:
        return 0.0, None
    ratio = changed / total
    ys, xs = np.nonzero(mask)
    h, w = mask.shape
    bbox = (
        round(float(xs.min()) / w, 3),
        round(float(ys.min()) / h, 3),
        round(float(xs.max() + 1) / w, 3),
        round(float(ys.max() + 1) / h, 3),
    )
    return ratio, bbox


def crop_to_bbox(img, bbox: tuple[float, float, float, float], pad: float = 0.08):
    """Crop a Pillow image around a normalized (x0, y0, x1, y1) box with padding."""
    w, h = img.size
    x0 = max(0, int((bbox[0] - pad) * w))
    y0 = max(0, int((bbox[1] - pad) * h))
    x1 = min(w, int((bbox[2] + pad) * w))
    y1 = min(h, int((bbox[3] + pad) * h))
    if x1 <= x0 or y1 <= y0:
        return img
    return img.crop((x0, y0, x1, y1))


class ScreenCache:
    """Remembers the last screen thumbnail and vision answer so static screens skip API calls."""

    def __init__(self, ttl_s: float = 60.0) -> None:
        self._lock = threading.Lock()
        self._ttl_s = ttl_s
        self.last_thumb = None
        self.last_look: tuple[str, Any, str, float] | None = None  # (norm_q, thumb, answer, ts)

    def update_thumb(self, thumb) -> tuple[float, tuple[float, float, float, float] | None]:
        with self._lock:
            diff = frame_diff(self.last_thumb, thumb)
            self.last_thumb = thumb
            return diff

    def cached_answer(
        self,
        question: str,
        thumb,
        unchanged_ratio: float = DEFAULT_UNCHANGED_RATIO,
    ) -> str | None:
        norm_q = " ".join((question or "").lower().split())
        with self._lock:
            if not self.last_look:
                return None
            prev_q, prev_thumb, answer, ts = self.last_look
            if prev_q != norm_q or (time.monotonic() - ts) > self._ttl_s:
                return None
            ratio, _ = frame_diff(prev_thumb, thumb)
            return answer if ratio < unchanged_ratio else None

    def store_answer(self, question: str, thumb, answer: str) -> None:
        norm_q = " ".join((question or "").lower().split())
        with self._lock:
            self.last_thumb = thumb
            self.last_look = (norm_q, thumb, answer, time.monotonic())

    def reset(self) -> None:
        with self._lock:
            self.last_thumb = None
            self.last_look = None


screen_cache = ScreenCache()


def is_local(base_url: str) -> bool:
    host = urlparse(base_url).hostname or ""
    return host in {"localhost", "127.0.0.1", "::1"}


_CLIENT_LOCK = threading.Lock()
_VISION_CLIENTS: dict[tuple[str, str], Any] = {}


def _get_vision_client(config: LLMConfig):
    """Reuse OpenAI clients per (base_url, api_key) to avoid repeating TLS handshakes on every vision call."""
    key = (config.base_url, config.api_key)
    with _CLIENT_LOCK:
        client = _VISION_CLIENTS.get(key)
        if client is None:
            from openai import OpenAI

            client = OpenAI(base_url=config.base_url, api_key=config.api_key, timeout=90)
            _VISION_CLIENTS[key] = client
        return client


def ask_image(jpeg: bytes, prompt: str, config: LLMConfig, client: Any = None, max_tokens: int = 400) -> str:
    """Send one image and a prompt to the vision model; returns its text answer."""
    if client is None:
        client = _get_vision_client(config)
    data_uri = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    reply = client.chat.completions.create(
        model=config.vision_model,
        messages=[{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": data_uri}},
        ]}],
        max_tokens=max_tokens,
    )
    usage_mod.tracker.record_vision(skipped=False)
    return (reply.choices[0].message.content or "").strip()


def ask_about_image(jpeg: bytes, question: str, config: LLMConfig, client: Any = None) -> str:
    if not config.vision_model:
        return "Error: this provider has no vision_model set in config.toml, so I can't read the screen."
    prompt = (
        "This is a screenshot of the user's computer screen. "
        f"{question.strip() or 'Describe what is on the screen.'} "
        "Answer briefly and concretely, in plain text."
    )
    return ask_image(jpeg, prompt, config, client) or "I couldn't make anything out."

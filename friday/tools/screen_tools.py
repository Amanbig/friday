"""Tools for seeing the screen."""
from __future__ import annotations

from friday.core import usage as usage_mod
from friday.core import vision
from friday.core.config import load_llm_config
from friday.core.permissions import authorize
from friday.core.tools import tool

_remote_consent = False  # asked once per session when images leave the machine


def may_send_screen(config) -> bool:
    """Images of the screen only leave this computer after the user agrees, once per session."""
    global _remote_consent
    if vision.is_local(config.base_url) or _remote_consent:
        return True
    if not authorize(f"send an image of your screen to {config.provider} to read it"):
        return False
    _remote_consent = True
    return True


@tool
def take_screenshot() -> str:
    """Save a screenshot of the screen to the Pictures folder and return its path."""
    return f"Saved screenshot to {vision.save_screenshot()}."


@tool
def look_at_screen(
    question: str = "Describe what is on the screen.",
    region: str = "full",
    force: bool = False,
) -> str:
    """Look at the screen and answer a question. Skips the vision call if pixels haven't changed since the same recent question (pass force=True to re-read). Use region='changed' to crop to the area that changed since the last capture."""
    config = load_llm_config()
    if not config.vision_model:
        return "Error: no vision model is configured, so I can't read the screen."
    if not may_send_screen(config):
        return "The user declined."
    img = vision.grab_screen()
    thumb = vision.thumbnail(img)
    if not force:
        cached = vision.screen_cache.cached_answer(question, thumb)
        if cached is not None:
            usage_mod.tracker.record_vision(skipped=True)
            return f"Screen unchanged since last look: {cached}"
    ratio, bbox = vision.screen_cache.update_thumb(thumb)
    target_img = img
    note = ""
    if region == "changed" and bbox is not None and 0.0 < ratio < 0.65:
        target_img = vision.crop_to_bbox(img, bbox, pad=0.08)
        note = f"[changed region: {ratio * 100:.1f}% of screen] "
    answer = vision.ask_about_image(vision.encode_jpeg(target_img), question, config)
    vision.screen_cache.store_answer(question, thumb, answer)
    return note + answer

"""Tools for seeing the screen."""
from __future__ import annotations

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
def look_at_screen(question: str = "Describe what is on the screen.") -> str:
    """Look at the user's screen and answer a question about it, e.g. 'what error is showing?' or 'which window is open?'."""
    config = load_llm_config()
    if not config.vision_model:
        return "Error: no vision model is configured, so I can't read the screen."
    if not may_send_screen(config):
        return "The user declined."
    return vision.ask_about_image(vision.screen_as_jpeg(), question, config)

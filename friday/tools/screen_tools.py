"""Tools for seeing the screen."""
from __future__ import annotations

from friday.core import vision
from friday.core.config import load_llm_config
from friday.core.permissions import authorize
from friday.core.tools import tool

_remote_consent = False  # asked once per session when images leave the machine


@tool
def take_screenshot() -> str:
    """Save a screenshot of the screen to the Pictures folder and return its path."""
    return f"Saved screenshot to {vision.save_screenshot()}."


@tool
def look_at_screen(question: str = "Describe what is on the screen.") -> str:
    """Look at the user's screen and answer a question about it, e.g. 'what error is showing?' or 'which window is open?'."""
    global _remote_consent
    config = load_llm_config()
    if not config.vision_model:
        return "Error: no vision model is configured, so I can't read the screen."
    if not vision.is_local(config.base_url) and not _remote_consent:
        if not authorize(f"send an image of your screen to {config.provider} to read it"):
            return "The user declined."
        _remote_consent = True
    return vision.ask_about_image(vision.screen_as_jpeg(), question, config)

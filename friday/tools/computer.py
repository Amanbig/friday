"""Using the computer like a person: click things on screen, type, press keys, scroll.

Clicking by description ("the Send button") works with any vision model: Friday lays a numbered grid over a
screenshot and asks which cell holds the target, then zooms into that cell with a finer grid and asks again.

Safety: typing never presses Enter (that's a separate press_keys call). Keys that submit, delete or close, and
clicks on things that look like sending, buying, deleting and so on, are asked about first; Settings can make
every action ask. The screen image only leaves this computer after the user agrees (once per session, the same
permission as look_at_screen). Turn the whole thing off with [computer] enabled = false.
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import time

from friday.core import config as config_module
from friday.core import desktop, vision
from friday.core.permissions import audit, authorize
from friday.core.tools import tool

DEFAULTS = {"enabled": True, "confirm": "risky"}  # confirm: risky | always
CONFIRM_MODES = ("risky", "always")
COARSE = (8, 6)   # columns, rows of the first grid over the whole screen
FINE = (5, 5)     # of the second grid, over the chosen cell and a margin around it
MAX_TYPE = 2000
# Clicking these asks first. Matched against what Friday was asked to click and what the vision model saw there.
RISKY_WORDS = re.compile(
    r"\b(send|submit|post|publish|tweet|reply all|buy|purchase|pay|checkout|check out|order|place order|"
    r"subscribe|unsubscribe|donate|transfer|delete|remove|discard|erase|trash|empty|uninstall|install|format|"
    r"reset|wipe|confirm|approve|accept|agree|allow|grant|sign out|log out|logout|deactivate|close account|"
    r"overwrite|replace|merge|deploy|shut ?down|restart|reboot|archive|block|report|leave)\b", re.I)
# Key presses that submit, delete or close something.
RISKY_KEYS = {
    frozenset({"enter"}), frozenset({"ctrl", "enter"}), frozenset({"cmd", "enter"}), frozenset({"shift", "enter"}),
    frozenset({"delete"}), frozenset({"shift", "delete"}), frozenset({"cmd", "backspace"}),
    frozenset({"alt", "f4"}), frozenset({"ctrl", "w"}), frozenset({"ctrl", "q"}), frozenset({"cmd", "w"}),
    frozenset({"cmd", "q"}), frozenset({"ctrl", "shift", "w"}), frozenset({"ctrl", "shift", "q"}),
    frozenset({"ctrl", "alt", "delete"}), frozenset({"ctrl", "alt", "backspace"}),
}
KEY_ALIASES = {"return": "enter", "control": "ctrl", "command": "cmd", "super": "cmd", "win": "cmd",
               "windows": "cmd", "meta": "cmd", "option": "alt", "escape": "esc", "del": "delete",
               "pgup": "page_up", "pageup": "page_up", "pgdn": "page_down", "pagedown": "page_down",
               "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right", "bksp": "backspace",
               "spacebar": "space", "ins": "insert"}
SPECIAL_KEYS = {"enter", "ctrl", "shift", "alt", "cmd", "tab", "esc", "backspace", "delete", "space", "up", "down",
                "left", "right", "home", "end", "page_up", "page_down", "insert", "caps_lock", "menu",
                *(f"f{n}" for n in range(1, 21))}


def settings(data: dict | None = None) -> dict:
    data = data if data is not None else config_module.read_config()
    out = {**DEFAULTS, **dict(data.get("computer", {}))}
    if out["confirm"] not in CONFIRM_MODES:
        out["confirm"] = "risky"
    return out


def _unavailable() -> str | None:
    """Why mouse and keyboard control can't be used right now, or None."""
    try:
        if not settings()["enabled"]:
            return "Mouse and keyboard control is turned off in Settings > General."
    except Exception:
        pass
    if sys.platform.startswith("linux"):
        if os.environ.get("XDG_SESSION_TYPE") == "wayland":
            return "I can't use the mouse or keyboard under Wayland. Log in with an X11 session to use this."
        if not os.environ.get("DISPLAY"):
            return "There's no display, so I can't use the mouse or keyboard."
    return None


def _ask_first(action: str, risky: bool) -> bool:
    mode = settings()["confirm"]
    if mode == "always" or risky:
        return authorize(action)
    audit("computer", action, "auto-allowed")
    return True


# ---- keys -----------------------------------------------------------------------------------------------
def parse_keys(keys: str) -> list[str] | str:
    """'Ctrl+Shift+T' -> ['ctrl', 'shift', 't']. Returns an error message for keys that don't exist."""
    names = [k.strip().lower() for k in re.split(r"\s*\+\s*", keys.strip()) if k.strip()]
    if not names:
        return "Say which keys to press, e.g. 'ctrl+s' or 'enter'."
    out = []
    for name in names:
        name = KEY_ALIASES.get(name.replace(" ", ""), name.replace(" ", "_"))
        if name not in SPECIAL_KEYS and len(name) != 1:
            return f"I don't know the key '{name}'. Use names like ctrl, shift, alt, cmd, enter, tab, esc, f5, or one character."
        out.append(name)
    return out


def _pynput_key(name: str):
    from pynput.keyboard import Key, KeyCode

    if len(name) == 1:
        return KeyCode.from_char(name)
    if name == "cmd":
        return Key.cmd
    return getattr(Key, name)


def is_risky_combo(names: list[str]) -> bool:
    return frozenset(names) in RISKY_KEYS


# ---- finding things on screen ---------------------------------------------------------------------------
def draw_grid(image, cols: int, rows: int):
    """A copy of the image with numbered cells (1 at the top left, row by row)."""
    from PIL import ImageDraw, ImageFont

    img = image.convert("RGB").copy()
    draw = ImageDraw.Draw(img)
    w, h = img.size
    size = max(14, min(w // cols, h // rows) // 5)
    try:
        font = ImageFont.load_default(size=size)
    except TypeError:  # older Pillow
        font = ImageFont.load_default()
    for c in range(1, cols):
        x = round(c * w / cols)
        draw.line([(x, 0), (x, h)], fill=(255, 0, 80), width=2)
    for r in range(1, rows):
        y = round(r * h / rows)
        draw.line([(0, y), (w, y)], fill=(255, 0, 80), width=2)
    for r in range(rows):
        for c in range(cols):
            n = r * cols + c + 1
            x, y = round(c * w / cols) + 4, round(r * h / rows) + 2
            box = draw.textbbox((x, y), str(n), font=font)
            draw.rectangle([box[0] - 3, box[1] - 2, box[2] + 3, box[3] + 2], fill=(255, 0, 80))
            draw.text((x, y), str(n), fill=(255, 255, 255), font=font)
    return img


def cell_box(cell: int, cols: int, rows: int, width: float, height: float) -> tuple[float, float, float, float]:
    r, c = divmod(cell - 1, cols)
    return c * width / cols, r * height / rows, (c + 1) * width / cols, (r + 1) * height / rows


def parse_cell(text: str, cells: int) -> tuple[int | None, str]:
    """The cell number and what the model says is there, from {"cell": 12, "label": "Send button"}."""
    match = re.search(r"\{.*\}", text or "", re.S)
    data = {}
    if match:
        try:
            data = json.loads(match.group(0))
        except ValueError:
            data = {}
    cell = data.get("cell") if isinstance(data, dict) else None
    if cell is None and not match:
        found = re.search(r"\bcell\D{0,5}(\d+)", text or "", re.I)
        cell = int(found.group(1)) if found else None
    try:
        cell = int(cell) if cell is not None else None
    except (TypeError, ValueError):
        cell = None
    label = str(data.get("label", "")) if isinstance(data, dict) else ""
    return (cell if cell and 1 <= cell <= cells else None), label


def _jpeg(image, max_width: int = 1280) -> bytes:
    if image.width > max_width:
        image = image.resize((max_width, round(image.height * max_width / image.width)))
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, "JPEG", quality=85)
    return buffer.getvalue()


def _grid_prompt(target: str, cols: int, rows: int, zoomed: bool) -> str:
    where = "a zoomed-in part of the user's screen" if zoomed else "the user's screen"
    return (f"This is {where} with a red grid of {cols * rows} numbered cells ({cols} columns, {rows} rows; "
            f"1 is top left, numbered row by row). Find: {target}\n"
            "Ignore the round Friday assistant overlay. Reply with only JSON: "
            '{"cell": <number of the cell containing the centre of it>, "label": "<what it is, e.g. the button '
            'text>"}. If it is not visible, reply {"cell": null, "label": "<what you see instead>"}.')


def locate(target: str, shot, ask) -> tuple[tuple[float, float] | None, str]:
    """Where `target` is in the screenshot `shot`, in its pixels, using `ask(jpeg, prompt) -> text`.
    Returns ((x, y), label) or (None, why)."""
    cols, rows = COARSE
    answer = ask(_jpeg(draw_grid(shot, cols, rows)), _grid_prompt(target, cols, rows, False))
    cell, label = parse_cell(answer, cols * rows)
    if cell is None:
        return None, label or "I couldn't find it on the screen."
    x0, y0, x1, y1 = cell_box(cell, cols, rows, shot.width, shot.height)
    # Zoom into the cell with half a cell of margin on each side, so a target on a cell edge is still inside.
    mx, my = (x1 - x0) / 2, (y1 - y0) / 2
    left, top = max(0, x0 - mx), max(0, y0 - my)
    right, bottom = min(shot.width, x1 + mx), min(shot.height, y1 + my)
    crop = shot.crop((round(left), round(top), round(right), round(bottom)))
    fcols, frows = FINE
    zoom_answer = ask(_jpeg(draw_grid(crop.resize((crop.width * 2, crop.height * 2)), fcols, frows), 1024),
                      _grid_prompt(target, fcols, frows, True))
    fine, fine_label = parse_cell(zoom_answer, fcols * frows)
    if fine is None:  # not sure at the finer level: use the centre of the coarse cell
        return ((x0 + x1) / 2, (y0 + y1) / 2), label
    a, b, c, d = cell_box(fine, fcols, frows, crop.width, crop.height)
    return (left + (a + c) / 2, top + (b + d) / 2), fine_label or label


def _screenshot():
    """(image, monitor) of the primary screen; monitor has the left/top/width/height the mouse uses."""
    import mss
    from PIL import Image

    ctor = getattr(mss, "MSS", None) or mss.mss
    with ctor() as sct:
        monitor = dict(sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0])
        shot = sct.grab(monitor)
    return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX"), monitor


def to_mouse(point: tuple[float, float], image_width: int, monitor: dict) -> tuple[int, int]:
    """Screenshot pixels -> mouse coordinates. On a Retina Mac the screenshot has twice the pixels the mouse uses."""
    scale = image_width / monitor["width"] if monitor.get("width") else 1.0
    return round(monitor.get("left", 0) + point[0] / scale), round(monitor.get("top", 0) + point[1] / scale)


# ---- the tools ------------------------------------------------------------------------------------------
@tool
def click(target: str, double: bool = False, right: bool = False) -> str:
    """Click something on the screen, described in words, e.g. 'the Send button', 'the search box at the top', 'the second result'. Uses the vision model to find it. double=True double-clicks, right=True right-clicks. Check the result with look_at_screen if it matters."""
    from friday.core.config import load_llm_config
    from friday.tools.screen_tools import may_send_screen

    problem = _unavailable()
    if problem:
        return problem
    config = load_llm_config()
    if not config.vision_model:
        return "Error: clicking by description needs a vision model, and none is set for this provider in Settings."
    if not may_send_screen(config):
        return "The user declined."
    desktop.refocus_user_window()
    shot, monitor = _screenshot()
    point, label = locate(target, shot, lambda jpeg, prompt: vision.ask_image(jpeg, prompt, config, max_tokens=2000))
    if point is None:
        return f"I couldn't find {target} on the screen. {label}".strip()
    seen = label or target
    kind = "double-click" if double else "right-click" if right else "click"
    if not _ask_first(f"{kind} {seen}", bool(RISKY_WORDS.search(f"{target} {label}"))):
        return "The user declined."
    from pynput.mouse import Button, Controller

    mouse = Controller()
    mouse.position = to_mouse(point, shot.width, monitor)
    time.sleep(0.05)
    mouse.click(Button.right if right else Button.left, 2 if double else 1)
    audit("computer", f"{kind} {target}", f"at {mouse.position}, saw: {label}")
    return f"Clicked {seen}." if kind == "click" else f"Did a {kind} on {seen}."


@tool
def type_text(text: str) -> str:
    """Type text into the window that has the focus, as if on the keyboard (click the field first if needed). Does not press Enter: use press_keys('enter') for that."""
    problem = _unavailable()
    if problem:
        return problem
    if not text:
        return "Nothing to type."
    if len(text) > MAX_TYPE:
        return f"That's too long to type ({len(text)} characters, the limit is {MAX_TYPE}). Use clipboard_write and paste instead."
    if "\n" in text or "\r" in text:
        return "Type one line at a time: the text has a line break, which would press Enter. Use press_keys('enter') (or 'shift+enter' for a new line in chat apps)."
    shown = text if len(text) <= 60 else text[:57] + "..."
    if not _ask_first(f'type "{shown}"', False):
        return "The user declined."
    from pynput.keyboard import Controller

    desktop.refocus_user_window()
    Controller().type(text)
    audit("computer", "type", f"{len(text)} characters")
    return f"Typed {len(text)} characters."


@tool
def press_keys(keys: str) -> str:
    """Press a key or a shortcut in the window that has the focus, e.g. 'enter', 'ctrl+s', 'ctrl+t', 'alt+tab', 'cmd+space', 'down', 'f5'. Keys that submit, delete or close (enter, delete, ctrl+w, alt+f4...) ask the user first."""
    problem = _unavailable()
    if problem:
        return problem
    names = parse_keys(keys)
    if isinstance(names, str):
        return names
    combo = "+".join(names)
    if not _ask_first(f"press {combo}", is_risky_combo(names)):
        return "The user declined."
    from pynput.keyboard import Controller

    desktop.refocus_user_window()
    keyboard = Controller()
    pressed = [_pynput_key(n) for n in names]
    try:
        for key in pressed:
            keyboard.press(key)
            time.sleep(0.02)
    finally:
        for key in reversed(pressed):
            keyboard.release(key)
    audit("computer", "press", combo)
    return f"Pressed {combo}."


@tool
def scroll(direction: str = "down", amount: int = 5) -> str:
    """Scroll the window under the mouse pointer. direction: up, down, left or right. amount: how far, 1-30 (5 is about half a page)."""
    problem = _unavailable()
    if problem:
        return problem
    direction = direction.strip().lower()
    steps = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}.get(direction)
    if steps is None:
        return "direction must be up, down, left or right."
    amount = max(1, min(30, int(amount)))
    from pynput.mouse import Controller

    desktop.refocus_user_window()
    Controller().scroll(steps[0] * amount, steps[1] * amount)
    return f"Scrolled {direction}."

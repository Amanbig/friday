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

from friday.core import a11y
from friday.core import config as config_module
from friday.core import desktop, vision
from friday.core import usage as usage_mod
from friday.core.permissions import audit, authorize
from friday.core.tools import tool

DEFAULTS = {"enabled": True, "confirm": "risky", "prefer_accessibility": True}  # confirm: risky | always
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


def parse_direct_point(text: str, width: float, height: float) -> tuple[tuple[float, float] | None, str]:
    """Optional single-pass localization: parse normalized 0..1000 {'x': ..., 'y': ...} or {'box': [x0,y0,x1,y1]}."""
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        return None, ""
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return None, ""
    if not isinstance(data, dict):
        return None, ""
    label = str(data.get("label", ""))
    box = data.get("box")
    if isinstance(box, list) and len(box) == 4:
        try:
            x0, y0, x1, y1 = (float(v) for v in box)
            if 0 <= x0 <= 1000 and 0 <= y0 <= 1000 and 0 <= x1 <= 1000 and 0 <= y1 <= 1000:
                return (((x0 + x1) / 2.0) * width / 1000.0, ((y0 + y1) / 2.0) * height / 1000.0), label
        except (TypeError, ValueError):
            pass
    if "x" in data and "y" in data and data["x"] is not None and data["y"] is not None:
        try:
            x, y = float(data["x"]), float(data["y"])
            if 0 <= x <= 1000 and 0 <= y <= 1000:
                return (x * width / 1000.0, y * height / 1000.0), label
        except (TypeError, ValueError):
            pass
    return None, label


def locate(target: str, shot, ask) -> tuple[tuple[float, float] | None, str]:
    """Where `target` is in the screenshot `shot`, in its pixels, using `ask(jpeg, prompt) -> text`.
    Supports single-pass normalized (x,y / box) answers to save a vision call, and falls back to the
    two-stage coarse-to-fine numbered grid for models returning {'cell': N}."""
    cols, rows = COARSE
    answer = ask(_jpeg(draw_grid(shot, cols, rows)), _grid_prompt(target, cols, rows, False))
    direct_pt, direct_label = parse_direct_point(answer, shot.width, shot.height)
    if direct_pt is not None:
        return direct_pt, direct_label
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
CLICK_MAX_TOKENS = 160
MAX_BATCH_STEPS = 10
MAX_BATCH_WAIT_S = 5.0
BATCH_SETTLE_S = 0.15


def _diff_note(before_thumb, after_shot) -> str:
    after_thumb = vision.thumbnail(after_shot)
    ratio, bbox = vision.frame_diff(before_thumb, after_thumb)
    vision.screen_cache.update_thumb(after_thumb)
    if ratio < vision.DEFAULT_UNCHANGED_RATIO or bbox is None:
        return "Screen unchanged."
    return f"Screen changed (~{ratio * 100:.1f}% [{bbox[0]:.2f},{bbox[1]:.2f}-{bbox[2]:.2f},{bbox[3]:.2f}])."


def _try_a11y_click(target: str, kind: str, double: bool, right: bool) -> str | None:
    """Fast path: resolve and click via OS accessibility tree / DOM (0 vision tokens).

    Returns a result string if handled (clicked or declined), or None to fall back to vision.
    """
    if not settings().get("prefer_accessibility", True):
        return None
    elem, reason = a11y.find_element(target, window=desktop.tracker.current())
    if elem is None:
        return None
    seen = f"{elem.name} ({elem.role})" if elem.role else elem.name
    if not _ask_first(f"{kind} {seen}", bool(RISKY_WORDS.search(f"{target} {elem.name}"))):
        return "The user declined."

    before_thumb = None
    try:
        before_shot, _ = _screenshot()
        before_thumb = vision.thumbnail(before_shot)
    except Exception:
        pass

    from pynput.mouse import Button, Controller

    mouse = Controller()
    mouse.position = elem.center
    time.sleep(0.05)
    mouse.click(Button.right if right else Button.left, 2 if double else 1)
    usage_mod.tracker.record_a11y_hit()
    audit("computer", f"{kind} {target} [{elem.source}]", f"at {mouse.position}, saw: {seen}")

    diff = ""
    if before_thumb is not None:
        try:
            time.sleep(BATCH_SETTLE_S)
            after_shot, _ = _screenshot()
            diff = " " + _diff_note(before_thumb, after_shot)
        except Exception:
            pass
    return (f"Clicked {seen} [a11y].{diff}" if kind == "click" else f"Did a {kind} on {seen} [a11y].{diff}")


@tool
def click(target: str, double: bool = False, right: bool = False) -> str:
    """Click an on-screen target described in words (e.g. 'the Send button'). Uses accessibility/DOM first (0 vision tokens), then falls back to vision."""
    from friday.core.config import load_llm_config
    from friday.tools.screen_tools import may_send_screen

    problem = _unavailable()
    if problem:
        return problem
    kind = "double-click" if double else "right-click" if right else "click"
    desktop.refocus_user_window()
    fast = _try_a11y_click(target, kind, double, right)
    if fast is not None:
        return fast

    config = load_llm_config()
    if not config.vision_model:
        return "Error: couldn't find that via accessibility, and no vision model is set for this provider in Settings."
    if not may_send_screen(config):
        return "The user declined."
    shot, monitor = _screenshot()
    before_thumb = vision.thumbnail(shot)
    point, label = locate(target, shot, lambda jpeg, prompt: vision.ask_image(jpeg, prompt, config, max_tokens=CLICK_MAX_TOKENS))
    if point is None:
        return f"I couldn't find {target} on the screen. {label}".strip()
    seen = label or target
    if not _ask_first(f"{kind} {seen}", bool(RISKY_WORDS.search(f"{target} {label}"))):
        return "The user declined."
    from pynput.mouse import Button, Controller

    mouse = Controller()
    mouse.position = to_mouse(point, shot.width, monitor)
    time.sleep(0.05)
    mouse.click(Button.right if right else Button.left, 2 if double else 1)
    audit("computer", f"{kind} {target}", f"at {mouse.position}, saw: {label}")
    time.sleep(BATCH_SETTLE_S)
    after_shot, _ = _screenshot()
    diff = _diff_note(before_thumb, after_shot)
    return (f"Clicked {seen}. {diff}" if kind == "click" else f"Did a {kind} on {seen}. {diff}")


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


def _is_batch_failure(result: str) -> bool:
    return result.startswith((
        "Error", "I couldn't", "The user declined", "I can't", "There's no display",
        "Mouse and keyboard", "I don't know", "Say which keys", "Nothing to type",
        "That's too long", "Type one line", "direction must be",
    ))


@tool
def desktop_actions(steps: str) -> str:
    """Run a batch of UI actions in one step (max 10) and report whether the screen changed. JSON list of objects with 'action': click(target,double,right), type(text), press(keys), scroll(direction,amount), wait(seconds). Stops immediately if any step fails or is declined."""
    problem = _unavailable()
    if problem:
        return problem
    try:
        items = json.loads(steps or "[]")
    except ValueError:
        return "Error: steps must be a valid JSON list."
    if not isinstance(items, list) or not items:
        return "Error: steps must be a non-empty JSON list."
    if len(items) > MAX_BATCH_STEPS:
        return f"Error: at most {MAX_BATCH_STEPS} steps per batch."

    before_thumb = None
    try:
        before_shot, _ = _screenshot()
        before_thumb = vision.thumbnail(before_shot)
    except Exception:
        pass

    results: list[str] = []
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            results.append(f"{i}. Error: step must be an object.")
            break
        action = str(item.get("action", "")).strip().lower()
        if action == "click":
            res = click(str(item.get("target", "")), bool(item.get("double", False)), bool(item.get("right", False)))
        elif action == "type":
            res = type_text(str(item.get("text", "")))
        elif action == "press":
            res = press_keys(str(item.get("keys", "")))
        elif action == "scroll":
            res = scroll(str(item.get("direction", "down")), int(item.get("amount", 5)))
        elif action == "wait":
            secs = max(0.05, min(MAX_BATCH_WAIT_S, float(item.get("seconds", 0.3))))
            time.sleep(secs)
            res = f"Waited {secs:g}s."
        else:
            res = f"Error: unknown action '{action}'."
        results.append(f"{i}. {res}")
        if _is_batch_failure(res):
            break

    diff_line = ""
    if before_thumb is not None:
        try:
            time.sleep(BATCH_SETTLE_S)
            after_shot, _ = _screenshot()
            diff_line = " " + _diff_note(before_thumb, after_shot)
        except Exception:
            pass
    return " | ".join(results) + diff_line

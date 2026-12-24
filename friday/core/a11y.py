"""Accessibility-tree / DOM-first UI element lookup before falling back to vision.

Native desktop apps AND Chromium/Electron/Firefox web DOMs expose their buttons, links,
inputs, tabs, menus and checkboxes through the OS accessibility API:
  - Linux:   AT-SPI2 (in-process `gi` when available, else system `/usr/bin/python3` probe)
  - Windows: UI Automation (built-in PowerShell `UIAutomationClient`)
  - macOS:   Accessibility API (`osascript` JXA `System Events`)

Matching is pure Python with zero LLM tokens and strict confidence + ambiguity guards:
if a target isn't found with high confidence (or multiple distinct controls match equally),
`find_element` returns `None` so `click()` falls back cleanly to the vision model.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable

MAX_NODES = 800
MAX_DEPTH = 14
PROBE_TIMEOUT_S = 2.0
TREE_CACHE_TTL_S = 1.5  # reuse active window tree across quick chained clicks
MIN_CONFIDENCE = 7.0
MIN_MARGIN = 1.5
DUPLICATE_PX = 24.0  # two elements whose centers are this close are treated as the same control

_ROLE_MAP = {
    "push button": "button", "button": "button", "toggle button": "button",
    "axbutton": "button", "controltype.button": "button", "controltype.splitbutton": "button",
    "link": "link", "axlink": "link", "controltype.hyperlink": "link",
    "entry": "textbox", "text": "textbox", "password text": "textbox", "autocomplete": "textbox",
    "search box": "textbox", "edit": "textbox", "axtextfield": "textbox", "axtextarea": "textbox",
    "controltype.edit": "textbox", "controltype.document": "textbox",
    "menu item": "menuitem", "menuitem": "menuitem", "check menu item": "menuitem",
    "radio menu item": "menuitem", "menu": "menu", "axmenuitem": "menuitem", "axmenubutton": "menuitem",
    "controltype.menuitem": "menuitem", "controltype.menu": "menu",
    "page tab": "tab", "tab": "tab", "axtab": "tab", "axradiobutton": "radio",
    "controltype.tabitem": "tab",
    "check box": "checkbox", "checkbox": "checkbox", "axcheckbox": "checkbox",
    "controltype.checkbox": "checkbox",
    "radio button": "radio", "radiobutton": "radio", "controltype.radiobutton": "radio",
    "combo box": "combobox", "combobox": "combobox", "axpopupbutton": "combobox",
    "axcombobox": "combobox", "controltype.combobox": "combobox",
    "list item": "listitem", "listitem": "listitem", "tree item": "treeitem",
    "controltype.listitem": "listitem", "controltype.treeitem": "treeitem",
    "icon": "icon", "heading": "heading", "label": "label", "axstatictext": "label",
    "controltype.text": "label",
}

_ACTIONABLE_ROLES = frozenset({
    "button", "link", "textbox", "menuitem", "tab", "checkbox", "radio", "combobox",
    "listitem", "treeitem", "icon",
})

_ROLE_HINTS = {
    "button": "button", "btn": "button",
    "link": "link", "hyperlink": "link", "url": "link",
    "box": "textbox", "field": "textbox", "input": "textbox", "textbox": "textbox",
    "textarea": "textbox", "bar": "textbox",
    "tab": "tab",
    "checkbox": "checkbox", "check": "checkbox", "toggle": "checkbox",
    "radio": "radio",
    "menu": "menuitem", "menuitem": "menuitem", "option": "menuitem",
    "dropdown": "combobox", "combobox": "combobox", "select": "combobox",
    "icon": "icon",
}

_FILLER = frozenset({
    "the", "a", "an", "click", "press", "tap", "hit", "open", "select", "on", "in", "at", "of",
    "to", "for", "and", "or", "button", "btn", "link", "hyperlink", "field", "input", "textbox",
    "textarea", "box", "bar", "tab", "menu", "item", "option", "checkbox", "radio", "dropdown",
    "combobox", "icon", "please", "labelled", "labeled", "called", "named", "with", "text",
})

# Queries describing spatial/visual/ordinal intent should go straight to vision.
_VISUAL_OR_ORDINAL = re.compile(
    r"\b(first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th|last|next|previous|top|bottom|left|right|"
    r"middle|center|centre|corner|red|blue|green|yellow|orange|purple|pink|black|white|grey|gray|"
    r"dark|light|small|large|big|tiny|above|below|under|beside|near|next to|image|photo|picture|chart|"
    r"graph|map|canvas|drawing)\b",
    re.I,
)

_QUOTED = re.compile(r"""["'“‘]([^"'”’]{1,80})["'”’]""")
_TOKEN = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class UIElement:
    """A visible UI control reported by the OS accessibility tree or browser DOM."""

    name: str
    role: str
    bounds: tuple[int, int, int, int]  # (left, top, right, bottom) in logical screen/mouse coords
    source: str = "a11y"

    @property
    def width(self) -> int:
        return self.bounds[2] - self.bounds[0]

    @property
    def height(self) -> int:
        return self.bounds[3] - self.bounds[1]

    @property
    def area(self) -> int:
        return max(0, self.width) * max(0, self.height)

    @property
    def center(self) -> tuple[int, int]:
        return round((self.bounds[0] + self.bounds[2]) / 2), round((self.bounds[1] + self.bounds[3]) / 2)


def normalize_role(raw: str) -> str:
    low = (raw or "").strip().lower()
    return _ROLE_MAP.get(low, low)


def _norm_text(text: str) -> str:
    return " ".join(_TOKEN.findall((text or "").lower()))


def parse_target(target: str) -> tuple[str, str, set[str], str | None]:
    """Return (quoted_norm, core_norm, core_tokens, hinted_role)."""
    raw = (target or "").strip()
    q_match = _QUOTED.search(raw)
    quoted = _norm_text(q_match.group(1)) if q_match else ""
    words = _TOKEN.findall(raw.lower())
    hinted_role = None
    for w in words:
        if w in _ROLE_HINTS:
            hinted_role = _ROLE_HINTS[w]
            break
    core_words = [w for w in words if w not in _FILLER]
    core = " ".join(core_words)
    if not core and quoted:
        core = quoted
        core_words = quoted.split()
    return quoted, core, set(core_words), hinted_role


def score_element(
    elem: UIElement,
    quoted: str,
    core: str,
    core_tokens: set[str],
    hinted_role: str | None,
) -> float:
    """Score how well `elem` matches the parsed target description (0 = no match)."""
    if elem.width < 2 or elem.height < 2:
        return 0.0
    name_norm = _norm_text(elem.name)
    if not name_norm:
        return 0.0
    role = normalize_role(elem.role)
    name_tokens = set(name_norm.split())
    score = 0.0

    if quoted and name_norm == quoted:
        score = max(score, 12.0)
    elif quoted and len(quoted) >= 2 and re.search(rf"\b{re.escape(quoted)}\b", name_norm):
        score = max(score, 8.0)

    if core:
        if name_norm == core:
            score = max(score, 10.0)
        elif len(core) >= 2 and re.search(rf"\b{re.escape(core)}\b", name_norm):
            # Penalize very long container labels that happen to contain the phrase.
            ratio = min(1.0, len(core) / max(len(name_norm), 1))
            score = max(score, 6.0 + 2.0 * ratio)
        elif core_tokens:
            overlap = len(core_tokens & name_tokens)
            if overlap == 0:
                return 0.0
            frac = overlap / len(core_tokens)
            if frac == 1.0:
                score = max(score, 5.5 + 1.5 * (overlap / max(len(name_tokens), 1)))
            else:
                score = max(score, 2.5 * frac)
    else:
        return 0.0

    if score <= 0.0:
        return 0.0
    if hinted_role and role == hinted_role:
        score += 3.0
    if role in _ACTIONABLE_ROLES:
        score += 1.0
    return score


def _is_duplicate(a: UIElement, b: UIElement) -> bool:
    ax, ay = a.center
    bx, by = b.center
    return math.hypot(ax - bx, ay - by) <= DUPLICATE_PX


def match_target(target: str, elements: list[UIElement]) -> tuple[UIElement | None, str]:
    """Match a natural-language target against UI elements.

    Returns (best_element, reason). Returns None whenever the target is visual/ordinal,
    below MIN_CONFIDENCE, or ambiguously matched by multiple distinct controls.
    """
    if not elements:
        return None, "no_elements"
    quoted, core, core_tokens, hinted_role = parse_target(target)
    if not core and not quoted:
        return None, "empty_target"
    # Let spatial/color/ordinal queries (unless an exact quoted name is given) go to vision.
    if not quoted and _VISUAL_OR_ORDINAL.search(target or ""):
        return None, "visual_query"

    ranked: list[tuple[float, int, UIElement]] = []
    for elem in elements:
        s = score_element(elem, quoted, core, core_tokens, hinted_role)
        if s > 0:
            ranked.append((s, -elem.area, elem))
    if not ranked:
        return None, "no_match"
    ranked.sort(key=lambda item: (-item[0], -item[1]))

    best_score, _, best = ranked[0]
    if best_score < MIN_CONFIDENCE:
        return None, "low_confidence"
    for second_score, _, other in ranked[1:]:
        if best_score - second_score >= MIN_MARGIN:
            break
        if not _is_duplicate(best, other):
            return None, "ambiguous"
    return best, "matched"


def _parse_json_elements(raw: str, source: str) -> list[UIElement]:
    lines = [ln.strip() for ln in (raw or "").splitlines() if ln.strip()]
    if not lines:
        return []
    try:
        data = json.loads(lines[-1])
    except ValueError:
        return []
    if not isinstance(data, list):
        return []
    out: list[UIElement] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        role = normalize_role(str(item.get("role") or ""))
        bounds = item.get("bounds")
        if not name or not isinstance(bounds, list) or len(bounds) != 4:
            continue
        try:
            x0, y0, x1, y1 = (int(round(float(v))) for v in bounds)
        except (TypeError, ValueError):
            continue
        if x1 - x0 >= 2 and y1 - y0 >= 2 and x1 > 0 and y1 > 0:
            out.append(UIElement(name=name[:160], role=role, bounds=(x0, y0, x1, y1), source=source))
    return out


# ---- Linux: AT-SPI2 -------------------------------------------------------------------------------------
_ATSPI_SCRIPT = r"""
import json, sys, time
import gi
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi

want_pid = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 0
want_app = (sys.argv[2] if len(sys.argv) > 2 else "").strip().lower()
max_nodes = int(sys.argv[3]) if len(sys.argv) > 3 else 800
max_depth = int(sys.argv[4]) if len(sys.argv) > 4 else 14
deadline = time.monotonic() + 1.4

KEEP = {
    "push button", "toggle button", "link", "entry", "text", "password text", "autocomplete",
    "menu item", "check menu item", "radio menu item", "menu", "page tab", "check box",
    "radio button", "combo box", "list item", "tree item", "icon",
}
out = []
seen = 0

def _walk(node, depth):
    global seen
    if node is None or depth > max_depth or seen >= max_nodes or time.monotonic() > deadline:
        return
    seen += 1
    try:
        role = (node.get_role_name() or "").lower()
    except Exception:
        return
    try:
        state = node.get_state_set()
        if state is not None and not state.contains(Atspi.StateType.SHOWING):
            return
    except Exception:
        pass
    if role in KEEP:
        try:
            name = (node.get_name() or "").strip()
            if not name and role in ("entry", "text"):
                name = (node.get_description() or "").strip()
            if name:
                comp = node.get_component_iface()
                if comp is not None:
                    ext = comp.get_extents(Atspi.CoordType.SCREEN)
                    if ext.width >= 2 and ext.height >= 2:
                        out.append({"name": name[:160], "role": role,
                                    "bounds": [ext.x, ext.y, ext.x + ext.width, ext.y + ext.height]})
        except Exception:
            pass
    try:
        n = min(node.get_child_count(), 120)
    except Exception:
        return
    for i in range(n):
        if seen >= max_nodes or time.monotonic() > deadline:
            break
        try:
            _walk(node.get_child_at_index(i), depth + 1)
        except Exception:
            continue

desktop = Atspi.get_desktop(0)
targets = []
try:
    count = desktop.get_child_count()
except Exception:
    count = 0
for i in range(count):
    try:
        app = desktop.get_child_at_index(i)
        if app is None:
            continue
        pid = 0
        try:
            pid = app.get_process_id()
        except Exception:
            pass
        app_name = (app.get_name() or "").lower()
        if want_pid and pid == want_pid:
            targets.append(app)
            break
        if want_app and want_app in app_name:
            targets.append(app)
    except Exception:
        continue

if not targets and not want_pid:
    for i in range(min(count, 4)):
        try:
            app = desktop.get_child_at_index(i)
            if app is not None:
                targets.append(app)
        except Exception:
            continue

for app in targets:
    _walk(app, 0)
print(json.dumps(out))
"""

_sys_python_atspi: str | None | bool = None  # False = checked and unavailable


def _find_atspi_python() -> str | None:
    global _sys_python_atspi
    if _sys_python_atspi is not None:
        return _sys_python_atspi or None
    candidates = []
    for p in ("/usr/bin/python3", shutil.which("python3")):
        # Compare abspath (not realpath): venv/bin/python often symlinks to the same binary as
        # /usr/bin/python3 while having isolated site-packages without system `gi`/Atspi.
        if p and p not in candidates and os.path.abspath(p) != os.path.abspath(sys.executable):
            candidates.append(p)
    for exe in candidates:
        try:
            res = subprocess.run(
                [exe, "-c", "import gi; gi.require_version('Atspi','2.0'); from gi.repository import Atspi"],
                capture_output=True, timeout=1.5,
            )
            if res.returncode == 0:
                _sys_python_atspi = exe
                return exe
        except Exception:
            continue
    _sys_python_atspi = False
    return None


def _read_atspi_inprocess(want_pid: int, want_app: str) -> list[UIElement] | None:
    try:
        import gi

        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi
    except Exception:
        return None
    ns = {"__name__": "__main__"}
    old_argv = sys.argv
    old_stdout = sys.stdout
    import io

    buf = io.StringIO()
    try:
        sys.argv = ["atspi", str(want_pid), want_app, str(MAX_NODES), str(MAX_DEPTH)]
        sys.stdout = buf
        exec(compile(_ATSPI_SCRIPT, "<atspi_probe>", "exec"), ns)  # noqa: S102
    except Exception:
        return []
    finally:
        sys.argv = old_argv
        sys.stdout = old_stdout
    return _parse_json_elements(buf.getvalue(), "atspi")


def _read_atspi(window: dict | None) -> list[UIElement]:
    want_pid = int(window.get("pid") or 0) if window else 0
    want_app = str(window.get("app") or "").strip().lower() if window else ""
    inproc = _read_atspi_inprocess(want_pid, want_app)
    if inproc is not None:
        return inproc
    exe = _find_atspi_python()
    if not exe:
        return []
    try:
        proc = subprocess.run(
            [exe, "-c", _ATSPI_SCRIPT, str(want_pid), want_app, str(MAX_NODES), str(MAX_DEPTH)],
            capture_output=True, text=True, timeout=PROBE_TIMEOUT_S,
        )
    except Exception:
        return []
    if proc.returncode != 0:
        return []
    return _parse_json_elements(proc.stdout, "atspi")


# ---- Windows: UI Automation (built-in PowerShell) -------------------------------------------------------
_UIA_PS_SCRIPT = r"""
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::FocusedElement
if ($null -eq $root) { Write-Output '[]'; exit 0 }
$win = $root
$condWin = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
    [System.Windows.Automation.ControlType]::Window)
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
for ($i=0; $i -lt 10; $i++) {
    $p = $walker.GetParent($win)
    if ($null -eq $p -or $p -eq [System.Windows.Automation.AutomationElement]::RootElement) { break }
    $win = $p
    if ($win.Current.ControlType -eq [System.Windows.Automation.ControlType]::Window) { break }
}
$types = @(
    [System.Windows.Automation.ControlType]::Button,
    [System.Windows.Automation.ControlType]::Hyperlink,
    [System.Windows.Automation.ControlType]::Edit,
    [System.Windows.Automation.ControlType]::MenuItem,
    [System.Windows.Automation.ControlType]::TabItem,
    [System.Windows.Automation.ControlType]::CheckBox,
    [System.Windows.Automation.ControlType]::RadioButton,
    [System.Windows.Automation.ControlType]::ComboBox,
    [System.Windows.Automation.ControlType]::ListItem
)
$conds = $types | ForEach-Object {
    New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::ControlTypeProperty, $_)
}
$or = New-Object System.Windows.Automation.OrCondition($conds)
$els = $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, $or)
$out = @()
$limit = [Math]::Min($els.Count, 400)
for ($i=0; $i -lt $limit; $i++) {
    $e = $els.Item($i)
    $c = $e.Current
    if ($c.IsOffscreen -or [string]::IsNullOrWhiteSpace($c.Name)) { continue }
    $r = $c.BoundingRectangle
    if ($r.Width -lt 2 -or $r.Height -lt 2 -or [double]::IsInfinity($r.Left)) { continue }
    $out += @{
        name = $c.Name.Substring(0, [Math]::Min(160, $c.Name.Length))
        role = $c.ControlType.ProgrammaticName
        bounds = @([int]$r.Left, [int]$r.Top, [int]($r.Left + $r.Width), [int]($r.Top + $r.Height))
    }
}
ConvertTo-Json -Compress -InputObject $out
"""


def _read_uia(window: dict | None) -> list[UIElement]:
    if not shutil.which("powershell"):
        return []
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _UIA_PS_SCRIPT],
            capture_output=True, text=True, timeout=PROBE_TIMEOUT_S + 1.0,
        )
    except Exception:
        return []
    if proc.returncode != 0:
        return []
    return _parse_json_elements(proc.stdout, "uia")


# ---- macOS: Accessibility (osascript JXA) ---------------------------------------------------------------
_AX_JXA_SCRIPT = r"""
function run() {
  const se = Application("System Events");
  const procs = se.processes.whose({frontmost: true});
  if (procs.length === 0) return "[]";
  const proc = procs[0];
  const wins = proc.windows();
  if (wins.length === 0) return "[]";
  const KEEP = {
    AXButton: 1, AXLink: 1, AXTextField: 1, AXTextArea: 1,
    AXMenuItem: 1, AXMenuButton: 1, AXCheckBox: 1, AXRadioButton: 1,
    AXPopUpButton: 1, AXComboBox: 1, AXTab: 1
  };
  const out = [];
  const maxNodes = 400;
  let seen = 0;
  function walk(el, depth) {
    if (seen >= maxNodes || depth > 10) return;
    seen++;
    let role = "";
    try { role = el.role(); } catch (e) { return; }
    if (KEEP[role]) {
      try {
        const name = (el.title() || el.description() || "").toString().trim();
        const pos = el.position();
        const size = el.size();
        if (name && pos && size && size[0] >= 2 && size[1] >= 2) {
          out.push({name: name.slice(0, 160), role: role,
                    bounds: [pos[0], pos[1], pos[0] + size[0], pos[1] + size[1]]});
        }
      } catch (e) {}
    }
    try {
      const kids = el.uiElements();
      for (let i = 0; i < Math.min(kids.length, 80); i++) {
        if (seen >= maxNodes) break;
        walk(kids[i], depth + 1);
      }
    } catch (e) {}
  }
  walk(wins[0], 0);
  return JSON.stringify(out);
}
"""


def _read_ax(window: dict | None) -> list[UIElement]:
    if not shutil.which("osascript"):
        return []
    try:
        proc = subprocess.run(
            ["osascript", "-l", "JavaScript", "-e", _AX_JXA_SCRIPT],
            capture_output=True, text=True, timeout=PROBE_TIMEOUT_S + 1.0,
        )
    except Exception:
        return []
    if proc.returncode != 0:
        return []
    return _parse_json_elements(proc.stdout, "ax")


_TREE_LOCK = threading.Lock()
_TREE_CACHE: tuple[tuple[int, str, str], float, list[UIElement]] | None = None


def invalidate_cache() -> None:
    global _TREE_CACHE
    with _TREE_LOCK:
        _TREE_CACHE = None


def read_elements(window: dict | None = None) -> list[UIElement]:
    """Read visible interactive controls for the active window using the OS accessibility API."""
    global _TREE_CACHE
    key = (
        int(window.get("pid") or 0) if window else 0,
        str(window.get("app") or "").strip().lower() if window else "",
        str(window.get("title") or "").strip() if window else "",
    )
    now = time.monotonic()
    with _TREE_LOCK:
        if _TREE_CACHE and _TREE_CACHE[0] == key and (now - _TREE_CACHE[1]) < TREE_CACHE_TTL_S:
            return _TREE_CACHE[2]
    try:
        if sys.platform == "win32":
            els = _read_uia(window)
        elif sys.platform == "darwin":
            els = _read_ax(window)
        elif sys.platform.startswith("linux"):
            els = _read_atspi(window)
        else:
            els = []
    except Exception:
        return []
    with _TREE_LOCK:
        _TREE_CACHE = (key, time.monotonic(), els)
    return els


def find_element(
    target: str,
    window: dict | None = None,
    reader: Callable[[dict | None], list[UIElement]] | None = None,
) -> tuple[UIElement | None, str]:
    """Try to resolve `target` directly from the OS accessibility tree / DOM.

    Returns (UIElement, 'matched') on high-confidence hit, or (None, reason) to fall back to vision.
    """
    # Skip expensive OS query immediately if target is clearly visual or ordinal with no quoted label.
    quoted, core, _, _ = parse_target(target)
    if not core and not quoted:
        return None, "empty_target"
    if not quoted and _VISUAL_OR_ORDINAL.search(target or ""):
        return None, "visual_query"
    elements = (reader or read_elements)(window)
    return match_target(target, elements)

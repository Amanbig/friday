"""Tell the user when a newer Friday is published on GitHub Releases.

Checked at most once a day, in the background, from packaged installs only (a source checkout updates with
git). Any failure (offline, rate limit, the repository not being public) is silent. Each new version is
announced once; after that it stays as a download link in the Settings window.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request

from friday.core import config, events, paths

RELEASES_API = "https://api.github.com/repos/Amanbig/friday/releases/latest"
RELEASES_PAGE = "https://github.com/Amanbig/friday/releases"
CHECK_EVERY_S = 24 * 3600
TIMEOUT_S = 8
DEFAULTS = {"check": True}

_VERSION = re.compile(r"^v?(\d+(?:\.\d+)*)(.*)$")


def settings(data: dict | None = None) -> dict:
    data = data if data is not None else config.read_config()
    return {**DEFAULTS, **dict(data.get("updates", {}))}


def parse(version: str) -> tuple | None:
    """A sortable key for "0.3.0", "v0.3.0", "0.3.0rc1", "0.3.1.dev2". None if it isn't a version.
    A pre-release or dev build sorts before the release it leads up to."""
    m = _VERSION.match(version.strip().split("+")[0])
    if not m:
        return None
    numbers = [int(n) for n in m.group(1).split(".")]
    numbers += [0] * (3 - len(numbers))
    suffix = m.group(2).strip(".-_")
    return (*numbers, (1, "") if not suffix else (0, suffix))


def is_newer(latest: str, current: str) -> bool:
    a, b = parse(latest), parse(current)
    return a is not None and b is not None and a > b


def from_source(current: str) -> bool:
    """Running from a git checkout (hatch-vcs adds "+g<commit>"), or the version couldn't be read."""
    return "+" in current or parse(current) is None


def _cache_file():
    return paths.data_dir() / "update_check.json"


def _read_cache() -> dict:
    try:
        data = json.loads(_cache_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_cache(data: dict) -> None:
    try:
        path = _cache_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass


def _fetch() -> tuple[str, str] | None:
    """(version, release page) of the latest release, or None if GitHub answered without one
    (404 while the repository is private, 403 when rate-limited). Raises OSError when offline."""
    request = urllib.request.Request(RELEASES_API, headers={
        "Accept": "application/vnd.github+json", "User-Agent": "friday-update-check"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            release = json.loads(response.read(1_000_000).decode("utf-8"))
    except urllib.error.HTTPError:
        return None
    except ValueError:
        return None
    if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
        return None
    tag = str(release.get("tag_name", ""))
    if parse(tag) is None:
        return None
    url = str(release.get("html_url", ""))
    if not url.startswith(RELEASES_PAGE + "/"):  # only ever offer a link to this project's own releases
        url = RELEASES_PAGE
    return tag.removeprefix("v"), url


def check(current: str, force: bool = False, now: float | None = None) -> dict | None:
    """{"version", "url"} if a newer release than `current` exists, else None. Asks GitHub at most once a day."""
    now = time.time() if now is None else now
    cache = _read_cache()
    last = cache.get("checked")
    if force or not isinstance(last, (int, float)) or not 0 <= now - last < CHECK_EVERY_S:
        try:
            found = _fetch()
        except (OSError, TimeoutError):
            found = False  # offline: try again next start, keep what we knew
        if found is not False:
            cache["checked"] = now
            cache["latest"], cache["url"] = found if found else ("", "")
            _write_cache(cache)
    latest = str(cache.get("latest", ""))
    if latest and is_newer(latest, current):
        return {"version": latest, "url": str(cache.get("url") or RELEASES_PAGE)}
    return None


def pending(current: str | None = None) -> dict | None:
    """The newer release found by the last check, without asking GitHub (for the Settings window)."""
    current = current if current is not None else _current()
    if from_source(current):
        return None
    cache = _read_cache()
    latest = str(cache.get("latest", ""))
    if latest and is_newer(latest, current):
        return {"version": latest, "url": str(cache.get("url") or RELEASES_PAGE)}
    return None


def _current() -> str:
    from friday.cli import _version

    return _version()


def check_and_announce(current: str | None = None) -> dict | None:
    """Check (if enabled and not a source checkout) and say so once per new version."""
    current = current if current is not None else _current()
    try:
        if not settings()["check"] or from_source(current):
            return None
    except Exception:
        return None
    update = check(current)
    if update:
        cache = _read_cache()
        if cache.get("announced") != update["version"]:
            cache["announced"] = update["version"]
            _write_cache(cache)
            events.bus.publish("announce", f"Friday {update['version']} is available. "
                                           "The download link is in Settings.")
    return update


def start_background_check(delay_s: float = 5.0) -> None:
    """Run check_and_announce a few seconds after start-up, so it doesn't talk over the greeting."""
    def work() -> None:
        time.sleep(delay_s)
        try:
            check_and_announce()
        except Exception:
            pass

    threading.Thread(target=work, daemon=True, name="update-check").start()

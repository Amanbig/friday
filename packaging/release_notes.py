"""Build the text of a GitHub Release from release_notes/.

    python packaging/release_notes.py 0.1.0 out/RELEASE_BODY.md     # writes the body
    python packaging/release_notes.py 0.1.0 --check                 # only checks a notes file exists

A version's notes live in release_notes/v<version>.md. A pre-release (0.1.0-rc.1) may have its own file;
otherwise it uses the notes of the version it leads up to (v0.1.0.md) under a pre-release banner.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOTES_DIR = ROOT / "release_notes"
VERSION_RE = re.compile(r"^(\d+\.\d+\.\d+)(-[0-9A-Za-z.]+)?$")

DOWNLOADS = """
---

## Which file do I need?

| System | File |
|---|---|
| Debian, Ubuntu, Mint | `friday_{v}_amd64.deb`: `sudo apt install ./friday_{v}_amd64.deb` |
| Fedora, RHEL, openSUSE | `friday-{v}.x86_64.rpm`: `sudo dnf install ./friday-{v}.x86_64.rpm` |
| Other Linux | `friday-{v}-linux-x86_64.tar.xz`: unpack (`tar -xf`) and run `Friday/Friday` |
| Windows 10/11 | `Friday-Setup-{v}.exe` (or the `.zip` without an installer) |
| macOS, Apple silicon | `Friday-{v}-macos-arm64.dmg` (if it isn't listed yet, the Intel one works too, through Rosetta) |
| macOS, Intel | `Friday-{v}-macos-x86_64.dmg` |

The voice and speech models are not inside these files; Friday downloads them on first run (about 200 MB).
The installers are not code-signed yet: on Windows choose **More info > Run anyway**, on macOS right-click
Friday and choose **Open**. Check downloads against `SHA256SUMS.txt`. Full instructions are in the
[README](https://github.com/Amanbig/friday#install).
"""


def notes_file(version: str) -> tuple[Path, bool]:
    """(notes file to use, whether it is the base version's file used for a pre-release)."""
    match = VERSION_RE.match(version)
    if not match:
        raise ValueError(f"'{version}' is not a version like 1.2.3 or 1.2.3-rc.1")
    exact = NOTES_DIR / f"v{version}.md"
    if exact.exists():
        return exact, False
    base, suffix = match.groups()
    if suffix and (NOTES_DIR / f"v{base}.md").exists():
        return NOTES_DIR / f"v{base}.md", True
    raise FileNotFoundError(
        f"No release notes for {version}. Add release_notes/v{version}.md"
        + (f" (or release_notes/v{base}.md)" if suffix else "") + " and list it in release_notes.md.")


def body(version: str) -> str:
    path, borrowed = notes_file(version)
    text = path.read_text(encoding="utf-8").strip()
    text = re.sub(r"^# .*\n+", "", text, count=1)  # the release title already says "Friday vX"
    if borrowed:
        base = VERSION_RE.match(version).group(1)
        text = (f"> **Pre-release** {version} of Friday {base}, for testing before the final release. "
                f"Expect rough edges.\n\n" + text)
    return text + "\n" + DOWNLOADS.format(v=version)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    version, target = argv
    try:
        text = body(version)
    except (ValueError, FileNotFoundError) as exc:
        print(f"::error::{exc}")
        return 1
    if target == "--check":
        print(f"Release notes for {version}: {notes_file(version)[0].relative_to(ROOT)}")
        return 0
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    Path(target).write_text(text, encoding="utf-8")
    print(f"Wrote {target} from {notes_file(version)[0].relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

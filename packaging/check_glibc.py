"""Fail if a Linux build needs a newer glibc than the oldest system Friday supports.

    python packaging/check_glibc.py dist/Friday [--max 2.39]

PyInstaller copies some system libraries from the build machine into the app. Each one only runs on systems
whose glibc is at least as new as the build machine's, so a build made on a too-new system won't start on
older ones ("version `GLIBC_2.43' not found"). The release builds on Ubuntu 24.04 (glibc 2.39).
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

DEFAULT_MAX = "2.39"  # Ubuntu 24.04, Linux Mint 22, Debian 13 and Fedora 40 have this or newer
VERSION = re.compile(rb"GLIBC_(\d+)\.(\d+)")


def needed(path: Path) -> tuple[int, int] | None:
    """The newest glibc version an ELF file asks for, or None if it isn't a dynamic ELF file."""
    try:
        if path.read_bytes()[:4] != b"\x7fELF":
            return None
    except OSError:
        return None
    out = subprocess.run(["objdump", "-T", str(path)], capture_output=True).stdout
    versions = {(int(a), int(b)) for a, b in VERSION.findall(out)}
    return max(versions) if versions else None


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    root = Path(argv[0])
    limit = tuple(int(x) for x in (argv[argv.index("--max") + 1] if "--max" in argv else DEFAULT_MAX).split("."))
    too_new, newest, checked = [], (0, 0), 0
    for path in sorted(p for p in root.rglob("*") if p.is_file() and not p.is_symlink()):
        version = needed(path)
        if version is None:
            continue
        checked += 1
        newest = max(newest, version)
        if version > limit:
            too_new.append((version, path.relative_to(root)))
    print(f"Checked {checked} binaries; the newest glibc any of them needs is {newest[0]}.{newest[1]} "
          f"(limit {limit[0]}.{limit[1]}).")
    for version, path in too_new:
        print(f"::error::{path} needs glibc {version[0]}.{version[1]}, newer than {limit[0]}.{limit[1]}. "
              "Build on an older system (see the comment in build.yml).")
    return 1 if too_new else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

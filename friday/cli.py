"""Friday command line.

Default: overlay + voice (wake word "Friday").
  --text         type commands in the terminal instead of using the mic
  --no-overlay   run without the HUD (terminal / headless)
  --mute         don't speak replies aloud
  --demo         HUD only, with fake states and audio levels
  --paths        print where config and data are stored
  --selftest     check that every component works in this install
  --install-autostart / --remove-autostart   start Friday at login
"""
from __future__ import annotations

import argparse
import math
import sys
import threading
import time

from friday.core import errors, events


def demo() -> None:
    script = [
        (events.IDLE, "", 3),
        (events.LISTENING, "Friday, open the browser", 4),
        (events.THINKING, "Planning...", 3),
        (events.SPEAKING, "Opening the browser now, boss.", 4),
    ]
    while True:
        for state, text, seconds in script:
            events.bus.publish("state", state)
            events.bus.publish("transcript", text)
            end = time.time() + seconds
            while time.time() < end:
                active = state in (events.LISTENING, events.SPEAKING)
                level = (0.5 + 0.5 * math.sin(time.time() * 9)) if active else 0.0
                events.bus.publish("level", level)
                time.sleep(0.04)


def stdin_loop(assistant) -> None:
    print("Type commands (Ctrl+D to quit).", flush=True)
    for line in sys.stdin:
        line = line.strip()
        if line:
            assistant.handle(line)


def _version() -> str:
    try:
        from friday._version import version

        return version
    except ImportError:
        try:
            from importlib.metadata import version

            return version("friday")
        except Exception:
            return "unknown"


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--sandbox-run":  # internal: used by packaged builds
        from friday.tools import sandbox_runner

        sandbox_runner.main(sys.argv[2:])
        return 0

    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":  # checks this install; used by CI on packaged builds
        from friday import selftest

        return selftest.run()

    parser = argparse.ArgumentParser(description="Friday voice assistant")
    parser.add_argument("--version", action="version", version=f"Friday {_version()}")
    parser.add_argument("--text", action="store_true")
    parser.add_argument("--no-overlay", action="store_true")
    parser.add_argument("--mute", action="store_true")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--paths", action="store_true", help="print where config and data are stored")
    parser.add_argument("--install-autostart", action="store_true", help="start Friday when you log in")
    parser.add_argument("--remove-autostart", action="store_true", help="stop starting Friday at login")
    args = parser.parse_args()

    if args.install_autostart or args.remove_autostart:
        from friday import autostart

        autostart.set_enabled(args.install_autostart)
        print("Friday will start at login." if args.install_autostart else "Autostart removed.")
        return 0

    if args.paths:
        from friday.core import paths

        print(f"config: {paths.config_file()}\nkeys:   {paths.env_file()}\ndata:   {paths.data_dir()}\n"
              f"tools:  {paths.tools_dir()}  (tools Friday wrote; its own git repo)\nlogs:   {paths.logs_dir()}")
        return 0

    errors.install_hooks()
    assistant = None
    if args.demo:
        threading.Thread(target=demo, daemon=True).start()
    else:
        from friday.core.assistant import Assistant

        assistant = Assistant(mute=args.mute, listen=not args.text)

    if args.no_overlay:
        try:
            if args.text and assistant:
                stdin_loop(assistant)
            else:
                threading.Event().wait()
        except KeyboardInterrupt:
            pass
        return 0

    if args.text and assistant:
        threading.Thread(target=stdin_loop, args=(assistant,), daemon=True).start()
    from friday.overlay.app import run

    return run()


if __name__ == "__main__":
    sys.exit(main())

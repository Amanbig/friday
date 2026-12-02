"""Friday command line.

Default: overlay + voice (wake word "Friday").
  --text         type commands in the terminal instead of using the mic
  --no-overlay   run without the HUD (terminal / headless)
  --mute         don't speak replies aloud
  --demo         HUD only, with fake states and audio levels
  --paths        print where config and data are stored
"""
from __future__ import annotations

import argparse
import math
import sys
import threading
import time

from friday.core import events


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


def build_assistant(mute: bool):
    """Create the brain and speech output. Returns a function that handles one command."""
    from friday.core import hotkey
    from friday.core.brain import Brain
    from friday.core.config import load_llm_config
    from friday.core.permissions import confirmation
    from friday.core.tools import registry
    import friday.tools  # noqa: F401  (registers built-in and generated tools)

    config = load_llm_config()
    brain = Brain(config, registry)
    hotkey.start()

    tts = None
    if mute:
        confirmation.set_speaker(lambda text: print(f"[friday asks] {text}", flush=True))
    else:
        from friday.core.voice_output import VoiceOutput

        tts = VoiceOutput()
        confirmation.set_speaker(tts.say)
        tts.say("Friday online.")
    print(f"[friday] provider={config.provider} model={config.model} tools={len(registry.names())}", flush=True)

    def handle(command: str) -> None:
        events.bus.publish("transcript", command)
        reply = brain.respond(command)
        print(f"[friday] {reply}", flush=True)
        if tts:
            tts.say(reply)
        else:
            events.bus.publish("transcript", reply)
            events.bus.publish("state", events.IDLE)

    return handle


def stdin_loop(handle) -> None:
    print("Type commands (Ctrl+D to quit).", flush=True)
    for line in sys.stdin:
        line = line.strip()
        if line:
            handle(line)


def main() -> int:
    parser = argparse.ArgumentParser(description="Friday voice assistant")
    parser.add_argument("--text", action="store_true")
    parser.add_argument("--no-overlay", action="store_true")
    parser.add_argument("--mute", action="store_true")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--paths", action="store_true", help="print where config and data are stored")
    args = parser.parse_args()

    if args.paths:
        from friday.core import paths

        print(f"config: {paths.config_file()}\nkeys:   {paths.env_file()}\ndata:   {paths.data_dir()}")
        return 0

    handle = None
    if args.demo:
        threading.Thread(target=demo, daemon=True).start()
    else:
        handle = build_assistant(mute=args.mute)
        if not args.text:
            from friday.core.voice_input import VoiceInput

            def on_command(cmd: str) -> None:
                print(f"[command] {cmd}", flush=True)
                threading.Thread(target=handle, args=(cmd,), daemon=True).start()

            VoiceInput(on_command=on_command).start()

    if args.no_overlay:
        try:
            if args.text and handle:
                stdin_loop(handle)
            else:
                threading.Event().wait()
        except KeyboardInterrupt:
            pass
        return 0

    if args.text and handle:
        threading.Thread(target=stdin_loop, args=(handle,), daemon=True).start()
    from friday.overlay.app import run

    return run()


if __name__ == "__main__":
    sys.exit(main())

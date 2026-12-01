"""Run the overlay. `--demo` cycles through states with fake audio levels."""
from __future__ import annotations

import math
import sys
import threading
import time

from friday.core import events
from friday.overlay.app import run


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


if __name__ == "__main__":
    if "--demo" in sys.argv:
        threading.Thread(target=demo, daemon=True).start()
    if "--voice" in sys.argv:
        from friday.core.voice_input import VoiceInput

        # Placeholder handler until the brain exists.
        VoiceInput(on_command=lambda cmd: print(f"[command] {cmd}", flush=True)).start()
    sys.exit(run())

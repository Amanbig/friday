"""Minimal thread-safe event bus. The core publishes; UIs subscribe."""
from __future__ import annotations

import threading
from collections import defaultdict
from typing import Any, Callable

# Assistant states shown by the overlay.
IDLE = "idle"
LISTENING = "listening"
THINKING = "thinking"
SPEAKING = "speaking"

Handler = Callable[[Any], None]


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)
        self._lock = threading.Lock()

    def subscribe(self, topic: str, handler: Handler) -> None:
        with self._lock:
            self._handlers[topic].append(handler)

    def unsubscribe(self, topic: str, handler: Handler) -> None:
        with self._lock:
            if handler in self._handlers[topic]:
                self._handlers[topic].remove(handler)

    def publish(self, topic: str, payload: Any = None) -> None:
        with self._lock:
            handlers = list(self._handlers[topic])
        for handler in handlers:
            handler(payload)


bus = EventBus()


# Set while Friday is talking; voice input ignores the mic during this time.
speaking = threading.Event()

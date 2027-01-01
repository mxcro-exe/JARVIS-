"""Tiny synchronous event bus used to broadcast app events (actions, alerts)."""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any, Callable

logger = logging.getLogger("jarvis.events")

Listener = Callable[[dict], None]


class EventBus:
    def __init__(self) -> None:
        self._listeners: dict[str, list[Listener]] = defaultdict(list)

    def subscribe(self, event: str, listener: Listener) -> None:
        self._listeners[event].append(listener)

    def unsubscribe(self, event: str, listener: Listener) -> None:
        if listener in self._listeners[event]:
            self._listeners[event].remove(listener)

    def emit(self, event: str, payload: Any = None) -> None:
        data = payload if isinstance(payload, dict) else {"value": payload}
        data.setdefault("event", event)
        for listener in list(self._listeners.get(event, [])) + list(self._listeners.get("*", [])):
            try:
                listener(data)
            except Exception:
                logger.exception("Event listener failed for %s", event)

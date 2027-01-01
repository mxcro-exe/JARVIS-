"""Internet connectivity detector with caching and EventBus notifications."""
from __future__ import annotations

import logging
import socket
import threading
import time

logger = logging.getLogger("jarvis.brain.connectivity")


class ConnectivityMonitor:
    """Checks online/offline status without blocking every call."""

    def __init__(self, bus=None, interval_seconds: float = 15.0) -> None:
        self.bus = bus
        self.interval_seconds = interval_seconds
        self._last_checked = 0.0
        self._online: bool | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @staticmethod
    def probe(timeout: float = 1.5) -> bool:
        for host, port in (("1.1.1.1", 53), ("8.8.8.8", 53), ("duckduckgo.com", 443)):
            try:
                with socket.create_connection((host, port), timeout=timeout):
                    return True
            except OSError:
                continue
        return False

    def is_online(self, force: bool = False) -> bool:
        with self._lock:
            now = time.monotonic()
            if not force and self._online is not None and (now - self._last_checked) < self.interval_seconds:
                return self._online
            state = self.probe()
            prev = self._online
            self._online = state
            self._last_checked = now
        if prev is not None and prev != state and self.bus is not None:
            self.bus.emit("network.changed", {"online": state})
        return state

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="jarvis-net-monitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        self.is_online(force=True)
        while not self._stop.wait(self.interval_seconds):
            self.is_online(force=True)

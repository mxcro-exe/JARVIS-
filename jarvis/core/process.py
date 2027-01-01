"""Unified hidden subprocess execution and strict JARVIS-only child PID tracking."""
from __future__ import annotations

import atexit
import logging
import os
import subprocess
import threading
import time
from typing import Any, Sequence

logger = logging.getLogger("jarvis.core.process")


def hidden_subprocess_kwargs(
    *,
    hide_window: bool = True,
    sw_hide: bool = True,
    capture_output: bool = True,
    detach_stdio: bool = True,
) -> dict[str, Any]:
    """Return Windows-safe kwargs that keep child consoles completely hidden."""
    kwargs: dict[str, Any] = {}
    if os.name == "nt" and hide_window:
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        if sw_hide:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
            kwargs["startupinfo"] = si
    if detach_stdio:
        kwargs["stdin"] = subprocess.DEVNULL
    if capture_output:
        kwargs["stdout"] = subprocess.PIPE
        kwargs["stderr"] = subprocess.PIPE
    return kwargs


def run_hidden(
    argv: Sequence[str] | str,
    *,
    timeout: float | None = 30,
    text: bool = True,
    check: bool = False,
    shell: bool = False,
    hide_window: bool = True,
    extra_kwargs: dict[str, Any] | None = None,
) -> subprocess.CompletedProcess:
    """Execute a short-lived child command cleanly without flashing any console window."""
    kw = hidden_subprocess_kwargs(hide_window=hide_window, capture_output=False, detach_stdio=True)
    kw["capture_output"] = True
    kw["text"] = text
    if text:
        kw["errors"] = "replace"
    if shell:
        kw["shell"] = True
    if extra_kwargs:
        kw.update(extra_kwargs)
    return subprocess.run(argv, timeout=timeout, check=check, **kw)


class ProcessTracker:
    """Tracks ONLY child processes explicitly spawned by JARVIS itself for isolated cleanup."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._children: dict[int, tuple[subprocess.Popen, str]] = {}

    def register(self, proc: subprocess.Popen, label: str = "child") -> subprocess.Popen:
        """Register an existing Popen child owned by JARVIS."""
        if proc is None or proc.pid is None:
            return proc
        with self._lock:
            self._prune_locked()
            self._children[int(proc.pid)] = (proc, label)
        return proc

    def popen_hidden(
        self,
        argv: Sequence[str],
        *,
        label: str = "child",
        hide_window: bool = True,
        sw_hide: bool = True,
        capture_output: bool = True,
        text: bool = True,
        **extra_kwargs: Any,
    ) -> subprocess.Popen:
        """Spawn a hidden background child process and record its PID for JARVIS-only cleanup."""
        kw = hidden_subprocess_kwargs(
            hide_window=hide_window,
            sw_hide=sw_hide,
            capture_output=False,
            detach_stdio=("stdin" not in extra_kwargs),
        )
        if capture_output:
            kw.setdefault("stdout", subprocess.PIPE)
            kw.setdefault("stderr", subprocess.PIPE)
        else:
            kw.setdefault("stdout", subprocess.DEVNULL)
            kw.setdefault("stderr", subprocess.DEVNULL)
        if text:
            kw.setdefault("text", True)
            kw.setdefault("errors", "replace")
        if os.name == "nt":
            kw.setdefault("close_fds", True)
        kw.update(extra_kwargs)
        proc = subprocess.Popen(list(argv), **kw)
        return self.register(proc, label=label)

    def _prune_locked(self) -> None:
        dead = [pid for pid, (proc, _lbl) in self._children.items() if proc.poll() is not None]
        for pid in dead:
            self._children.pop(pid, None)

    def tracked_pids(self) -> dict[int, str]:
        with self._lock:
            self._prune_locked()
            return {pid: lbl for pid, (_p, lbl) in self._children.items()}

    def terminate_pid(self, pid: int, timeout: float = 1.5) -> bool:
        """Terminate ONLY a specific child PID spawned by JARVIS."""
        with self._lock:
            entry = self._children.get(int(pid))
            if not entry:
                return False
            proc, label = entry
        if proc.poll() is not None:
            with self._lock:
                self._children.pop(int(pid), None)
            return True
        try:
            proc.terminate()
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
                proc.wait(timeout=1.0)
            except Exception:
                pass
        except Exception:
            logger.debug("Error stopping tracked child %s (%s)", pid, label, exc_info=True)
        with self._lock:
            self._children.pop(int(pid), None)
        return True

    def cleanup_all(self, timeout_per_proc: float = 1.5) -> int:
        """Stop all live child processes spawned by JARVIS without touching any external process."""
        with self._lock:
            self._prune_locked()
            items = list(self._children.items())
        cleaned = 0
        for pid, (proc, label) in items:
            if proc.poll() is None:
                logger.info("Stopping JARVIS child process pid=%s (%s)", pid, label)
                self.terminate_pid(pid, timeout=timeout_per_proc)
                cleaned += 1
            else:
                with self._lock:
                    self._children.pop(pid, None)
        return cleaned


_GLOBAL_TRACKER = ProcessTracker()
atexit.register(_GLOBAL_TRACKER.cleanup_all)


def get_global_process_tracker() -> ProcessTracker:
    return _GLOBAL_TRACKER

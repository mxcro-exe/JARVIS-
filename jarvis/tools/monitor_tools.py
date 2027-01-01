"""Background system monitors (battery, disk, CPU/RAM/temp, clipboard) + alert tools."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

from ..core.db import utc_now
from ..core.scheduler import in_quiet_hours
from .registry import RISK_SAFE, tool

logger = logging.getLogger("jarvis.tools.monitor")


class MonitorService:
    """Polls PC health and clipboard changes, emitting EventBus alerts with cooldown."""

    def __init__(self, db, bus, config) -> None:
        self.db = db
        self.bus = bus
        self.config = config
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_alert: dict[str, float] = {}
        self._battery_alerted_levels: set[int] = set()
        self._was_plugged: bool | None = None
        self._last_clip: str = ""
        self.latest_snapshot: dict[str, Any] = {}

    def _can_alert(self, key: str, cooldown_seconds: float = 300.0) -> bool:
        now = time.monotonic()
        last = self._last_alert.get(key, 0.0)
        if now - last < cooldown_seconds:
            return False
        self._last_alert[key] = now
        return True

    def _emit_alert(self, kind: str, title: str, message: str, level: str = "warning") -> dict[str, Any]:
        payload = {
            "kind": kind,
            "title": title,
            "message": message,
            "level": level,
            "quiet": in_quiet_hours(self.config),
        }
        if self.bus is not None:
            self.bus.emit("alert", payload)
        return payload

    def check_once(self) -> list[dict[str, Any]]:
        import psutil

        alerts: list[dict[str, Any]] = []
        cpu = float(psutil.cpu_percent(interval=None))
        mem = psutil.virtual_memory()
        disks = []
        for part in psutil.disk_partitions(all=False):
            try:
                usage = psutil.disk_usage(part.mountpoint)
            except OSError:
                continue
            free_gb = round(usage.free / (1024 ** 3), 1)
            disks.append({"mount": part.mountpoint, "free_gb": free_gb, "percent_used": usage.percent})
            low_gb = float(self.config.get("alerts.disk_low_gb", 10.0))
            if self.config.get("alerts.storage_enabled", True) and free_gb < low_gb:
                if self._can_alert(f"disk:{part.mountpoint}", 1800):
                    alerts.append(
                        self._emit_alert(
                            "storage",
                            "Low Disk Space",
                            f"Drive {part.mountpoint} has only {free_gb} GB free.",
                            level="warning",
                        )
                    )

        bat_info = None
        try:
            bat = psutil.sensors_battery()
        except NotImplementedError:
            bat = None
        if bat is not None:
            pct = int(round(bat.percent))
            plugged = bool(bat.power_plugged)
            bat_info = {"percent": pct, "plugged_in": plugged}
            if self.config.get("alerts.battery_enabled", True):
                if plugged:
                    self._battery_alerted_levels.clear()
                    if self._was_plugged is not None and pct >= 99 and self._can_alert("battery_full", 1800):
                        alerts.append(
                            self._emit_alert("battery", "Battery Full", "Laptop battery is fully charged (100%).", level="info")
                        )
                else:
                    thresholds = sorted(self.config.get("alerts.battery_thresholds", [20, 10, 5]), reverse=True)
                    for th in thresholds:
                        if pct <= int(th) and int(th) not in self._battery_alerted_levels:
                            self._battery_alerted_levels.add(int(th))
                            lvl = "critical" if int(th) <= 10 else "warning"
                            alerts.append(
                                self._emit_alert("battery", "Low Battery", f"Battery is at {pct}%. Plug in charger.", level=lvl)
                            )
                            break
            self._was_plugged = plugged

        if self.config.get("alerts.health_enabled", True):
            cpu_th = float(self.config.get("alerts.cpu_threshold", 92))
            ram_th = float(self.config.get("alerts.ram_threshold", 90))
            temp_th = float(self.config.get("alerts.temp_threshold", 85.0))
            if cpu >= cpu_th and self._can_alert("cpu_high", 300):
                alerts.append(self._emit_alert("health", "High CPU Usage", f"CPU load is at {cpu:.0f}%."))
            if mem.percent >= ram_th and self._can_alert("ram_high", 300):
                alerts.append(self._emit_alert("health", "High RAM Usage", f"Memory usage is at {mem.percent:.0f}%."))
            max_temp_c = self._read_max_temp_c(psutil)
            if max_temp_c is not None and max_temp_c >= temp_th and self._can_alert("temp_high", 300):
                alerts.append(self._emit_alert("health", "High Temperature", f"System temperature reached {max_temp_c:.1f}°C.", level="critical"))
        else:
            max_temp_c = None

        self.latest_snapshot = {
            "cpu_percent": cpu,
            "ram_percent": mem.percent,
            "max_temp_c": max_temp_c,
            "disks": disks,
            "battery": bat_info,
        }
        return alerts

    @staticmethod
    def _read_max_temp_c(psutil_mod) -> float | None:
        fn = getattr(psutil_mod, "sensors_temperatures", None)
        if not callable(fn):
            return None
        try:
            readings = fn() or {}
        except Exception:
            return None
        temps = [
            float(entry.current)
            for entries in readings.values()
            for entry in entries
            if getattr(entry, "current", None) is not None
        ]
        return round(max(temps), 1) if temps else None

    def poll_clipboard(self) -> None:
        if not self.config.get("alerts.clipboard_history_enabled", True):
            return
        try:
            import pyperclip

            text = pyperclip.paste() or ""
        except Exception:
            return
        if text and text != self._last_clip and len(text) <= 8000:
            self._last_clip = text
            self.db.execute("INSERT INTO clipboard_history (ts, text) VALUES (?, ?)", (utc_now(), text))

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="jarvis-monitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        tick_count = 0
        while not self._stop.wait(5.0):
            try:
                self.poll_clipboard()
                if tick_count % 3 == 0:
                    self.check_once()
                tick_count += 1
            except Exception:
                logger.exception("Monitor loop failed")


@tool(
    name="get_alerts_status",
    description="Show current alert thresholds (battery, disk, CPU/RAM, quiet hours) and live health snapshot.",
    risk=RISK_SAFE,
)
def get_alerts_status(ctx) -> dict:
    monitor = getattr(ctx, "extras", {}).get("monitor")
    snapshot = monitor.latest_snapshot if monitor else {}
    return {
        "battery_enabled": bool(ctx.config.get("alerts.battery_enabled", True)),
        "battery_thresholds": ctx.config.get("alerts.battery_thresholds", [20, 10, 5]),
        "storage_enabled": bool(ctx.config.get("alerts.storage_enabled", True)),
        "disk_low_gb": ctx.config.get("alerts.disk_low_gb", 10.0),
        "temp_threshold": ctx.config.get("alerts.temp_threshold", 85.0),
        "quiet_hours_enabled": bool(ctx.config.get("alerts.quiet_hours_enabled", False)),
        "quiet_start": ctx.config.get("alerts.quiet_start", "23:00"),
        "quiet_end": ctx.config.get("alerts.quiet_end", "07:00"),
        "snapshot": snapshot,
    }


@tool(
    name="configure_alerts",
    description="Update battery/disk/quiet-hours alert thresholds.",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "battery_thresholds": {"type": "array", "items": {"type": "integer"}},
            "disk_low_gb": {"type": "number", "minimum": 1, "maximum": 500},
            "quiet_hours_enabled": {"type": "boolean"},
            "quiet_start": {"type": "string", "description": "HH:MM 24h format"},
            "quiet_end": {"type": "string", "description": "HH:MM 24h format"},
        },
    },
)
def configure_alerts(
    ctx,
    battery_thresholds: list[int] | None = None,
    disk_low_gb: float | None = None,
    quiet_hours_enabled: bool | None = None,
    quiet_start: str | None = None,
    quiet_end: str | None = None,
) -> dict:
    if battery_thresholds is not None:
        ctx.config.set("alerts.battery_thresholds", [int(x) for x in battery_thresholds])
    if disk_low_gb is not None:
        ctx.config.set("alerts.disk_low_gb", float(disk_low_gb))
    if quiet_hours_enabled is not None:
        ctx.config.set("alerts.quiet_hours_enabled", bool(quiet_hours_enabled))
    if quiet_start is not None:
        ctx.config.set("alerts.quiet_start", quiet_start.strip())
    if quiet_end is not None:
        ctx.config.set("alerts.quiet_end", quiet_end.strip())
    return get_alerts_status(ctx)

"""Background scheduler for reminders, alarms, timers, and quiet hours."""
from __future__ import annotations

import datetime as _dt
import logging
import threading
import time
from typing import Any

from .db import utc_now

logger = logging.getLogger("jarvis.core.scheduler")


def in_quiet_hours(config, now: _dt.datetime | None = None) -> bool:
    if not config.get("alerts.quiet_hours_enabled", False):
        return False
    start_str = str(config.get("alerts.quiet_start", "23:00"))
    end_str = str(config.get("alerts.quiet_end", "07:00"))
    try:
        sh, sm = [int(x) for x in start_str.split(":")]
        eh, em = [int(x) for x in end_str.split(":")]
    except ValueError:
        return False
    now = now or _dt.datetime.now()
    cur = now.hour * 60 + now.minute
    start = sh * 60 + sm
    end = eh * 60 + em
    if start <= end:
        return start <= cur < end
    return cur >= start or cur < end


class SchedulerService:
    """SQLite-backed reminder, alarm, and Pomodoro timer daemon."""

    def __init__(self, db, bus, config) -> None:
        self.db = db
        self.bus = bus
        self.config = config
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def add_reminder(self, message: str, due_timestamp: float, kind: str = "reminder", repeat_seconds: int = 0) -> dict[str, Any]:
        cur = self.db.execute(
            "INSERT INTO reminders (ts, due_at, message, kind, repeat_seconds, done, fired) VALUES (?, ?, ?, ?, ?, 0, 0)",
            (utc_now(), float(due_timestamp), message.strip(), kind, int(repeat_seconds)),
        )
        return {
            "id": int(cur.lastrowid),
            "message": message.strip(),
            "kind": kind,
            "due_at": float(due_timestamp),
            "due_local": _dt.datetime.fromtimestamp(due_timestamp).strftime("%Y-%m-%d %H:%M:%S"),
        }

    def list_reminders(self, include_done: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM reminders" + ("" if include_done else " WHERE done = 0") + " ORDER BY due_at ASC"
        rows = self.db.query(sql)
        out = []
        for row in rows:
            out.append({
                "id": row["id"],
                "message": row["message"],
                "kind": row["kind"],
                "due_at": row["due_at"],
                "due_local": _dt.datetime.fromtimestamp(row["due_at"]).strftime("%Y-%m-%d %H:%M:%S"),
                "done": bool(row["done"]),
                "fired": bool(row["fired"]),
            })
        return out

    def mark_done(self, reminder_id: int) -> bool:
        cur = self.db.execute("UPDATE reminders SET done = 1 WHERE id = ?", (int(reminder_id),))
        return cur.rowcount > 0

    def delete_reminder(self, reminder_id: int) -> bool:
        cur = self.db.execute("DELETE FROM reminders WHERE id = ?", (int(reminder_id),))
        return cur.rowcount > 0

    def tick(self, now_ts: float | None = None) -> list[dict[str, Any]]:
        now_ts = time.time() if now_ts is None else now_ts
        due_rows = self.db.query(
            "SELECT * FROM reminders WHERE done = 0 AND fired = 0 AND due_at <= ? ORDER BY due_at ASC",
            (now_ts,),
        )
        fired_items: list[dict[str, Any]] = []
        quiet = in_quiet_hours(self.config)
        for row in due_rows:
            if row["repeat_seconds"] and row["repeat_seconds"] > 0:
                next_due = float(row["due_at"]) + int(row["repeat_seconds"])
                while next_due <= now_ts:
                    next_due += int(row["repeat_seconds"])
                self.db.execute("UPDATE reminders SET due_at = ? WHERE id = ?", (next_due, row["id"]))
            else:
                self.db.execute("UPDATE reminders SET fired = 1, done = 1 WHERE id = ?", (row["id"],))
            payload = {
                "id": row["id"],
                "kind": row["kind"],
                "message": row["message"],
                "quiet": quiet,
                "title": f"JARVIS {row['kind'].title()}",
                "level": "info",
            }
            fired_items.append(payload)
            if self.bus is not None:
                self.bus.emit("alert", payload)
                self.bus.emit(f"scheduler.{row['kind']}", payload)
        return fired_items

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="jarvis-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(1.0):
            try:
                self.tick()
            except Exception:
                logger.exception("Scheduler tick failed")

"""Daily-life productivity tools: reminders, alarms, Pomodoro, todos, notes, OCR, briefing, usage."""
from __future__ import annotations

import datetime as _dt
import re
import time
from typing import Any

from ..core.db import utc_now
from .registry import RISK_MEDIUM, RISK_SAFE, ToolError, tool


def _parse_when(when: str) -> float:
    text = (when or "").strip().lower()
    now = _dt.datetime.now()
    m_rel = re.match(r"^(?:in\s+)?(\d+(?:\.\d+)?)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours)$", text)
    if m_rel:
        amount = float(m_rel.group(1))
        unit = m_rel.group(2)[0]
        mult = {"s": 1, "m": 60, "h": 3600}[unit]
        return time.time() + amount * mult

    m_hm = re.match(r"^(?:at\s+)?(\d{1,2}):(\d{2})(?:\s*(am|pm))?$", text)
    if m_hm:
        hour, minute = int(m_hm.group(1)), int(m_hm.group(2))
        ampm = m_hm.group(3)
        if ampm == "pm" and hour < 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
        target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= now:
            target += _dt.timedelta(days=1)
        return target.timestamp()

    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return _dt.datetime.strptime(text, fmt).timestamp()
        except ValueError:
            continue
    raise ToolError(f"Could not understand time '{when}'. Try 'in 15 minutes', '07:00', or '2026-12-03 07:00'.")


def _get_scheduler(ctx):
    sched = getattr(ctx, "extras", {}).get("scheduler")
    if sched is None:
        from ..core.scheduler import SchedulerService

        sched = SchedulerService(ctx.db, ctx.bus, ctx.config)
        ctx.extras["scheduler"] = sched
    return sched


@tool(
    name="set_reminder",
    description="Set a reminder, alarm, or Pomodoro timer. Example when: 'in 25 minutes', '07:00', '7:30 am'.",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "message": {"type": "string", "maxLength": 300},
            "when": {"type": "string", "maxLength": 80, "description": "Relative ('in 10 minutes') or time ('07:00')."},
            "kind": {"type": "string", "enum": ["reminder", "alarm", "timer", "pomodoro"], "default": "reminder"},
        },
        "required": ["message", "when"],
    },
    aliases=["set_alarm", "set_timer", "start_pomodoro"],
)
def set_reminder(ctx, message: str, when: str, kind: str = "reminder") -> dict:
    due_ts = _parse_when(when)
    sched = _get_scheduler(ctx)
    return sched.add_reminder(message=message, due_timestamp=due_ts, kind=kind)


@tool(name="list_reminders", description="List active reminders, alarms, and timers.", risk=RISK_SAFE)
def list_reminders(ctx) -> dict:
    sched = _get_scheduler(ctx)
    items = sched.list_reminders(include_done=False)
    return {"count": len(items), "reminders": items}


@tool(
    name="complete_reminder",
    description="Dismiss or mark a reminder/alarm done by id.",
    risk=RISK_SAFE,
    parameters={"type": "object", "properties": {"reminder_id": {"type": "integer", "minimum": 1}}, "required": ["reminder_id"]},
)
def complete_reminder(ctx, reminder_id: int) -> dict:
    sched = _get_scheduler(ctx)
    if not sched.mark_done(reminder_id):
        raise ToolError(f"Reminder #{reminder_id} not found")
    return {"completed_id": reminder_id}


@tool(
    name="todo_add",
    description="Add a task to the to-do list.",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "maxLength": 400},
            "priority": {"type": "string", "enum": ["low", "normal", "high"], "default": "normal"},
            "due_date": {"type": "string", "default": ""},
        },
        "required": ["text"],
    },
    aliases=["add_todo", "add_task"],
)
def todo_add(ctx, text: str, priority: str = "normal", due_date: str = "") -> dict:
    cur = ctx.db.execute(
        "INSERT INTO todos (ts, text, priority, due_date, done) VALUES (?, ?, ?, ?, 0)",
        (utc_now(), text.strip(), priority, due_date.strip() or None),
    )
    return {"id": int(cur.lastrowid), "text": text.strip(), "priority": priority}


@tool(
    name="todo_list",
    description="Show tasks in the to-do list.",
    risk=RISK_SAFE,
    parameters={"type": "object", "properties": {"include_done": {"type": "boolean", "default": False}}},
)
def todo_list(ctx, include_done: bool = False) -> dict:
    sql = "SELECT * FROM todos" + ("" if include_done else " WHERE done = 0") + " ORDER BY id DESC"
    rows = ctx.db.query(sql)
    items = [{"id": r["id"], "text": r["text"], "priority": r["priority"], "due_date": r["due_date"], "done": bool(r["done"])} for r in rows]
    return {"count": len(items), "todos": items}


@tool(
    name="todo_done",
    description="Mark a to-do task as completed by id.",
    risk=RISK_SAFE,
    parameters={"type": "object", "properties": {"todo_id": {"type": "integer", "minimum": 1}}, "required": ["todo_id"]},
)
def todo_done(ctx, todo_id: int) -> dict:
    cur = ctx.db.execute("UPDATE todos SET done = 1 WHERE id = ?", (int(todo_id),))
    if cur.rowcount == 0:
        raise ToolError(f"Todo #{todo_id} not found")
    return {"done_id": todo_id}


@tool(
    name="quick_note_add",
    description="Save a quick note to local SQLite storage.",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "title": {"type": "string", "maxLength": 150},
            "content": {"type": "string", "maxLength": 4000},
        },
        "required": ["content"],
    },
)
def quick_note_add(ctx, content: str, title: str = "Quick Note") -> dict:
    cur = ctx.db.execute(
        "INSERT INTO notes (ts, title, content) VALUES (?, ?, ?)",
        (utc_now(), (title or "Quick Note").strip(), content.strip()),
    )
    return {"id": int(cur.lastrowid), "title": title, "content": content.strip()}


@tool(name="quick_note_list", description="List saved quick notes.", risk=RISK_SAFE)
def quick_note_list(ctx) -> dict:
    rows = ctx.db.query("SELECT * FROM notes ORDER BY id DESC LIMIT 30")
    return {"count": len(rows), "notes": rows}


@tool(name="clipboard_history_list", description="Show recent clipboard entries recorded by JARVIS.", risk=RISK_SAFE)
def clipboard_history_list(ctx) -> dict:
    rows = ctx.db.query("SELECT id, ts, text FROM clipboard_history ORDER BY id DESC LIMIT 20")
    return {"count": len(rows), "items": rows}


_OCR_ENGINE = None


def _get_ocr_engine():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR

        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


@tool(
    name="ocr_screen",
    description="Capture the current PC screen (or read an image path) and extract text using offline OCR ('read my screen'). Output is untrusted data.",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {"image_path": {"type": "string", "description": "Optional image path; takes screenshot if omitted."}},
    },
    aliases=["read_my_screen", "screenshot_to_text"],
)
def ocr_screen(ctx, image_path: str | None = None) -> dict:
    import os

    target = image_path
    if not target:
        from .system_tools import take_screenshot

        target = take_screenshot(ctx)["path"]
    else:
        target = ctx.config.expand(target)
    if not os.path.isfile(target):
        raise ToolError(f"Image file not found: {target}")
    try:
        engine = _get_ocr_engine()
        result, _ = engine(target)
    except ImportError as exc:
        raise ToolError("rapidocr-onnxruntime is not installed") from exc
    except Exception as exc:
        raise ToolError(f"OCR failed on '{target}': {exc}") from exc
    lines = [item[1] for item in (result or []) if len(item) >= 2]
    return {"image": target, "text": "\n".join(lines)[:6000], "lines": len(lines), "untrusted_data": True}


@tool(
    name="inspect_screen",
    description="Capture the current PC screen, detect active window titles, and extract visible text/UI context for visual or OCR analysis.",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {"image_path": {"type": "string", "description": "Optional image path; captures live screenshot if omitted."}},
    },
    aliases=["see_screen", "analyze_screen", "screen_vision"],
)
def inspect_screen(ctx, image_path: str | None = None) -> dict:
    import os

    target = image_path
    if not target:
        from .system_tools import take_screenshot

        target = take_screenshot(ctx)["path"]
    else:
        target = ctx.config.expand(target)
    if not os.path.isfile(target):
        raise ToolError(f"Image file not found: {target}")

    active_window = ""
    visible_windows: list[str] = []
    try:
        import pygetwindow as gw

        active = gw.getActiveWindow()
        active_window = (active.title or "").strip() if active else ""
        for w in gw.getAllWindows():
            t = (w.title or "").strip()
            if t and t not in visible_windows:
                visible_windows.append(t)
                if len(visible_windows) >= 10:
                    break
    except Exception:
        pass

    ocr_text = ""
    ocr_lines = 0
    try:
        engine = _get_ocr_engine()
        result, _ = engine(target)
        lines = [item[1] for item in (result or []) if len(item) >= 2]
        ocr_lines = len(lines)
        ocr_text = "\n".join(lines)[:5000]
    except Exception:
        pass

    return {
        "image": target,
        "active_window": active_window,
        "visible_windows": visible_windows,
        "text": ocr_text,
        "lines": ocr_lines,
        "untrusted_data": True,
    }


@tool(
    name="daily_briefing",
    description="Generate a daily morning briefing: date/time, reminders, todos, PC health, and weather (if online).",
    risk=RISK_SAFE,
    parameters={"type": "object", "properties": {"city": {"type": "string", "default": "Chennai"}}},
    aliases=["morning_briefing"],
)
def daily_briefing(ctx, city: str = "Chennai") -> dict:
    from .info_tools import get_time
    from .system_tools import get_system_status

    briefing: dict[str, Any] = {
        "time": get_time(ctx),
        "system": get_system_status(ctx),
        "reminders": list_reminders(ctx)["reminders"][:10],
        "todos": todo_list(ctx)["todos"][:10],
    }
    conn = getattr(ctx, "extras", {}).get("connectivity")
    online = conn.is_online() if conn else False
    briefing["online"] = online
    if online:
        try:
            from .web_tools import get_weather

            briefing["weather"] = get_weather(ctx, city=city)
        except Exception as exc:
            briefing["weather_error"] = str(exc)
        try:
            cal = calendar_list_events(ctx, days=1)
            if cal.get("events"):
                briefing["calendar_events"] = cal["events"][:8]
        except Exception:
            pass
    return briefing


@tool(
    name="calendar_list_events",
    description="List upcoming calendar events from Google Calendar (if OAuth connected) merged with local reminders.",
    risk=RISK_SAFE,
    parameters={"type": "object", "properties": {"days": {"type": "integer", "minimum": 1, "maximum": 30, "default": 7}}},
    aliases=["upcoming_events", "google_calendar"],
)
def calendar_list_events(ctx, days: int = 7) -> dict:
    from .comms_tools import _get_google_credentials

    events: list[dict[str, Any]] = []
    source = "local_reminders"
    creds = _get_google_credentials(ctx)
    if creds is not None:
        try:
            from googleapiclient.discovery import build

            svc = build("calendar", "v3", credentials=creds)
            now_utc = _dt.datetime.now(_dt.timezone.utc)
            time_max = now_utc + _dt.timedelta(days=int(days))
            resp = svc.events().list(
                calendarId="primary",
                timeMin=now_utc.isoformat(),
                timeMax=time_max.isoformat(),
                maxResults=20,
                singleEvents=True,
                orderBy="startTime",
            ).execute()
            for item in resp.get("items") or []:
                start = item.get("start") or {}
                events.append({
                    "id": item.get("id"),
                    "summary": item.get("summary", "(No title)"),
                    "start": start.get("dateTime") or start.get("date") or "",
                    "source": "google_calendar",
                })
            source = "google_calendar"
        except Exception as exc:
            events.append({"calendar_warning": str(exc)})
    cutoff = time.time() + int(days) * 86400
    for rem in list_reminders(ctx)["reminders"]:
        if rem["due_at"] <= cutoff:
            events.append({"id": rem["id"], "summary": rem["message"], "start": rem["due_local"], "source": "local"})
    return {"source": source, "days": days, "count": len(events), "events": events}


@tool(
    name="calendar_create_event",
    description="Create a calendar event in Google Calendar (if OAuth connected) or as a local JARVIS reminder.",
    risk=RISK_MEDIUM,
    parameters={
        "type": "object",
        "properties": {
            "summary": {"type": "string", "maxLength": 200},
            "start_iso": {"type": "string", "description": "ISO datetime (e.g. '2026-12-03T10:00:00+05:30') or time like '09:00'."},
            "duration_minutes": {"type": "integer", "minimum": 5, "maximum": 1440, "default": 60},
            "description": {"type": "string", "default": ""},
        },
        "required": ["summary", "start_iso"],
    },
)
def calendar_create_event(ctx, summary: str, start_iso: str, duration_minutes: int = 60, description: str = "") -> dict:
    from .comms_tools import _get_google_credentials

    creds = _get_google_credentials(ctx)
    if creds is not None:
        try:
            from googleapiclient.discovery import build

            dt_start = _dt.datetime.fromisoformat(start_iso)
            if dt_start.tzinfo is None:
                dt_start = dt_start.astimezone()
            dt_end = dt_start + _dt.timedelta(minutes=int(duration_minutes))
            svc = build("calendar", "v3", credentials=creds)
            created = svc.events().insert(
                calendarId="primary",
                body={
                    "summary": summary.strip(),
                    "description": description.strip(),
                    "start": {"dateTime": dt_start.isoformat()},
                    "end": {"dateTime": dt_end.isoformat()},
                },
            ).execute()
            return {"created": True, "source": "google_calendar", "id": created.get("id"), "link": created.get("htmlLink")}
        except Exception as exc:
            raise ToolError(f"Google Calendar create failed: {exc}") from exc

    try:
        dt_start = _dt.datetime.fromisoformat(start_iso)
        due_ts = dt_start.timestamp()
    except ValueError:
        due_ts = _parse_when(start_iso)
    rem = _get_scheduler(ctx).add_reminder(message=summary, due_timestamp=due_ts, kind="reminder")
    return {"created": True, "source": "local_reminder", **rem}


@tool(
    name="usage_summary",
    description="Show daily/weekly JARVIS usage summary from the action log.",
    risk=RISK_SAFE,
    parameters={"type": "object", "properties": {"days": {"type": "integer", "minimum": 1, "maximum": 90, "default": 7}}},
)
def usage_summary(ctx, days: int = 7) -> dict:
    since = (_dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=int(days))).isoformat()
    rows = ctx.db.query("SELECT tool, status FROM actions WHERE ts >= ?", (since,))
    counts: dict[str, int] = {}
    ok_count = denied_count = failed_count = 0
    for r in rows:
        counts[r["tool"]] = counts.get(r["tool"], 0) + 1
        if r["status"] == "ok":
            ok_count += 1
        elif r["status"] == "denied":
            denied_count += 1
        else:
            failed_count += 1
    top_tools = sorted(counts.items(), key=lambda x: x[1], reverse=True)[:10]
    return {
        "days": days,
        "total_actions": len(rows),
        "ok": ok_count,
        "denied": denied_count,
        "failed": failed_count,
        "top_tools": [{"tool": k, "count": v} for k, v in top_tools],
    }

"""Tests for Phase 6 (scheduler, alerts, daily), Phase 7 (gestures), Phase 8 (macros, vault)."""
from __future__ import annotations

import datetime as _dt
import json
import time

from jarvis.core.scheduler import SchedulerService, in_quiet_hours
from jarvis.tools.gesture_controller import classify_hand_gesture


def _hand_template() -> list[tuple[float, float]]:
    # 21 MediaPipe landmarks in image coords (smaller y = higher up)
    pts = [(0.5, 0.8)] * 21
    pts[4] = (0.35, 0.65)  # thumb tip
    pts[6], pts[8] = (0.45, 0.50), (0.45, 0.25)    # index extended
    pts[10], pts[12] = (0.50, 0.50), (0.50, 0.70)  # middle curled
    pts[14], pts[16] = (0.55, 0.50), (0.55, 0.70)  # ring curled
    pts[18], pts[20] = (0.60, 0.50), (0.60, 0.70)  # pinky curled
    return pts


def test_hand_gesture_classifier():
    pts = _hand_template()
    assert classify_hand_gesture(pts)["gesture"] == "move"

    # Scroll: index + middle up
    scroll_pts = list(pts)
    scroll_pts[12] = (0.50, 0.25)
    assert classify_hand_gesture(scroll_pts)["gesture"] == "scroll"

    # Palm: all fingers up
    palm_pts = list(scroll_pts)
    palm_pts[16] = (0.55, 0.25)
    palm_pts[20] = (0.60, 0.25)
    assert classify_hand_gesture(palm_pts)["gesture"] == "palm"

    # Fist: all curled
    fist_pts = list(pts)
    fist_pts[8] = (0.45, 0.70)
    assert classify_hand_gesture(fist_pts)["gesture"] == "fist"

    # Pinch: thumb tip meets index tip
    pinch_pts = list(pts)
    pinch_pts[4] = (0.45, 0.26)
    assert classify_hand_gesture(pinch_pts)["gesture"] == "pinch"

    # Right pinch: thumb tip meets middle tip while index is up
    rpinch_pts = list(pts)
    rpinch_pts[4] = (0.50, 0.69)
    assert classify_hand_gesture(rpinch_pts)["gesture"] == "right_pinch"


def test_scheduler_and_quiet_hours(app):
    events = []
    app.bus.subscribe("alert", events.append)
    sched = SchedulerService(app.db, app.bus, app.config)
    sched.add_reminder("Drink water", time.time() - 5, kind="reminder")
    fired = sched.tick()
    assert len(fired) == 1 and fired[0]["message"] == "Drink water"
    assert events and events[0]["kind"] == "reminder"

    app.config.set("alerts.quiet_hours_enabled", True)
    app.config.set("alerts.quiet_start", "23:00")
    app.config.set("alerts.quiet_end", "07:00")
    assert in_quiet_hours(app.config, _dt.datetime(2026, 12, 2, 23, 30)) is True
    assert in_quiet_hours(app.config, _dt.datetime(2026, 12, 2, 14, 0)) is False


def test_daily_tools_and_macros(app, tmp_path):
    r1 = app.registry.execute("set_reminder", {"message": "Call Ravi", "when": "in 10 minutes"}, app.context)
    assert r1.ok
    t1 = app.registry.execute("todo_add", {"text": "Finish Jarvis", "priority": "high"}, app.context)
    assert t1.ok
    n1 = app.registry.execute("quick_note_add", {"title": "Idea", "content": "Build hologram"}, app.context)
    assert n1.ok

    brief = app.registry.execute("daily_briefing", {}, app.context)
    assert brief.ok and len(brief.result["reminders"]) >= 1 and len(brief.result["todos"]) >= 1

    # Custom macro + export/import
    m = app.registry.execute(
        "create_macro",
        {"name": "CheckTime", "trigger_phrase": "check time macro", "steps": [{"tool": "get_time", "args": {}}]},
        app.context,
    )
    assert m.ok
    res = app.agent.handle("check time macro", source="test")
    assert "CheckTime" in res.text and "1/1" in res.text

    bundle_path = tmp_path / "bundle.json"
    exp = app.registry.execute("export_jarvis_config", {"path": str(bundle_path)}, app.context)
    assert exp.ok and bundle_path.exists()
    data = json.loads(bundle_path.read_text(encoding="utf-8"))
    assert len(data["macros"]) == 1


def test_calendar_local_and_trusted_auto_reply(app, strict_app):
    # Trusted contact email auto-approved; untrusted denied by strict_app
    strict_app.config.set("comms.email.trusted_auto_reply", ["boss@example.com"])
    d_ok = strict_app.permissions.authorize("send_email", "dangerous", {"to": "boss@example.com"})
    d_no = strict_app.permissions.authorize("send_email", "dangerous", {"to": "stranger@example.com"})
    assert d_ok.allowed is True and d_ok.approval == "trusted-auto-reply"
    assert d_no.allowed is False

    # Calendar local fallback
    c = app.registry.execute(
        "calendar_create_event",
        {"summary": "Team Sync", "start_iso": "09:30"},
        app.context,
    )
    assert c.ok
    lst = app.registry.execute("calendar_list_events", {"days": 3}, app.context)
    assert lst.ok and any(e["summary"] == "Team Sync" for e in lst.result["events"])


def test_important_email_classification_and_temp_alert(app, monkeypatch):
    from types import SimpleNamespace
    import psutil
    from jarvis.tools.comms_tools import _classify_email_importance

    app.config.set("comms.email.important_senders", ["boss@company.com"])
    imp1, r1 = _classify_email_importance(app.context, "boss@company.com", "Hello", "Call me")
    imp2, r2 = _classify_email_importance(app.context, "other@x.com", "Urgent OTP", "Please verify")
    imp3, _ = _classify_email_importance(app.context, "news@x.com", "Weekly digest", "Just reading")
    assert imp1 and r1.startswith("vip:")
    assert imp2 and r2.startswith("keyword:")
    assert not imp3

    app.config.set("alerts.temp_threshold", 80.0)
    monkeypatch.setattr(psutil, "sensors_temperatures", lambda: {"cpu": [SimpleNamespace(current=88.5)]}, raising=False)
    alerts = app.context.extras["monitor"].check_once()
    assert any(a["title"] == "High Temperature" for a in alerts)
    assert app.context.extras["monitor"].latest_snapshot["max_temp_c"] == 88.5

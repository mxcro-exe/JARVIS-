"""Phase 10 tests: 30+ Android Wireless ADB commands, parsing, and safety guards."""
from __future__ import annotations

import subprocess

import pytest

from jarvis.tools.android.adb_client import AdbConnectionManager, parse_notifications_dump, parse_ui_hierarchy


SAMPLE_UI_XML = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node text="Type a message" resource-id="com.whatsapp:id/entry" clickable="true" bounds="[100,1800][800,1920]" />
  <node text="" content-desc="Send" resource-id="com.whatsapp:id/send" clickable="true" bounds="[850,1800][1000,1920]" />
</hierarchy>
"""

SAMPLE_NOTIF_DUMP = """
  NotificationRecord(0x123 pkg=com.whatsapp user=UserHandle{0} id=1)
    android.title=Ravi
    android.text=Machan late aagum
  NotificationRecord(0x456 pkg=org.telegram.messenger user=UserHandle{0} id=2)
    android.title=Arun
    android.text=Meeting at 5 PM
"""


class FakeAdbRunner:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.secure_focus = False

    def __call__(self, argv: list[str], timeout: int = 20) -> subprocess.CompletedProcess:
        self.calls.append(argv)
        joined = " ".join(argv)
        if "devices -l" in joined:
            out = "List of devices attached\n192.168.1.40:5555      device product:p model:Pixel_7\n"
            return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")
        if "dumpsys window windows" in joined:
            focus = (
                "mCurrentFocus=Window{abc com.google.android.apps.nbu.paisa.user/MainActivity} FLAG_SECURE"
                if self.secure_focus
                else "mCurrentFocus=Window{abc com.whatsapp/Conversation}"
            )
            return subprocess.CompletedProcess(argv, 0, stdout=focus, stderr="")
        if "pm list packages" in joined:
            return subprocess.CompletedProcess(
                argv, 0, stdout="package:com.whatsapp\npackage:com.google.android.youtube\npackage:org.telegram.messenger\n", stderr=""
            )
        if "dumpsys battery" in joined:
            return subprocess.CompletedProcess(argv, 0, stdout="level: 84\ntemperature: 320\nAC powered: true\n", stderr="")
        if "/proc/meminfo" in joined:
            return subprocess.CompletedProcess(argv, 0, stdout="MemTotal: 8388608 kB\nMemAvailable: 4194304 kB\n", stderr="")
        if "df -h /data" in joined:
            return subprocess.CompletedProcess(argv, 0, stdout="Filesystem Size Used Avail\n/dev/block 128G 64G 64G\n", stderr="")
        if "dumpsys notification" in joined:
            return subprocess.CompletedProcess(argv, 0, stdout=SAMPLE_NOTIF_DUMP, stderr="")
        if "cat /sdcard/jarvis_ui.xml" in joined:
            return subprocess.CompletedProcess(argv, 0, stdout=SAMPLE_UI_XML, stderr="")
        if "ls -t /sdcard/DCIM/Camera" in joined:
            return subprocess.CompletedProcess(argv, 0, stdout="IMG_001.jpg\nIMG_002.jpg\n", stderr="")
        if "connect " in joined:
            return subprocess.CompletedProcess(argv, 0, stdout="connected to 192.168.1.40:5555", stderr="")
        if "pair " in joined:
            return subprocess.CompletedProcess(argv, 0, stdout="Successfully paired to 192.168.1.40:37000", stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout="OK", stderr="")


@pytest.fixture()
def android_app(app):
    runner = FakeAdbRunner()
    mgr = AdbConnectionManager(app.config, app.db, bus=app.bus, runner=runner)
    mgr.adb_path = lambda: "adb.exe"  # type: ignore[method-assign]
    app.context.extras["android"] = mgr
    app.context.extras["_fake_adb"] = runner
    return app


def test_xml_and_notification_parsers():
    els = parse_ui_hierarchy(SAMPLE_UI_XML)
    assert len(els) == 2
    assert els[1]["label"] == "Send" and els[1]["center"] == [925, 1860]
    notifs = parse_notifications_dump(SAMPLE_NOTIF_DUMP)
    assert len(notifs) == 2 and notifs[0]["title"] == "Ravi"


@pytest.mark.parametrize("tool_name,args", [
    ("android_devices", {}),
    ("android_connect", {"ip_port": "192.168.1.40:5555"}),
    ("android_pair", {"ip_port": "192.168.1.40:37000", "pairing_code": "123456"}),
    ("android_set_default", {"serial": "192.168.1.40:5555"}),
    ("android_list_apps", {}),
    ("android_open_app", {"app_name": "WhatsApp"}),
    ("android_open_app", {"app_name": "YouTube"}),
    ("android_close_app", {"app_name": "WhatsApp"}),
    ("android_close_app", {"app_name": "WhatsApp", "clear_cache": True}),
    ("android_uninstall_app", {"app_name": "YouTube"}),
    ("android_open_intent", {"kind": "youtube_search", "target": "tamil songs"}),
    ("android_open_intent", {"kind": "maps_navigate", "target": "Chennai Central"}),
    ("android_open_intent", {"kind": "url", "target": "example.com"}),
    ("android_open_intent", {"kind": "settings", "target": "WIFI_SETTINGS"}),
    ("android_tap", {"x": 500, "y": 800}),
    ("android_tap", {"x": 500, "y": 800, "long_press_ms": 800}),
    ("android_swipe", {"direction": "up"}),
    ("android_swipe", {"direction": "down"}),
    ("android_key", {"key": "back"}),
    ("android_key", {"key": "home"}),
    ("android_key", {"key": "recents"}),
    ("android_type", {"text": "Hello boss"}),
    ("android_type", {"text": "வணக்கம் boss"}),
    ("android_setting", {"setting": "wifi", "value": "off"}),
    ("android_setting", {"setting": "dnd", "value": "on"}),
    ("android_setting", {"setting": "brightness", "value": "70"}),
    ("android_setting", {"setting": "volume", "value": "50"}),
    ("android_media", {"action": "play_pause"}),
    ("android_media", {"action": "next"}),
    ("android_read_screen", {}),
    ("android_tap_element", {"label": "Send"}),
    ("android_status", {}),
    ("android_notifications", {}),
    ("android_find_phone", {}),
    ("android_pinch", {"action": "out"}),
    ("android_list_files", {"path": "/sdcard"}),
    ("android_setting", {"setting": "flashlight", "value": "on"}),
    ("android_setting", {"setting": "hotspot", "value": "on"}),
    ("android_setting", {"setting": "screen_timeout", "value": "60"}),
])
def test_android_34_commands(android_app, tool_name, args):
    outcome = android_app.registry.execute(tool_name, args, android_app.context)
    assert outcome.ok, outcome.error
    assert outcome.result.get("domain") == "phone" or tool_name in ("android_connect", "android_pair", "android_set_default")


def test_android_contacts_calls_and_messaging(android_app):
    s = android_app.registry.execute("android_contacts_save", {"name": "Amma", "number": "+919876543210"}, android_app.context)
    assert s.ok
    c = android_app.registry.execute("android_call", {"action": "place", "contact": "Amma"}, android_app.context)
    assert c.ok and c.result["number"] == "+919876543210"
    m_open = android_app.registry.execute("android_message_open", {"contact": "Amma", "text": "Reached"}, android_app.context)
    assert m_open.ok and m_open.result["sent"] is False
    m_send = android_app.registry.execute("android_message_send", {"contact": "Amma", "text": "Reached"}, android_app.context)
    assert m_send.ok and m_send.result["sent"] is True


def test_android_secure_screen_and_kill_switch(android_app, strict_app):
    # Dangerous calls denied by strict confirmer
    assert not strict_app.registry.execute("android_call", {"action": "place", "contact": "+91123456"}, strict_app.context).ok
    assert not strict_app.registry.execute("android_message_send", {"contact": "+91123456", "text": "hi"}, strict_app.context).ok

    # Banking / FLAG_SECURE screen blocks capture and tap
    android_app.context.extras["_fake_adb"].secure_focus = True
    shot = android_app.registry.execute("android_screenshot", {}, android_app.context)
    assert not shot.ok and ("FLAG_SECURE" in shot.error or "Banking" in shot.error)

    # Kill switch blocks further commands immediately
    android_app.context.extras["_fake_adb"].secure_focus = False
    k = android_app.registry.execute("android_kill_switch", {"enable": False}, android_app.context)
    assert k.ok and k.result["killed"] is True
    blocked = android_app.registry.execute("android_status", {}, android_app.context)
    assert not blocked.ok and "Kill Switch" in blocked.error


def test_android_install_apk_whatsapp_call_and_health_alerts(android_app, tmp_path):
    apk = tmp_path / "demo.apk"
    apk.write_bytes(b"PK\x03\x04")
    inst = android_app.registry.execute("android_install_apk", {"apk_path": str(apk)}, android_app.context)
    assert inst.ok

    android_app.registry.execute("android_contacts_save", {"name": "Ravi", "number": "+919999999999"}, android_app.context)
    wcall = android_app.registry.execute("android_whatsapp_call", {"contact": "Ravi", "video": False}, android_app.context)
    assert wcall.ok

    alerts = []
    android_app.bus.subscribe("alert", alerts.append)
    mgr = android_app.context.extras["android"]
    health = mgr.check_phone_health()
    assert health["state"] == "connected"
    # Simulate overheat + low battery via runner override
    orig_runner = mgr._runner
    mgr._runner = lambda argv, timeout=20: subprocess.CompletedProcess(
        argv,
        0,
        stdout=(
            "List of devices attached\n192.168.1.40:5555 device\n"
            if "devices" in " ".join(argv)
            else "level: 12\ntemperature: 450\n"
        ),
        stderr="",
    )
    h2 = mgr.check_phone_health()
    assert len(h2["alerts"]) == 2
    assert any("Low Battery" in a["title"] for a in alerts)
    assert any("Overheating" in a["title"] for a in alerts)
    mgr._runner = orig_runner


def test_android_backup_and_planner_verify(android_app, tmp_path):
    dst = tmp_path / "phone_bk"
    bk = android_app.registry.execute("android_backup_folder", {"remote_dir": "/sdcard/Download", "dst_folder": str(dst)}, android_app.context)
    assert bk.ok and bk.result["remote_dir"] == "/sdcard/Download"

    plan = android_app.registry.execute(
        "run_plan",
        {
            "steps": [
                {
                    "tool": "android_open_app",
                    "args": {"app_name": "WhatsApp"},
                    "verify": {"android_contains": "Send"},
                }
            ]
        },
        android_app.context,
    )
    assert plan.ok and plan.result["ok"] is True and plan.result["completed_steps"] == 1

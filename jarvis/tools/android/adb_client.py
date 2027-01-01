"""ADB connection manager, device discovery, security guards, and XML UI parser."""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any

from ...core.process import run_hidden
from ..registry import ToolError

logger = logging.getLogger("jarvis.tools.android")

SECURE_BANKING_PACKAGES = {
    "com.google.android.apps.nbu.paisa.user",
    "com.phonepe.app",
    "net.one97.paytm",
    "in.org.npci.upiapp",
    "com.dreamplug.androidapp",
    "com.csam.icici.bank.imobile",
    "com.sbi.lotusintouch",
    "com.snapwork.hdfc",
    "com.axis.mobile",
    "com.whatsapp.payments",
}


def find_adb_executable(configured: str = "") -> str | None:
    if configured and os.path.isfile(configured):
        return configured
    found = shutil.which("adb")
    if found:
        return found
    candidates = [
        os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"),
        os.path.expanduser("~/AppData/Local/Android/Sdk/platform-tools/adb.exe"),
        r"C:\platform-tools\adb.exe",
    ]
    for cand in candidates:
        if cand and os.path.isfile(cand):
            return cand
    return None


@dataclass
class AdbDevice:
    serial: str
    state: str
    model: str = ""


def parse_adb_devices(output: str) -> list[AdbDevice]:
    devices: list[AdbDevice] = []
    for line in (output or "").splitlines():
        line = line.strip()
        if not line or line.startswith("List of devices"):
            continue
        parts = line.split()
        if len(parts) >= 2:
            serial, state = parts[0], parts[1]
            model = ""
            for token in parts[2:]:
                if token.startswith("model:"):
                    model = token.split(":", 1)[1]
            devices.append(AdbDevice(serial=serial, state=state, model=model))
    return devices


def parse_ui_hierarchy(xml_text: str) -> list[dict[str, Any]]:
    """Parse Android uiautomator XML dump into clickable/readable UI elements with centers."""
    elements: list[dict[str, Any]] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return elements
    for node in root.iter("node"):
        text = (node.attrib.get("text") or "").strip()
        desc = (node.attrib.get("content-desc") or "").strip()
        res_id = (node.attrib.get("resource-id") or "").strip()
        clickable = node.attrib.get("clickable") == "true"
        bounds_str = node.attrib.get("bounds") or ""
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds_str)
        cx = cy = None
        if m:
            x1, y1, x2, y2 = [int(v) for v in m.groups()]
            cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        if text or desc or clickable:
            elements.append({
                "text": text,
                "desc": desc,
                "label": text or desc or res_id.split("/")[-1],
                "resource_id": res_id,
                "clickable": clickable,
                "bounds": bounds_str,
                "center": [cx, cy] if cx is not None else None,
            })
    return elements


def parse_notifications_dump(dump_text: str, limit: int = 15) -> list[dict[str, str]]:
    """Extract package, title, and text from `dumpsys notification --noredact` output."""
    items: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for line in (dump_text or "").splitlines():
        stripped = line.strip()
        if "NotificationRecord(" in stripped:
            if current.get("title") or current.get("text"):
                items.append(current)
            pkg_m = re.search(r"pkg=([^\s]+)", stripped)
            current = {"package": pkg_m.group(1) if pkg_m else "", "title": "", "text": ""}
        elif stripped.startswith("android.title="):
            current["title"] = stripped.split("=", 1)[1].strip()[:150]
        elif stripped.startswith("android.text="):
            current["text"] = stripped.split("=", 1)[1].strip()[:300]
        if len(items) >= limit:
            break
    if (current.get("title") or current.get("text")) and len(items) < limit:
        items.append(current)
    return items


class AdbConnectionManager:
    """Manages wireless/USB ADB devices, auto-reconnect, and the Android kill switch."""

    def __init__(self, config, db, bus=None, runner=None) -> None:
        self.config = config
        self.db = db
        self.bus = bus
        self._runner = runner or self._default_run
        self.killed = False
        self.connection_state = "disconnected"
        self.default_serial: str | None = self._kv_get("android_default_serial")
        self.last_paired_ip: str | None = self._kv_get("android_last_ip")
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._alerted_flags: set[str] = set()
        self._was_charging: bool | None = None
        self.active_recordings: dict[str, Any] = {}

    def _kv_get(self, key: str) -> str | None:
        if self.db is None:
            return None
        row = self.db.query_one("SELECT value FROM kv WHERE key = ?", (key,))
        return row["value"] if row else None

    def _kv_set(self, key: str, value: str) -> None:
        if self.db is not None:
            self.db.execute("INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)", (key, value))

    def adb_path(self) -> str:
        exe = find_adb_executable(str(self.config.get("android.adb_path", "")))
        if not exe:
            raise ToolError(
                "adb.exe not found. Install Android Platform-Tools or set android.adb_path in config.yaml."
            )
        return exe

    def _default_run(self, argv: list[str], timeout: int = 20) -> subprocess.CompletedProcess:
        return run_hidden(argv, timeout=timeout)

    def run_adb(self, *args: str, serial: str | None = None, timeout: int = 20, bypass_kill: bool = False) -> str:
        if self.killed and not bypass_kill:
            raise ToolError("Android control is disabled by the Android Kill Switch. Re-enable to continue.")
        if not self.config.get("android.enabled", True) and not bypass_kill:
            raise ToolError("Android control is disabled in config (android.enabled=false).")
        exe = self.adb_path()
        cmd = [exe]
        if serial:
            cmd.extend(["-s", serial])
        cmd.extend(args)
        proc = self._runner(cmd, timeout)
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        if proc.returncode != 0:
            raise ToolError(f"ADB command failed ({' '.join(args[:3])}): {err or out}")
        return out

    def list_devices(self) -> list[AdbDevice]:
        out = self.run_adb("devices", "-l")
        return parse_adb_devices(out)

    def resolve_serial(self, serial: str | None = None) -> str:
        if serial:
            return serial
        devices = [d for d in self.list_devices() if d.state == "device"]
        if not devices and self.last_paired_ip:
            try:
                self.connect(self.last_paired_ip)
                devices = [d for d in self.list_devices() if d.state == "device"]
            except ToolError:
                pass
        if not devices:
            raise ToolError(
                "No authorized Android phone connected. Enable Wireless Debugging and connect with android_connect(ip_port)."
            )
        if self.default_serial and any(d.serial == self.default_serial for d in devices):
            return self.default_serial
        self.default_serial = devices[0].serial
        return self.default_serial

    def shell(self, *args: str, serial: str | None = None, timeout: int = 20) -> str:
        target = self.resolve_serial(serial)
        return self.run_adb("shell", *args, serial=target, timeout=timeout)

    def pair(self, ip_port: str, pairing_code: str) -> dict[str, Any]:
        out = self.run_adb("pair", ip_port.strip(), pairing_code.strip())
        self.last_paired_ip = ip_port.strip()
        self._kv_set("android_last_ip", self.last_paired_ip)
        return {"paired": True, "target": ip_port, "output": out}

    def connect(self, ip_port: str) -> dict[str, Any]:
        target = ip_port.strip()
        out = self.run_adb("connect", target)
        if "connected" in out.lower() or "already" in out.lower():
            self.last_paired_ip = target
            self._kv_set("android_last_ip", target)
            if self.bus:
                self.bus.emit("android.status", {"connected": True, "target": target})
            return {"connected": True, "target": target, "output": out}
        raise ToolError(f"Could not connect to {target}: {out}")

    def set_default(self, serial: str) -> dict[str, Any]:
        self.default_serial = serial.strip()
        self._kv_set("android_default_serial", self.default_serial)
        return {"default_serial": self.default_serial}

    def kill_switch(self, enable_control: bool = False) -> dict[str, Any]:
        if enable_control:
            self.killed = False
            self.config.set("android.enabled", True)
            if self.bus:
                self.bus.emit("android.status", {"connected": False, "killed": False})
            return {"android_enabled": True, "killed": False}
        self.killed = True
        self.config.set("android.enabled", False)
        try:
            self.run_adb("disconnect", bypass_kill=True)
        except Exception:
            pass
        if self.bus:
            self.bus.emit("android.status", {"connected": False, "killed": True, "state": "killed"})
        self.connection_state = "killed"
        return {"android_enabled": False, "killed": True, "disconnected": True}

    def check_phone_health(self, serial: str | None = None) -> dict[str, Any]:
        """Poll connection, auto-reconnect if dropped, and emit phone battery/temp alerts."""
        if self.killed or not self.config.get("android.enabled", True):
            self.connection_state = "killed" if self.killed else "disconnected"
            return {"state": self.connection_state, "alerts": []}

        alerts: list[dict[str, Any]] = []
        try:
            devs = [d for d in self.list_devices() if d.state == "device"]
        except Exception:
            devs = []

        if not devs and self.config.get("android.auto_reconnect", True) and self.last_paired_ip:
            self.connection_state = "reconnecting"
            if self.bus:
                self.bus.emit("android.status", {"connected": False, "state": "reconnecting", "target": self.last_paired_ip})
            try:
                self.connect(self.last_paired_ip)
                devs = [d for d in self.list_devices() if d.state == "device"]
            except Exception:
                pass

        if not devs:
            self.connection_state = "disconnected"
            if self.bus:
                self.bus.emit("android.status", {"connected": False, "state": "disconnected"})
            return {"state": "disconnected", "alerts": []}

        self.connection_state = "connected"
        target = self.default_serial if any(d.serial == self.default_serial for d in devs) else devs[0].serial
        if self.bus:
            self.bus.emit("android.status", {"connected": True, "state": "connected", "serial": target})

        try:
            bat = self.shell("dumpsys", "battery", serial=target, timeout=10)
            lvl_m = re.search(r"level:\s*(\d+)", bat)
            temp_m = re.search(r"temperature:\s*(\d+)", bat)
            plug_m = re.search(r"(?:AC|USB|Wireless) powered:\s*true", bat, re.I)
            pct = int(lvl_m.group(1)) if lvl_m else None
            temp_c = round(int(temp_m.group(1)) / 10.0, 1) if temp_m else None
            charging = bool(plug_m)

            if pct is not None:
                if not charging and pct <= 20 and "low_20" not in self._alerted_flags:
                    self._alerted_flags.add("low_20")
                    alerts.append(self._emit_phone_alert("Phone Low Battery", f"Phone battery is at {pct}%.", "warning"))
                elif charging:
                    self._alerted_flags.discard("low_20")
                    if self._was_charging is not None and pct >= 99 and "full" not in self._alerted_flags:
                        self._alerted_flags.add("full")
                        alerts.append(self._emit_phone_alert("Phone Battery Full", "Phone charging complete (100%).", "info"))
                self._was_charging = charging
            if temp_c is not None and temp_c >= 42.0 and "overheat" not in self._alerted_flags:
                self._alerted_flags.add("overheat")
                alerts.append(self._emit_phone_alert("Phone Overheating", f"Phone temperature reached {temp_c}°C.", "critical"))
            elif temp_c is not None and temp_c < 39.0:
                self._alerted_flags.discard("overheat")
        except Exception:
            pass
        return {"state": "connected", "serial": target, "alerts": alerts}

    def _emit_phone_alert(self, title: str, message: str, level: str) -> dict[str, Any]:
        payload = {"kind": "phone", "title": title, "message": message, "level": level, "quiet": False}
        if self.bus:
            self.bus.emit("alert", payload)
        return payload

    def start_monitor(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._monitor_loop, name="jarvis-adb-monitor", daemon=True)
        self._thread.start()

    def stop_monitor(self) -> None:
        self._stop.set()

    def _monitor_loop(self) -> None:
        while not self._stop.wait(20.0):
            try:
                self.check_phone_health()
            except Exception:
                logger.debug("ADB monitor tick error", exc_info=True)

    def check_secure_screen(self, serial: str | None = None) -> tuple[bool, str]:
        """Detect FLAG_SECURE or banking/UPI apps and block capture/automation."""
        target = self.resolve_serial(serial)
        try:
            focus = self.run_adb("shell", "dumpsys", "window", "windows", serial=target, timeout=10)
        except Exception:
            return False, ""
        for line in focus.splitlines():
            if "mCurrentFocus" in line or "mFocusedApp" in line:
                for pkg in SECURE_BANKING_PACKAGES:
                    if pkg in line:
                        return True, f"Banking/UPI app detected ({pkg}); JARVIS never operates or captures payment apps."
            if "FLAG_SECURE" in line:
                return True, "Phone screen has FLAG_SECURE protection (banking/private screen); cannot capture or automate."
        return False, ""

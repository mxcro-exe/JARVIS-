"""System tools: status, volume, brightness, screenshot, lock, power."""
from __future__ import annotations

import ctypes
import datetime as _dt
import json
import logging
import os
import subprocess
import time

from ..core.process import run_hidden
from .registry import RISK_DANGEROUS, RISK_MEDIUM, RISK_SAFE, ToolError, tool

logger = logging.getLogger("jarvis.tools.system")


@tool(
    description="Get live system status: CPU, RAM, disk, battery and uptime.",
    risk=RISK_SAFE,
    returns="dict with cpu_percent, memory, disks, battery, uptime",
)
def get_system_status(ctx) -> dict:
    import psutil

    cpu = psutil.cpu_percent(interval=0.3)
    memory = psutil.virtual_memory()
    disks = []
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        disks.append({
            "mount": part.mountpoint,
            "fstype": part.fstype,
            "total_gb": round(usage.total / 1024 ** 3, 1),
            "used_gb": round(usage.used / 1024 ** 3, 1),
            "free_gb": round(usage.free / 1024 ** 3, 1),
            "percent_used": usage.percent,
        })
    battery = None
    try:
        bat = psutil.sensors_battery()
        if bat is not None:
            battery = {"percent": round(bat.percent), "plugged_in": bat.power_plugged}
    except NotImplementedError:
        battery = None
    boot = psutil.boot_time()
    uptime_hours = round((time.time() - boot) / 3600, 1)
    return {
        "cpu_percent": cpu,
        "cpu_cores": psutil.cpu_count(logical=True),
        "memory": {
            "total_gb": round(memory.total / 1024 ** 3, 1),
            "used_percent": memory.percent,
            "available_gb": round(memory.available / 1024 ** 3, 1),
        },
        "disks": disks,
        "battery": battery,
        "uptime_hours": uptime_hours,
    }


def _volume_interface():
    from pycaw.pycaw import AudioUtilities

    device = AudioUtilities.GetSpeakers()
    if device is None:
        raise ToolError("No audio output device found")
    if hasattr(device, "EndpointVolume"):
        return device.EndpointVolume
    if hasattr(device, "Activate"):
        from comtypes import CLSCTX_ALL
        from ctypes import POINTER, cast

        from pycaw.pycaw import IAudioEndpointVolume

        interface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return cast(interface, POINTER(IAudioEndpointVolume))
    raise ToolError("This pycaw version does not expose an endpoint volume interface")


@tool(
    name="set_volume",
    description="Get or set the system master volume (0-100) or mute/unmute. "
    "Provide level to set an absolute value, delta for a relative change, or mute to toggle audio.",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "level": {"type": "integer", "minimum": 0, "maximum": 100, "description": "Absolute volume level 0-100"},
            "delta": {"type": "integer", "minimum": -100, "maximum": 100, "description": "Relative change, e.g. 10 or -10"},
            "mute": {"type": "boolean", "description": "True to mute, False to unmute. Omit to leave unchanged."},
        },
    },
    aliases=["volume", "change_volume"],
)
def set_volume(ctx, level: int | None = None, delta: int | None = None, mute: bool | None = None) -> dict:
    try:
        volume = _volume_interface()
    except Exception as exc:
        raise ToolError(f"Audio control unavailable: {exc}")
    current = round(float(volume.GetMasterVolumeLevelScalar()) * 100)
    muted = bool(volume.GetMute())
    if level is not None:
        level = max(0, min(100, int(level)))
        volume.SetMasterVolumeLevelScalar(level / 100.0, None)
        current = level
    if delta:
        current = max(0, min(100, current + int(delta)))
        volume.SetMasterVolumeLevelScalar(current / 100.0, None)
    if mute is not None:
        volume.SetMute(1 if mute else 0, None)
        muted = mute
    return {"level": current, "muted": muted}


@tool(
    description="Get or set the screen brightness percentage (0-100).",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "level": {"type": "integer", "minimum": 0, "maximum": 100, "description": "Brightness level 0-100"},
        },
    },
)
def set_brightness(ctx, level: int | None = None) -> dict:
    try:
        import screen_brightness_control as sbc
    except Exception as exc:
        raise ToolError(f"Brightness control unavailable: {exc}")
    try:
        if level is None:
            current = sbc.get_brightness()
            return {"level": int(current[0]) if isinstance(current, list) else int(current)}
        level = max(0, min(100, int(level)))
        sbc.set_brightness(level)
        return {"level": level}
    except Exception as exc:
        raise ToolError(f"Brightness control failed (some desktop monitors do not support it): {exc}")


def _grab_screen_image():
    from PIL import Image, ImageGrab

    last_exc: Exception | None = None
    for all_screens in (True, False):
        try:
            return ImageGrab.grab(all_screens=all_screens)
        except Exception as exc:
            last_exc = exc
    try:
        import mss

        cls = getattr(mss, "MSS", mss.mss)
        with cls() as sct:
            mon = sct.monitors[0]
            raw = sct.grab(mon)
            return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    except Exception as exc:
        last_exc = last_exc or exc
    raise RuntimeError(f"{last_exc} (desktop may be locked, headless, or on a secure UAC screen)")


@tool(
    description="Take a screenshot of all monitors and save it as a PNG file.",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Optional explicit PNG path. Defaults to the Jarvis screenshots folder."},
        },
    },
    aliases=["screenshot", "take_screenshot"],
)
def take_screenshot(ctx, path: str | None = None) -> dict:
    if path:
        target = ctx.config.expand(path)
        if not target.lower().endswith(".png"):
            target += ".png"
    else:
        directory = ctx.config.expand(ctx.config.get("tools.screenshot_dir", "~/Pictures/Jarvis"))
        os.makedirs(directory, exist_ok=True)
        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        target = os.path.join(directory, f"screenshot_{stamp}.png")
    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)
    try:
        image = _grab_screen_image()
        image.save(target)
    except Exception as exc:
        raise ToolError(f"Screenshot failed: {exc}")
    return {"path": target, "width": image.width, "height": image.height, "bytes": os.path.getsize(target)}


@tool(
    description="Lock the Windows workstation. Unsaved work stays but the session is locked.",
    risk=RISK_MEDIUM,
    aliases=["lock_screen", "lock_pc"],
)
def lock_screen(ctx) -> dict:
    try:
        result = ctypes.windll.user32.LockWorkStation()
    except Exception as exc:
        raise ToolError(f"Lock failed: {exc}")
    if not result:
        raise ToolError("LockWorkStation was denied by the system")
    return {"locked": True}


@tool(
    name="power_action",
    description="Shut down, restart, sleep, hibernate or cancel a pending power action on this PC. "
    "Always asks confirmation and always leaves an abort window.",
    risk=RISK_DANGEROUS,
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["sleep", "hibernate", "shutdown", "restart", "cancel"]},
            "delay_seconds": {"type": "integer", "minimum": 0, "maximum": 600, "default": 30,
                              "description": "Grace period before shutdown/restart, so the user can abort."},
        },
        "required": ["action"],
    },
)
def power_action(ctx, action: str, delay_seconds: int = 30) -> dict:
    if not ctx.config.get("tools.power_commands_enabled", True):
        raise ToolError(
            "Power commands are disabled (tools.power_commands_enabled=false). "
            "Enable it in config.yaml only if you really want JARVIS to power this PC down."
        )
    minimum_grace = int(ctx.config.get("tools.power_grace_seconds", 30))
    if action == "cancel":
        proc = run_hidden(["shutdown", "/a"])
        return {"cancelled": proc.returncode == 0, "output": proc.stdout.strip() or proc.stderr.strip()}
    if action == "sleep":
        try:
            ctypes.windll.powrprof.SetSuspendState(0, 0, 0)
            return {"action": "sleep", "started": True}
        except Exception as exc:
            raise ToolError(f"Sleep failed: {exc}")
    if action == "hibernate":
        try:
            ctypes.windll.powrprof.SetSuspendState(1, 0, 0)
            return {"action": "hibernate", "started": True}
        except Exception as exc:
            raise ToolError(f"Hibernate failed: {exc}")
    if action not in ("shutdown", "restart"):
        raise ToolError(f"Unknown power action '{action}'")
    flag = "/s" if action == "shutdown" else "/r"
    delay = int(max(minimum_grace, min(600, delay_seconds)))
    proc = run_hidden(["shutdown", flag, "/t", str(delay)])
    return {
        "action": action,
        "scheduled": proc.returncode == 0,
        "delay_seconds": delay,
        "output": proc.stdout.strip() or proc.stderr.strip(),
        "abort": f"Say or run 'shutdown /a' (or power_action cancel) within {delay}s to stop this.",
    }


@tool(
    name="toggle_wifi",
    description="Check Wi-Fi status or enable/disable the Windows Wi-Fi adapter.",
    risk=RISK_MEDIUM,
    parameters={
        "type": "object",
        "properties": {
            "state": {"type": "string", "enum": ["status", "on", "off"], "default": "status"},
            "interface_name": {"type": "string", "default": "Wi-Fi"},
        },
    },
    aliases=["wifi_toggle", "set_wifi"],
)
def toggle_wifi(ctx, state: str = "status", interface_name: str = "Wi-Fi") -> dict:
    mode = (state or "status").lower().strip()
    if mode == "status":
        proc = run_hidden(["netsh", "interface", "show", "interface", f"name={interface_name}"], timeout=15)
        out = (proc.stdout or proc.stderr or "").strip()
        if proc.returncode != 0:
            proc2 = run_hidden(["netsh", "wlan", "show", "interfaces"], timeout=15)
            out = (proc2.stdout or proc2.stderr or "").strip()
        return {"interface": interface_name, "status_text": out[:1000]}
    admin = "enable" if mode == "on" else "disable"
    proc = run_hidden(
        ["netsh", "interface", "set", "interface", f"name={interface_name}", f"admin={admin}"],
        timeout=20,
    )
    if proc.returncode != 0:
        ps_cmd = f"{'Enable' if mode == 'on' else 'Disable'}-NetAdapter -Name '{interface_name}' -Confirm:$false"
        proc2 = run_hidden(["powershell", "-NoProfile", "-Command", ps_cmd], timeout=20)
        if proc2.returncode != 0:
            raise ToolError((proc2.stderr or proc.stderr or proc.stdout or "Wi-Fi toggle failed (Run JARVIS as Administrator to modify network adapters)").strip())
    return {"interface": interface_name, "state": mode, "ok": True}


@tool(
    name="toggle_bluetooth",
    description="Check Bluetooth radio status or turn Bluetooth on/off on Windows.",
    risk=RISK_MEDIUM,
    parameters={
        "type": "object",
        "properties": {"state": {"type": "string", "enum": ["status", "on", "off"], "default": "status"}},
    },
    aliases=["bluetooth_toggle", "set_bluetooth"],
)
def toggle_bluetooth(ctx, state: str = "status") -> dict:
    mode = (state or "status").lower().strip()
    if mode == "status":
        ps = (
            "Get-PnpDevice -Class Bluetooth | Select-Object -First 5 FriendlyName, Status | ConvertTo-Json -Compress"
        )
        proc = run_hidden(["powershell", "-NoProfile", "-Command", ps], timeout=15)
        return {"state": "status", "devices": (proc.stdout or proc.stderr or "").strip()[:1500]}
    target_state = "On" if mode == "on" else "Off"
    ps = (
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
        "$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | "
        "Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and "
        "$_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]; "
        "Function Await($WinRtTask, $ResultType) { "
        "$netTask = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask)); "
        "$netTask.Wait(-1) | Out-Null; $netTask.Result }; "
        "[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null; "
        "[Windows.Devices.Radios.RadioAccessStatus,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null; "
        "[Windows.Devices.Radios.RadioState,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null; "
        "Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null; "
        "$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) "
        "([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]]); "
        "$bt = $radios | Where-Object { $_.Kind -eq 'Bluetooth' }; "
        "if (-not $bt) { throw 'No Bluetooth radio found' }; "
        f"foreach ($r in $bt) {{ Await ($r.SetStateAsync([Windows.Devices.Radios.RadioState]::{target_state})) "
        "([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null }; "
        f"Write-Output 'Bluetooth {target_state}'"
    )
    proc = run_hidden(["powershell", "-NoProfile", "-Command", ps], timeout=20)
    if proc.returncode != 0:
        raise ToolError((proc.stderr or proc.stdout or "Bluetooth toggle failed").strip())
    return {"state": mode, "output": proc.stdout.strip()}


@tool(
    name="find_large_files",
    description="Find large files above min_mb megabytes inside a folder or drive.",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "root": {"type": "string", "default": "~"},
            "min_mb": {"type": "integer", "minimum": 1, "maximum": 100000, "default": 100},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25},
        },
    },
)
def find_large_files(ctx, root: str = "~", min_mb: int = 100, limit: int = 25) -> dict:
    base = ctx.config.expand(root)
    if not os.path.isdir(base):
        raise ToolError(f"Folder not found: {base}")
    threshold = int(min_mb) * 1024 * 1024
    found: list[tuple[int, str]] = []
    for current_root, _dirs, files in os.walk(base):
        for name in files:
            full = os.path.join(current_root, name)
            try:
                size = os.path.getsize(full)
                if size >= threshold:
                    found.append((size, full))
            except OSError:
                continue
    found.sort(reverse=True)
    return {
        "root": base,
        "min_mb": min_mb,
        "count": len(found),
        "matches": [{"path": p, "size_mb": round(sz / (1024 * 1024), 1)} for sz, p in found[:limit]],
    }


@tool(
    name="scan_temp_files",
    description="Scan Windows user temporary files (%TEMP%) and report count and total size without deleting anything.",
    risk=RISK_SAFE,
)
def scan_temp_files(ctx) -> dict:
    import tempfile

    temp_dir = tempfile.gettempdir()
    count = 0
    total_bytes = 0
    for root, _dirs, files in os.walk(temp_dir):
        for name in files:
            count += 1
            try:
                total_bytes += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return {"temp_dir": temp_dir, "file_count": count, "total_mb": round(total_bytes / (1024 * 1024), 2)}


@tool(
    name="clean_temp_files",
    description="Delete unlocked files in the user's %TEMP% folder to free disk space. Dangerous tier: always asks confirmation.",
    risk=RISK_DANGEROUS,
    parameters={
        "type": "object",
        "properties": {"dry_run": {"type": "boolean", "default": False}},
    },
)
def clean_temp_files(ctx, dry_run: bool = False) -> dict:
    import shutil
    import tempfile

    temp_dir = tempfile.gettempdir()
    removed = 0
    freed_bytes = 0
    skipped = 0
    for entry in os.scandir(temp_dir):
        if entry.name.startswith("jarvis-"):
            continue
        try:
            if entry.is_file(follow_symlinks=False):
                size = entry.stat().st_size
                if not dry_run:
                    os.remove(entry.path)
                removed += 1
                freed_bytes += size
            elif entry.is_dir(follow_symlinks=False):
                size = sum(
                    os.path.getsize(os.path.join(r, f))
                    for r, _d, files in os.walk(entry.path)
                    for f in files
                    if os.path.exists(os.path.join(r, f))
                )
                if not dry_run:
                    shutil.rmtree(entry.path, ignore_errors=False)
                removed += 1
                freed_bytes += size
        except OSError:
            skipped += 1
    return {
        "temp_dir": temp_dir,
        "dry_run": dry_run,
        "removed_items": removed,
        "freed_mb": round(freed_bytes / (1024 * 1024), 2),
        "skipped_locked": skipped,
    }


@tool(
    name="system_performance_report",
    description="Detailed PC performance report: CPU, RAM, disk, network bytes, battery, and top processes.",
    risk=RISK_SAFE,
    aliases=["performance_report", "top_processes"],
)
def system_performance_report(ctx) -> dict:
    import psutil

    base = get_system_status(ctx)
    procs = []
    for proc in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
        try:
            info = proc.info
            mem_mb = round((info["memory_info"].rss if info.get("memory_info") else 0) / (1024 * 1024), 1)
            procs.append({
                "pid": info["pid"],
                "name": info["name"],
                "cpu_percent": round(float(info.get("cpu_percent") or 0.0), 1),
                "memory_mb": mem_mb,
            })
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    top_mem = sorted(procs, key=lambda p: p["memory_mb"], reverse=True)[:8]
    net = psutil.net_io_counters()
    base["network"] = {
        "sent_mb": round(net.bytes_sent / (1024 * 1024), 1),
        "recv_mb": round(net.bytes_recv / (1024 * 1024), 1),
    }
    base["top_processes_by_ram"] = top_mem
    return base


@tool(
    name="check_os_permissions",
    description="Check all Windows OS permissions needed by JARVIS (Microphone, Camera, Notifications, Storage, Admin, Network).",
    risk=RISK_SAFE,
    parameters={"type": "object", "properties": {"probe_camera": {"type": "boolean", "default": False}}},
    aliases=["os_permissions", "check_permissions"],
)
def check_os_permissions(ctx, probe_camera: bool = False) -> dict:
    from ..core.os_permissions import scan_required_permissions

    report = scan_required_permissions(ctx.config, request_os_prompts=True, probe_camera=probe_camera)
    ctx.extras["os_permissions"] = report
    return report


@tool(
    name="open_permission_settings",
    description="Open Windows Privacy Settings for a specific JARVIS permission area (microphone, camera, notifications, bluetooth).",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {"area": {"type": "string", "enum": ["microphone", "camera", "notifications", "bluetooth"]}},
        "required": ["area"],
    },
)
def open_permission_settings(ctx, area: str) -> dict:
    from ..core.os_permissions import open_windows_privacy_settings

    try:
        return open_windows_privacy_settings(area)
    except Exception as exc:
        raise ToolError(f"Could not open Windows Settings for '{area}': {exc}") from exc

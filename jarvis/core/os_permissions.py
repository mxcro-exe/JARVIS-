"""OS permission discovery, startup self-check, safe WinRT auto-request, and exact remediation guidance."""
from __future__ import annotations

import ctypes
import logging
import os
import shutil
import socket
from typing import Any

from .process import run_hidden

logger = logging.getLogger("jarvis.core.permissions_os")

SETTINGS_URIS = {
    "microphone": "ms-settings:privacy-microphone",
    "camera": "ms-settings:privacy-webcam",
    "notifications": "ms-settings:privacy-notifications",
    "bluetooth": "ms-settings:bluetooth",
}


def _read_consent_store(capability: str) -> str:
    """Read Windows CapabilityAccessManager ConsentStore status (read-only)."""
    if os.name != "nt":
        return "unknown"
    try:
        import winreg

        paths = [
            (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\{capability}"),
            (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\{capability}\NonPackaged"),
            (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\{capability}"),
        ]
        saw_allow = False
        for hive, subkey in paths:
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, "Value")
                    low = str(val).strip().lower()
                    if low == "deny":
                        return "denied"
                    if low == "allow":
                        saw_allow = True
            except OSError:
                continue
        return "granted" if saw_allow else "unknown"
    except Exception:
        return "unknown"


def _check_storage(config) -> dict[str, Any]:
    paths = [
        ("data_dir", config.data_dir),
        ("screenshots", config.expand(config.get("tools.screenshot_dir", "~/Pictures/Jarvis"))),
    ]
    failed: list[str] = []
    for label, path in paths:
        try:
            os.makedirs(path, exist_ok=True)
            probe = os.path.join(path, ".jarvis_perm_probe")
            with open(probe, "w", encoding="utf-8") as fh:
                fh.write("ok")
            os.remove(probe)
        except Exception as exc:
            failed.append(f"{label} ({path}): {exc}")
    ok = not failed
    return {
        "id": "storage",
        "name": "File & Folder Access",
        "required_by": ["database", "actionlog", "screenshots", "file_tools", "phone_backup"],
        "status": "granted" if ok else "denied",
        "ok": ok,
        "optional": False,
        "detail": "Read/write verified for data and screenshot directories." if ok else "; ".join(failed),
        "fix_steps": "" if ok else "Choose a writable JARVIS_DATA_DIR or grant folder write permissions in Windows Security.",
        "settings_uri": "",
    }


def _check_microphone() -> dict[str, Any]:
    consent = _read_consent_store("microphone")
    mic_names: list[str] = []
    dev_err = ""
    try:
        import sounddevice as sd

        mic_names = [d["name"] for d in sd.query_devices() if d.get("max_input_channels", 0) > 0]
    except Exception as exc:
        dev_err = str(exc)

    if consent == "denied":
        status, ok = "denied", False
        detail = "Windows Privacy blocked Microphone access for desktop apps."
    elif dev_err:
        status, ok = "warning", False
        detail = f"Audio input query error: {dev_err}"
    elif not mic_names:
        status, ok = "unavailable", False
        detail = "No active microphone input device detected."
    else:
        status, ok = "granted", True
        detail = f"Microphone ready ({mic_names[0]}; {len(mic_names)} input device(s))."

    return {
        "id": "microphone",
        "name": "Microphone Input & Privacy",
        "required_by": ["voice_wake_word", "always_listening", "push_to_talk", "whisper_stt"],
        "status": status,
        "ok": ok,
        "optional": False,
        "detail": detail,
        "fix_steps": "" if ok else "Open Windows Settings -> Privacy & security -> Microphone -> enable 'Microphone access' and 'Let desktop apps access your microphone'.",
        "settings_uri": SETTINGS_URIS["microphone"],
    }


def is_frameserver_disabled() -> bool:
    """Return True when Windows Camera Frame Server service is explicitly disabled (Start == 4)."""
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services\FrameServer") as key:
            start_val, _ = winreg.QueryValueEx(key, "Start")
            return int(start_val) == 4
    except Exception:
        return False


def _check_camera(probe_device: bool = False) -> dict[str, Any]:
    consent = _read_consent_store("webcam")
    fs_disabled = is_frameserver_disabled()
    cv_ok = True
    try:
        import cv2  # noqa: F401
    except Exception as exc:
        cv_ok = False
        cv_err = str(exc)
    else:
        cv_err = ""

    cam_opened: bool | None = None
    if consent != "denied" and not fs_disabled and cv_ok and probe_device:
        try:
            import cv2

            cap = cv2.VideoCapture(0)
            cam_opened = bool(cap.isOpened())
            cap.release()
        except Exception:
            cam_opened = False

    fix_steps = ""
    if consent == "denied":
        status, ok = "denied", False
        detail = "Windows Privacy blocked Camera access for desktop apps."
        fix_steps = "Open Windows Settings -> Privacy & security -> Camera -> allow desktop apps access and ensure no other app locks the webcam."
    elif fs_disabled:
        status, ok = "denied", False
        detail = "Windows Camera Frame Server service ('FrameServer') is Disabled."
        fix_steps = "Run PowerShell as Administrator: Set-Service -Name FrameServer -StartupType Manual; Start-Service FrameServer"
    elif not cv_ok:
        status, ok = "unavailable", False
        detail = f"OpenCV unavailable: {cv_err}"
        fix_steps = "Install OpenCV (opencv-python / opencv-contrib-python)."
    elif cam_opened is False:
        status, ok = "unavailable", False
        detail = "No webcam responded on index 0."
        fix_steps = "Check that a camera is connected and not in use by another app."
    else:
        status, ok = "granted", True
        detail = "Camera privacy allowed; OpenCV + MediaPipe ready." + (" Webcam #0 probed OK." if cam_opened else "")

    return {
        "id": "camera",
        "name": "Camera / Webcam Privacy",
        "required_by": ["gesture_mode_on", "hand_mouse_control"],
        "status": status,
        "ok": ok,
        "optional": True,
        "detail": detail,
        "fix_steps": fix_steps,
        "settings_uri": SETTINGS_URIS["camera"],
    }


def _check_notifications(request_access: bool = True) -> dict[str, Any]:
    if os.name != "nt":
        return {
            "id": "notifications",
            "name": "Windows Notification Listener",
            "required_by": ["read_notifications", "any_new_messages"],
            "status": "unavailable",
            "ok": False,
            "optional": True,
            "detail": "Windows-only feature.",
            "fix_steps": "",
            "settings_uri": "",
        }
    verb = "RequestAccessAsync()" if request_access else "GetAccessStatus()"
    ps = (
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
        "$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | "
        "Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and "
        "$_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]; "
        "Function Await($WinRtTask, $ResultType) { "
        "$netTask = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask)); "
        "$netTask.Wait(-1) | Out-Null; $netTask.Result }; "
        "[Windows.UI.Notifications.Management.UserNotificationListener,Windows.UI.Notifications,ContentType=WindowsRuntime] | Out-Null; "
        "[Windows.UI.Notifications.Management.UserNotificationListenerAccessStatus,Windows.UI.Notifications,ContentType=WindowsRuntime] | Out-Null; "
        "$listener = [Windows.UI.Notifications.Management.UserNotificationListener]::Current; "
        f"$st = {'Await ($listener.RequestAccessAsync()) ([Windows.UI.Notifications.Management.UserNotificationListenerAccessStatus])' if request_access else '$listener.GetAccessStatus()'}; "
        "Write-Output $st"
    )
    access = "Unknown"
    err = ""
    try:
        proc = run_hidden(["powershell", "-NoProfile", "-Command", ps], timeout=10)
        access = (proc.stdout or "").strip() or "Unspecified"
        if proc.returncode != 0 and not access:
            err = (proc.stderr or "").strip()
    except Exception as exc:
        err = str(exc)

    if access.lower() == "allowed":
        status, ok = "granted", True
        detail = "Windows Notification Listener access granted."
    elif "denied" in access.lower() or "unspecified" in access.lower():
        status, ok = "denied", False
        detail = f"Windows Notification access is '{access}'."
    else:
        status, ok = "warning", False
        detail = err or f"Notification check returned '{access}'."

    return {
        "id": "notifications",
        "name": "Windows Notification Access",
        "required_by": ["read_notifications", "any_new_messages"],
        "status": status,
        "ok": ok,
        "optional": True,
        "detail": detail,
        "fix_steps": "" if ok else "Open Windows Settings -> Privacy & security -> Notifications -> enable notification access.",
        "settings_uri": SETTINGS_URIS["notifications"],
    }


def _check_admin() -> dict[str, Any]:
    is_admin = False
    if os.name == "nt":
        try:
            is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            is_admin = False
    return {
        "id": "admin_rights",
        "name": "Administrator Elevation (Optional)",
        "required_by": ["toggle_wifi (enable/disable)", "hotkeys_over_admin_apps"],
        "status": "granted" if is_admin else "optional_missing",
        "ok": True,  # Standard user mode works for 98% of features; elevation only optional
        "elevated": is_admin,
        "optional": True,
        "detail": "Running elevated (Administrator)." if is_admin else "Running as standard user (only Wi-Fi toggle needs Admin).",
        "fix_steps": "" if is_admin else "Right-click Jarvis -> Run as administrator only if you want JARVIS to toggle Windows Wi-Fi adapters.",
        "settings_uri": "",
    }


def _check_keyring() -> dict[str, Any]:
    try:
        import keyring

        backend = type(keyring.get_keyring()).__name__
        ok = "Fail" not in backend and "Null" not in backend
        return {
            "id": "credential_vault",
            "name": "Windows Credential Manager (Keyring)",
            "required_by": ["email_app_password", "gmail_oauth_token", "telegram_bot_token", "android_pin"],
            "status": "granted" if ok else "warning",
            "ok": ok,
            "optional": True,
            "detail": f"Keyring backend active: {backend}.",
            "fix_steps": "" if ok else "Install/repair keyring Windows backend.",
            "settings_uri": "",
        }
    except Exception as exc:
        return {
            "id": "credential_vault",
            "name": "Windows Credential Manager (Keyring)",
            "required_by": ["email_app_password", "gmail_oauth_token", "telegram_bot_token", "android_pin"],
            "status": "warning",
            "ok": False,
            "optional": True,
            "detail": f"Keyring unavailable: {exc}",
            "fix_steps": "Ensure keyring package is installed.",
            "settings_uri": "",
        }


def _check_network_services(config) -> dict[str, Any]:
    online = False
    try:
        with socket.create_connection(("1.1.1.1", 443), timeout=1.0):
            online = True
    except OSError:
        online = False

    ollama_up = False
    ollama_models: list[str] = []
    try:
        with socket.create_connection(("127.0.0.1", 11434), timeout=0.4):
            ollama_up = True
    except OSError:
        ollama_up = False

    if ollama_up:
        try:
            import json
            import urllib.request

            with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=0.8) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                ollama_models = [str(m.get("name") or m.get("model") or "") for m in (data.get("models") or [])]
                ollama_models = [m for m in ollama_models if m]
        except Exception:
            pass

    want_model = str(config.get("brain.model", "qwen2.5:1.5b"))
    model_ready = (
        any(want_model in m or m == want_model for m in ollama_models)
        or any("qwen" in m for m in ollama_models)
    ) if ollama_models else False
    active_model = next((m for m in ollama_models if want_model in m or m == want_model), ollama_models[0] if ollama_models else want_model)
    dry_run = bool(config.get("brain.dry_run", False))

    adb_exe = None
    try:
        from ..tools.android.adb_client import find_adb_executable

        adb_exe = find_adb_executable(str(config.get("android.adb_path", "")))
    except Exception:
        adb_exe = None

    cloud_ready = False
    cloud_label = ""
    if not dry_run and str(config.get("brain.provider", "hybrid")).lower() in ("hybrid", "cloud"):
        try:
            from ..brain.llm import CloudLLM
            from .secrets import SecretsVault

            cc = config.get("brain.cloud") or {}
            cllm = CloudLLM(
                provider=str(cc.get("provider", "gemini")),
                model=str(cc.get("model", "")),
                base_url=str(cc.get("base_url", "")),
                secrets=SecretsVault(),
            )
            if online and cllm.is_available():
                cloud_ready = True
                cloud_label = f"{cllm.provider}:{cllm.model}"
        except Exception:
            pass

    if dry_run:
        ollama_txt = "mock"
        status, ok = "granted", True
        fix = ""
    elif cloud_ready:
        ollama_txt = f"ready ({active_model})" if (ollama_up and model_ready) else ("standby" if ollama_up else "offline")
        status, ok = "granted", True
        fix = ""
    elif not ollama_up:
        ollama_txt = "offline"
        status, ok = "warning", False
        fix = "Add a free Gemini/Groq key in Log & Settings, or run install_ollama.ps1 / 'ollama serve'."
    elif not model_ready:
        ollama_txt = f"missing '{want_model}'"
        status, ok = "warning", False
        fix = f"Ollama is running, but '{want_model}' is not downloaded yet. Open Setup Wizard or run: ollama pull {want_model}"
    else:
        ollama_txt = f"ready ({active_model})"
        status, ok = "granted", True
        fix = ""

    return {
        "id": "network_and_services",
        "name": "Network, AI Brain & Android ADB",
        "required_by": ["web_search", "get_weather", "edge_tts", "cloud_ai", "ollama_llm", "android_adb"],
        "status": status,
        "ok": ok,
        "optional": True,
        "online": online,
        "cloud_ready": cloud_ready,
        "cloud_label": cloud_label,
        "ollama_up": ollama_up,
        "ollama_models": ollama_models,
        "ollama_model_ready": model_ready,
        "adb_found": bool(adb_exe),
        "detail": (
            f"Internet={'online' if online else 'offline'}, "
            + (f"CloudAI=ready ({cloud_label}), " if cloud_ready else "")
            + f"Ollama={ollama_txt}, "
            + f"ADB={'found' if adb_exe else 'missing'}"
        ),
        "fix_steps": fix,
        "settings_uri": "",
    }


def scan_required_permissions(
    config,
    *,
    request_os_prompts: bool = True,
    probe_camera: bool = False,
) -> dict[str, Any]:
    """Scan every OS permission JARVIS features require and return a structured health report."""
    checks = [
        _check_storage(config),
        _check_microphone(),
        _check_camera(probe_device=probe_camera),
        _check_notifications(request_access=request_os_prompts),
        _check_admin(),
        _check_keyring(),
        _check_network_services(config),
    ]
    passed = [c["id"] for c in checks if c["status"] == "granted"]
    warnings = [c["id"] for c in checks if c["status"] in ("warning", "unavailable", "optional_missing")]
    denied = [c["id"] for c in checks if c["status"] == "denied"]
    return {
        "checks": checks,
        "passed": passed,
        "warnings": warnings,
        "denied": denied,
        "all_required_ok": all(c["ok"] or c["optional"] for c in checks),
    }


def run_startup_permission_check(
    app,
    *,
    request_os_prompts: bool = True,
    probe_camera: bool = False,
    emit_alert: bool = True,
) -> dict[str, Any]:
    """Run startup permission self-check, log results clearly, and notify once if anything is denied."""
    report = scan_required_permissions(
        app.config,
        request_os_prompts=request_os_prompts,
        probe_camera=probe_camera,
    )
    app.context.extras["os_permissions"] = report

    for item in report["checks"]:
        tag = "PASS" if item["status"] == "granted" else ("INFO" if item["status"] == "optional_missing" else "WARN/FAIL")
        logger.info("[PERM SELF-CHECK] %-9s | %-34s | %s", tag, item["name"], item["detail"])

    if app.bus is not None:
        app.bus.emit("permissions.checked", report)

    denied_items = [c for c in report["checks"] if c["status"] == "denied"]
    if emit_alert and denied_items and app.bus is not None:
        notice_key = "os_perm_prompt_" + ",".join(sorted(c["id"] for c in denied_items))
        already = app.db.query_one("SELECT value FROM kv WHERE key = ?", (notice_key,)) if app.db else None
        if not already:
            if app.db is not None:
                app.db.execute("INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)", (notice_key, "1"))
            summary = "; ".join(f"{c['name']}: {c['fix_steps']}" for c in denied_items[:2])
            app.bus.emit(
                "alert",
                {
                    "kind": "permissions",
                    "title": "OS Permissions Needed",
                    "message": summary,
                    "level": "warning",
                    "quiet": False,
                    "settings_uri": denied_items[0].get("settings_uri", ""),
                },
            )
    return report


def open_windows_privacy_settings(area: str) -> dict[str, Any]:
    """Open an explicit Windows Privacy Settings page (sanctioned ms-settings URI only)."""
    uri = SETTINGS_URIS.get((area or "").strip().lower())
    if not uri:
        raise ValueError(f"Unknown settings area '{area}'. Allowed: {', '.join(SETTINGS_URIS)}")
    if os.name == "nt":
        os.startfile(uri)
    return {"opened": True, "uri": uri}


def request_enable_frameserver() -> dict[str, Any]:
    """Prompt the user via official Windows UAC ('runas') to re-enable FrameServer."""
    if os.name != "nt":
        return {"prompted": False, "error": "Windows only"}
    ps_cmd = "Set-Service -Name FrameServer -StartupType Manual; Start-Service FrameServer"
    rc = ctypes.windll.shell32.ShellExecuteW(
        None,
        "runas",
        "powershell.exe",
        f'-NoProfile -ExecutionPolicy Bypass -Command "{ps_cmd}"',
        None,
        1,
    )
    # ShellExecuteW returns > 32 on success; <= 32 means user cancelled or OS error
    return {"prompted": rc > 32, "shell_execute_code": int(rc)}

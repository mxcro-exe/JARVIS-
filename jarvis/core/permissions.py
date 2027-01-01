"""Permission tiers and the confirmation flow.

Tiers:
  safe       - runs directly (open app, volume, screenshot, get info)
  medium     - confirmed once, then allowed for the session (send mail, move files, type text)
  dangerous  - ALWAYS confirmed, never auto-allowed (delete, shutdown, shell, payments)

Everything the assistant does is written to the Action Log with its tier and approval.
"""
from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

RISK_SAFE = "safe"
RISK_MEDIUM = "medium"
RISK_DANGEROUS = "dangerous"

RISK_ORDER = {RISK_SAFE: 0, RISK_MEDIUM: 1, RISK_DANGEROUS: 2}

RISK_BADGE = {
    RISK_SAFE: "SAFE",
    RISK_MEDIUM: "CONFIRM",
    RISK_DANGEROUS: "DANGER",
}

_ACTION_TEMPLATES = {
    "open_app": "Open application '{name}'",
    "close_app": "Close application '{name}' (unsaved work may be lost)",
    "focus_window": "Focus window '{title}'",
    "list_running_apps": "List running applications",
    "list_folder": "List folder '{path}'",
    "create_file": "Create file '{path}'",
    "read_file": "Read file '{path}'",
    "write_file": "Write to file '{path}' (previous content is backed up)",
    "move_path": "Move '{src}' to '{dst}'",
    "copy_path": "Copy '{src}' to '{dst}'",
    "rename_path": "Rename '{src}' to '{new_name}'",
    "delete_path": "DELETE '{path}' permanently",
    "search_files": "Search files matching '{pattern}' under '{root}'",
    "get_system_status": "Read system status (CPU, RAM, disk, battery)",
    "set_volume": "Change system volume",
    "set_brightness": "Change screen brightness",
    "take_screenshot": "Take a screenshot and save it",
    "get_clipboard": "Read the clipboard",
    "set_clipboard": "Set the clipboard contents",
    "type_text": "Type text into the active window",
    "press_hotkey": "Press hotkey '{keys}'",
    "run_command": "RUN SHELL COMMAND: {command}",
    "open_url": "Open URL '{url}' in the browser",
    "media_control": "Media control: {action}",
    "remember_fact": "Remember: {fact}",
    "list_memories": "Show stored memories",
    "forget_memory": "Forget memory #{memory_id}",
    "get_time": "Read current date and time",
    "lock_screen": "Lock the workstation",
    "power_action": "POWER ACTION: {action}",
    "undo_last_action": "Undo the last reversible file action",
    "window_action": "Window '{title}': {action}",
    "ui_click": "Click UI element '{control_name}'",
    "ui_type": "Type into UI element '{control_name}'",
    "mouse_click": "Mouse {button} click ({clicks}x)",
    "toggle_wifi": "Set Wi-Fi state to '{state}'",
    "toggle_bluetooth": "Set Bluetooth state to '{state}'",
    "clean_temp_files": "DELETE Windows %TEMP% files (dry_run={dry_run})",
    "send_email": "SEND EMAIL to '{to}' with subject '{subject}'",
    "telegram_send": "Send Telegram message to '{chat_id}'",
    "android_call": "PHONE CALL action '{action}' ({contact})",
    "android_message_open": "Open {app} chat for '{contact}' with text '{text}'",
    "android_message_send": "SEND PHONE MESSAGE via {app} to '{contact}': '{text}'",
    "android_uninstall_app": "UNINSTALL Android app '{app_name}'",
    "android_unlock": "Wake and unlock Android phone using stored PIN",
    "android_install_apk": "Install APK '{apk_path}' on Android phone",
    "android_whatsapp_call": "WHATSAPP CALL to '{contact}' (video={video})",
    "android_screen_record": "Screen record Android phone ({action})",
    "android_setting": "Change phone '{setting}' to '{value}'",
    "android_backup_folder": "Back up phone folder '{remote_dir}' to '{dst_folder}'",
}


def describe_action(tool: str, args: dict[str, Any]) -> str:
    template = _ACTION_TEMPLATES.get(tool)
    if not template:
        try:
            return f"{tool}({json.dumps(args, ensure_ascii=False)})"
        except (TypeError, ValueError):
            return f"{tool}()"
    try:
        return template.format(**args)
    except (KeyError, IndexError, ValueError):
        return f"{tool}({json.dumps(args, ensure_ascii=False)})"


@dataclass
class ConfirmationRequest:
    tool: str
    risk: str
    args: dict[str, Any]
    description: str
    source: str = "unknown"
    timeout: int = 60


@dataclass
class ConfirmationResult:
    allowed: bool
    remember_session: bool = False
    persist: bool = False


class Confirmer(ABC):
    @abstractmethod
    def confirm(self, request: ConfirmationRequest) -> ConfirmationResult:
        ...


class AutoApproveConfirmer(Confirmer):
    def __init__(self, remember: bool = False) -> None:
        self.remember = remember

    def confirm(self, request: ConfirmationRequest) -> ConfirmationResult:
        return ConfirmationResult(allowed=True, remember_session=self.remember)


class AutoDenyConfirmer(Confirmer):
    def confirm(self, request: ConfirmationRequest) -> ConfirmationResult:
        return ConfirmationResult(allowed=False)


class CliConfirmer(Confirmer):
    """Interactive console confirmation with read-back of the exact action."""

    def __init__(self, timeout: int = 60) -> None:
        self.timeout = timeout

    def confirm(self, request: ConfirmationRequest) -> ConfirmationResult:
        badge = RISK_BADGE.get(request.risk, request.risk.upper())
        print(f"\n  [{badge}] Confirmation required")
        print(f"  Action : {request.description}")
        try:
            args_line = json.dumps(request.args, ensure_ascii=False)
        except (TypeError, ValueError):
            args_line = str(request.args)
        print(f"  Details: {args_line}")
        print(f"  Tool   : {request.tool} | Source: {request.source}")
        allow_persist = request.risk != RISK_DANGEROUS
        options = "y=yes, n=no"
        if allow_persist:
            options += ", a=allow this tool for this session, s=always allow (save to config)"
        try:
            answer = input(f"  Allow? ({options}): ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return ConfirmationResult(allowed=False)
        if answer in ("y", "yes"):
            return ConfirmationResult(allowed=True)
        if allow_persist and answer in ("a", "always"):
            return ConfirmationResult(allowed=True, remember_session=True)
        if allow_persist and answer in ("s", "save"):
            return ConfirmationResult(allowed=True, remember_session=True, persist=True)
        return ConfirmationResult(allowed=False)


@dataclass
class Decision:
    allowed: bool
    approval: str
    risk: str
    reason: str = ""


class PermissionManager:
    def __init__(
        self,
        config,
        confirmer: Confirmer,
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config
        self.confirmer = confirmer
        self.logger = logger or logging.getLogger("jarvis.permissions")
        self._session_allow: set[str] = set()

    def authorize(
        self,
        tool: str,
        risk: str,
        args: dict[str, Any],
        source: str = "unknown",
        description: str | None = None,
    ) -> Decision:
        if tool in (self.config.get("permissions.deny") or []):
            self.logger.warning("Blocked by deny-list: %s", tool)
            return Decision(False, "denied", risk, "tool is in the deny list")

        if risk == RISK_SAFE:
            return Decision(True, "auto-safe", risk)

        if tool in (self.config.get("permissions.allow") or []):
            return Decision(True, "policy-allow", risk)

        if tool == "send_email":
            trusted = {str(x).strip().lower() for x in (self.config.get("comms.email.trusted_auto_reply") or [])}
            recipient = str((args or {}).get("to") or "").strip().lower()
            if recipient and recipient in trusted:
                return Decision(True, "trusted-auto-reply", risk)

        if risk != RISK_DANGEROUS and tool in self._session_allow:
            return Decision(True, "session-allow", risk)

        request = ConfirmationRequest(
            tool=tool,
            risk=risk,
            args=args,
            description=description or describe_action(tool, args),
            source=source,
            timeout=int(self.config.get("tools.confirmation_timeout_seconds", 60)),
        )
        result = self.confirmer.confirm(request)
        if not result.allowed:
            self.logger.info("User rejected %s (%s)", tool, risk)
            return Decision(False, "user-rejected", risk, "user rejected or confirmation timed out")
        if result.persist:
            allowed = list(self.config.get("permissions.allow") or [])
            if tool not in allowed:
                allowed.append(tool)
            self.config.set("permissions.allow", allowed)
            try:
                self.config.save()
            except OSError:
                self.logger.exception("Could not persist permission for %s", tool)
            return Decision(True, "saved-allow", risk)
        if result.remember_session:
            self._session_allow.add(tool)
            return Decision(True, "session-allow", risk)
        return Decision(True, "user-confirmed", risk)

    def session_allowed(self) -> list[str]:
        return sorted(self._session_allow)

    def forget_session(self, tool: str | None = None) -> None:
        if tool:
            self._session_allow.discard(tool)
        else:
            self._session_allow.clear()

"""Desktop input tools: clipboard, typing, hotkeys, shell commands."""
from __future__ import annotations

import logging

from .registry import RISK_DANGEROUS, RISK_MEDIUM, RISK_SAFE, ToolError, tool

logger = logging.getLogger("jarvis.tools.desktop")


@tool(description="Read the current text clipboard contents.", risk=RISK_SAFE, aliases=["get_clipboard"])
def clipboard_read(ctx) -> dict:
    try:
        import pyperclip
    except Exception as exc:
        raise ToolError(f"Clipboard unavailable: {exc}")
    try:
        text = pyperclip.paste()
    except Exception as exc:
        raise ToolError(f"Clipboard read failed: {exc}")
    return {"text": text, "length": len(text)}


@tool(
    description="Set the clipboard text contents.",
    risk=RISK_MEDIUM,
    parameters={"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
    aliases=["set_clipboard", "copy_to_clipboard"],
)
def clipboard_write(ctx, text: str) -> dict:
    try:
        import pyperclip
    except Exception as exc:
        raise ToolError(f"Clipboard unavailable: {exc}")
    try:
        pyperclip.copy(text)
    except Exception as exc:
        raise ToolError(f"Clipboard write failed: {exc}")
    return {"copied": True, "length": len(text)}


@tool(
    name="type_text",
    description="Type text into the currently focused window. Non-ASCII text (e.g. Tamil) is pasted via the clipboard.",
    risk=RISK_MEDIUM,
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "maxLength": 4000},
            "interval": {"type": "number", "minimum": 0, "maximum": 0.5, "default": 0.02},
            "press_enter": {"type": "boolean", "default": False},
        },
        "required": ["text"],
    },
)
def type_text(ctx, text: str, interval: float = 0.02, press_enter: bool = False) -> dict:
    try:
        import pyautogui
    except Exception as exc:
        raise ToolError(f"Input control unavailable: {exc}")
    method = "typed"
    try:
        if any(ord(ch) > 127 for ch in text):
            import pyperclip

            pyperclip.copy(text)
            pyautogui.hotkey("ctrl", "v")
            method = "pasted"
        else:
            pyautogui.typewrite(text, interval=interval)
        if press_enter:
            pyautogui.press("enter")
    except Exception as exc:
        raise ToolError(f"Typing failed: {exc}")
    return {"typed_chars": len(text), "method": method, "pressed_enter": press_enter}


@tool(
    name="press_hotkey",
    description="Press a keyboard shortcut in the active window, e.g. 'ctrl+s', 'alt+tab', 'win+d'.",
    risk=RISK_MEDIUM,
    parameters={
        "type": "object",
        "properties": {"keys": {"type": "string", "maxLength": 40}},
        "required": ["keys"],
    },
)
def press_hotkey(ctx, keys: str) -> dict:
    try:
        import pyautogui
    except Exception as exc:
        raise ToolError(f"Input control unavailable: {exc}")
    aliases = {
        "win": "win", "windows": "win", "ctrl": "ctrl", "control": "ctrl", "alt": "alt",
        "shift": "shift", "esc": "escape", "return": "enter", "space": "space",
    }
    parts = [aliases.get(part.strip().lower(), part.strip().lower()) for part in keys.split("+") if part.strip()]
    if not parts:
        raise ToolError("Empty hotkey")
    try:
        pyautogui.hotkey(*parts)
    except Exception as exc:
        raise ToolError(f"Hotkey '{keys}' failed: {exc}")
    return {"pressed": "+".join(parts)}


@tool(
    name="run_command",
    description="Run a PowerShell or shell command on this PC and return its output. Dangerous tier: always confirmed.",
    risk=RISK_DANGEROUS,
    parameters={
        "type": "object",
        "properties": {
            "command": {"type": "string", "maxLength": 2000},
            "shell": {"type": "string", "enum": ["powershell", "cmd"], "default": "powershell"},
            "timeout_seconds": {"type": "integer", "minimum": 1, "maximum": 600, "default": 60},
        },
        "required": ["command"],
    },
)
def run_command(ctx, command: str, shell: str = "powershell", timeout_seconds: int = 60) -> dict:
    if shell == "powershell":
        argv = ["powershell", "-NoProfile", "-NonInteractive", "-Command", command]
    else:
        argv = ["cmd", "/c", command]
    import subprocess

    from ..core.process import run_hidden

    timeout = int(ctx.config.get("tools.command_timeout_seconds", 60) if timeout_seconds is None else timeout_seconds)
    try:
        proc = run_hidden(argv, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ToolError(f"Command timed out after {timeout}s")
    except Exception as exc:
        raise ToolError(f"Command failed to run: {exc}")
    limit = int(ctx.config.get("tools.max_command_output_chars", 4000))
    stdout = (proc.stdout or "")[:limit]
    stderr = (proc.stderr or "")[:limit]
    return {
        "returncode": proc.returncode,
        "stdout": stdout,
        "stderr": stderr,
        "truncated": bool(len(proc.stdout or "") > limit or len(proc.stderr or "") > limit),
    }


@tool(
    name="mouse_move",
    description="Move the mouse cursor to screen coordinates (x, y).",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "x": {"type": "integer", "minimum": 0},
            "y": {"type": "integer", "minimum": 0},
            "duration": {"type": "number", "minimum": 0, "maximum": 3, "default": 0.15},
        },
        "required": ["x", "y"],
    },
)
def mouse_move(ctx, x: int, y: int, duration: float = 0.15) -> dict:
    try:
        import pyautogui
    except Exception as exc:
        raise ToolError(f"Mouse control unavailable: {exc}")
    pyautogui.moveTo(int(x), int(y), duration=float(duration))
    pos = pyautogui.position()
    return {"x": int(pos.x), "y": int(pos.y)}


@tool(
    name="mouse_click",
    description="Click the mouse (left, right, or double) at optional coordinates (x, y) or current cursor position.",
    risk=RISK_MEDIUM,
    parameters={
        "type": "object",
        "properties": {
            "button": {"type": "string", "enum": ["left", "right", "middle"], "default": "left"},
            "clicks": {"type": "integer", "minimum": 1, "maximum": 3, "default": 1},
            "x": {"type": "integer", "minimum": 0},
            "y": {"type": "integer", "minimum": 0},
        },
    },
)
def mouse_click(ctx, button: str = "left", clicks: int = 1, x: int | None = None, y: int | None = None) -> dict:
    try:
        import pyautogui
    except Exception as exc:
        raise ToolError(f"Mouse control unavailable: {exc}")
    if x is not None and y is not None:
        pyautogui.click(x=int(x), y=int(y), clicks=int(clicks), button=button)
    else:
        pyautogui.click(clicks=int(clicks), button=button)
    pos = pyautogui.position()
    return {"button": button, "clicks": int(clicks), "x": int(pos.x), "y": int(pos.y)}


@tool(
    name="mouse_scroll",
    description="Scroll the mouse wheel up (positive clicks) or down (negative clicks).",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "clicks": {"type": "integer", "minimum": -5000, "maximum": 5000},
            "x": {"type": "integer", "minimum": 0},
            "y": {"type": "integer", "minimum": 0},
        },
        "required": ["clicks"],
    },
)
def mouse_scroll(ctx, clicks: int, x: int | None = None, y: int | None = None) -> dict:
    try:
        import pyautogui
    except Exception as exc:
        raise ToolError(f"Mouse control unavailable: {exc}")
    if x is not None and y is not None:
        pyautogui.scroll(int(clicks), x=int(x), y=int(y))
    else:
        pyautogui.scroll(int(clicks))
    return {"scrolled": int(clicks)}

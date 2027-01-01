"""App and window control tools."""
from __future__ import annotations

import difflib
import logging
import os
import shutil
import subprocess

from .registry import RISK_MEDIUM, RISK_SAFE, ToolError, tool

logger = logging.getLogger("jarvis.tools.apps")

_START_MENU_DIRS = [
    os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), "Microsoft", "Windows", "Start Menu", "Programs"),
    os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs"),
]
_SHORTCUT_SUFFIXES = (".lnk", ".appref-ms", ".url")
_LAUNCH_SUFFIXES = (".exe", ".bat", ".cmd")


def _start_menu_targets() -> list[str]:
    found: list[str] = []
    for base in _START_MENU_DIRS:
        if not os.path.isdir(base):
            continue
        for root, _dirs, files in os.walk(base):
            for name in files:
                if name.lower().endswith(_SHORTCUT_SUFFIXES + _LAUNCH_SUFFIXES):
                    found.append(os.path.join(root, name))
    return found


def _fuzzy_pick(name: str, candidates: list[str]) -> tuple[str | None, float]:
    query = name.strip().lower().removesuffix(".exe")
    best, best_score = None, 0.0
    for candidate in candidates:
        stem = os.path.splitext(os.path.basename(candidate))[0].lower()
        score = difflib.SequenceMatcher(None, query, stem).ratio()
        if query and query in stem:
            score = max(score, 0.9)
        if score > best_score:
            best, best_score = candidate, score
    return best, best_score


@tool(
    name="open_app",
    description="Open an application on this PC by name (fuzzy match against the Start Menu, "
    "installed executables and the PATH). Examples: 'chrome', 'spotify', 'notepad', 'vs code'.",
    risk=RISK_SAFE,
    parameters={"type": "object", "properties": {"name": {"type": "string", "maxLength": 120}},
               "required": ["name"]},
    aliases=["open_application", "launch", "start_app"],
    examples=["open chrome", "launch spotify"],
)
def open_app(ctx, name: str) -> dict:
    query = (name or "").strip()
    if not query:
        raise ToolError("No application name given")

    for candidate in (query, query + ".exe"):
        exe = shutil.which(candidate)
        if exe:
            subprocess.Popen([exe], close_fds=True)
            return {"launched": query, "target": exe, "method": "path"}

    aliases = ctx.config.get("apps.aliases") or {}
    if query.lower() in aliases:
        target = aliases[query.lower()]
        os.startfile(target)
        return {"launched": query, "target": target, "method": "alias"}

    targets = _start_menu_targets()
    match, score = _fuzzy_pick(query, targets)
    if match and score >= 0.6:
        os.startfile(match)
        return {"launched": query, "target": match, "method": "start-menu", "match_score": round(score, 2)}

    try:
        os.startfile(query)
        return {"launched": query, "target": query, "method": "shell-open"}
    except Exception as exc:
        raise ToolError(f"Could not find or open '{query}'. Tried PATH, Start Menu and shell. ({exc})")


_PROTECTED_SYSTEM_PROCS = {
    "system", "idle", "smss.exe", "csrss.exe", "wininit.exe", "services.exe",
    "lsass.exe", "svchost.exe", "winlogon.exe", "dwm.exe", "explorer.exe", "jarvis.exe",
}


def _own_pid_ancestors() -> set[int]:
    import psutil

    pids = {os.getpid()}
    try:
        cur = psutil.Process(os.getpid())
        for anc in cur.parents():
            pids.add(anc.pid)
    except Exception:
        pass
    return pids


@tool(
    name="close_app",
    description="Close a running application by name. It asks the process to exit first; "
    "unsaved work may be lost. Never touches JARVIS itself or critical Windows processes.",
    risk=RISK_MEDIUM,
    parameters={"type": "object", "properties": {"name": {"type": "string", "maxLength": 120}},
               "required": ["name"]},
    aliases=["close_application", "quit_app"],
)
def close_app(ctx, name: str) -> dict:
    import psutil

    query = (name or "").strip().lower()
    if not query:
        raise ToolError("No application name given")
    protected_pids = _own_pid_ancestors()
    matches = []
    for proc in psutil.process_iter(["name", "pid"]):
        try:
            pid = int(proc.info["pid"])
            pname = (proc.info["name"] or "").lower()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if pid in protected_pids or pname in _PROTECTED_SYSTEM_PROCS:
            continue
        stem = pname.removesuffix(".exe")
        ratio = difflib.SequenceMatcher(None, query, stem).ratio()
        if query == stem or query in pname or ratio >= 0.85:
            matches.append((proc, ratio))
    if not matches:
        raise ToolError(f"No running process matches '{name}'")
    closed, killed = [], []
    for proc, _ratio in matches[:10]:
        try:
            proc.terminate()
            try:
                proc.wait(timeout=3)
                closed.append(proc.info["name"])
            except psutil.TimeoutExpired:
                proc.kill()
                killed.append(proc.info["name"])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return {"closed": closed, "force_killed": killed}


@tool(
    name="list_running_apps",
    description="List applications currently running on this PC (process names).",
    risk=RISK_SAFE,
    aliases=["running_apps", "list_apps"],
)
def list_running_apps(ctx) -> dict:
    import psutil

    names: dict[str, int] = {}
    for proc in psutil.process_iter(["name"]):
        try:
            name = proc.info["name"]
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if name:
            names[name] = names.get(name, 0) + 1
    return {"apps": sorted(names), "count": len(names)}


@tool(
    name="focus_window",
    description="Bring a window to the foreground by title (fuzzy match on visible window titles).",
    risk=RISK_SAFE,
    parameters={"type": "object", "properties": {"title": {"type": "string", "maxLength": 200}},
               "required": ["title"]},
)
def focus_window(ctx, title: str) -> dict:
    try:
        import pygetwindow as gw
    except Exception as exc:
        raise ToolError(f"Window control unavailable: {exc}")
    query = (title or "").strip().lower()
    windows = [w for w in gw.getAllWindows() if (w.title or "").strip()]
    if not windows:
        raise ToolError("No visible windows found")
    best, best_score = None, 0.0
    for win in windows:
        text = (win.title or "").lower()
        ratio = difflib.SequenceMatcher(None, query, text).ratio()
        if query and query in text:
            ratio = max(ratio, 0.9)
        if ratio > best_score:
            best, best_score = win, ratio
    if not best or best_score < 0.4:
        raise ToolError(f"No window title matches '{title}'")
    try:
        if best.isMinimized:
            best.restore()
        best.activate()
    except Exception:
        try:
            best.minimize()
            best.restore()
            best.activate()
        except Exception as exc:
            raise ToolError(f"Could not focus window: {exc}")
    return {"focused": best.title, "match_score": round(best_score, 2)}


def _find_window(title: str):
    try:
        import pygetwindow as gw
    except Exception as exc:
        raise ToolError(f"Window control unavailable: {exc}")
    query = (title or "").strip().lower()
    windows = [w for w in gw.getAllWindows() if (w.title or "").strip()]
    if not windows:
        raise ToolError("No visible windows found")
    best, best_score = None, 0.0
    for win in windows:
        text = (win.title or "").lower()
        ratio = difflib.SequenceMatcher(None, query, text).ratio()
        if query and query in text:
            ratio = max(ratio, 0.9)
        if ratio > best_score:
            best, best_score = win, ratio
    if not best or best_score < 0.35:
        raise ToolError(f"No window title matches '{title}'")
    return best, round(best_score, 2)


@tool(
    name="list_windows",
    description="List visible desktop windows with their title, position, size, and minimized/maximized state.",
    risk=RISK_SAFE,
    aliases=["open_windows", "get_windows"],
)
def list_windows(ctx) -> dict:
    try:
        import pygetwindow as gw
    except Exception as exc:
        raise ToolError(f"Window enumeration unavailable: {exc}")
    items = []
    for win in gw.getAllWindows():
        title = (win.title or "").strip()
        if not title:
            continue
        items.append({
            "title": title,
            "active": bool(getattr(win, "isActive", False)),
            "minimized": bool(getattr(win, "isMinimized", False)),
            "maximized": bool(getattr(win, "isMaximized", False)),
            "bounds": {
                "left": int(getattr(win, "left", 0)),
                "top": int(getattr(win, "top", 0)),
                "width": int(getattr(win, "width", 0)),
                "height": int(getattr(win, "height", 0)),
            },
        })
    return {"count": len(items), "windows": items[:60]}


@tool(
    name="window_action",
    description="Minimize, maximize, restore, or close a desktop window by title.",
    risk=RISK_MEDIUM,
    parameters={
        "type": "object",
        "properties": {
            "title": {"type": "string", "maxLength": 200},
            "action": {"type": "string", "enum": ["minimize", "maximize", "restore", "close"]},
        },
        "required": ["title", "action"],
    },
    aliases=["minimize_window", "maximize_window"],
)
def window_action(ctx, title: str, action: str) -> dict:
    win, score = _find_window(title)
    act = action.lower().strip()
    try:
        if act == "minimize":
            win.minimize()
        elif act == "maximize":
            if win.isMinimized:
                win.restore()
            win.maximize()
        elif act == "restore":
            win.restore()
        elif act == "close":
            win.close()
        else:
            raise ToolError(f"Unsupported window action '{action}'")
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(f"Window action '{act}' failed on '{win.title}': {exc}")
    return {"window": win.title, "action": act, "match_score": score}


def _connect_uia_window(title: str | None = None):
    try:
        from pywinauto import Desktop
    except ImportError as exc:
        raise ToolError("pywinauto is not installed. Run: pip install pywinauto") from exc
    desktop = Desktop(backend="uia")
    windows = [w for w in desktop.windows() if (w.window_text() or "").strip()]
    if not windows:
        raise ToolError("No UIA desktop windows found")
    if not title:
        for win in windows:
            try:
                if win.is_active():
                    return win
            except Exception:
                continue
        return windows[0]
    query = title.strip().lower()
    best, best_score = None, 0.0
    for win in windows:
        text = (win.window_text() or "").lower()
        score = difflib.SequenceMatcher(None, query, text).ratio()
        if query in text:
            score = max(score, 0.92)
        if score > best_score:
            best, best_score = win, score
    if not best or best_score < 0.35:
        raise ToolError(f"No UI window matches '{title}'")
    return best


def _find_uia_control(win, name: str, control_type: str | None = None):
    query = name.strip().lower()
    best, best_score = None, 0.0
    for ctrl in win.descendants():
        try:
            ctype = ctrl.friendly_class_name() or ""
            if control_type and control_type.lower() not in ctype.lower():
                continue
            label = (ctrl.window_text() or "").strip()
            auto_id = (getattr(ctrl.element_info, "automation_id", "") or "").strip()
            for candidate in (label, auto_id):
                if not candidate:
                    continue
                low = candidate.lower()
                score = difflib.SequenceMatcher(None, query, low).ratio()
                if query in low:
                    score = max(score, 0.92)
                if score > best_score:
                    best, best_score = ctrl, score
        except Exception:
            continue
    if not best or best_score < 0.45:
        raise ToolError(f"No UI control matching '{name}' found in '{win.window_text()}'")
    return best


@tool(
    name="ui_inspect",
    description="Inspect interactive UI controls (buttons, inputs, menus) in the active or named app window.",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "window_title": {"type": "string", "description": "Optional window title; defaults to active window."},
            "max_controls": {"type": "integer", "minimum": 5, "maximum": 100, "default": 40},
        },
    },
)
def ui_inspect(ctx, window_title: str | None = None, max_controls: int = 40) -> dict:
    win = _connect_uia_window(window_title)
    controls = []
    for ctrl in win.descendants():
        try:
            label = (ctrl.window_text() or "").strip()
            auto_id = (getattr(ctrl.element_info, "automation_id", "") or "").strip()
            ctype = ctrl.friendly_class_name() or ""
            if not label and not auto_id:
                continue
            controls.append({"type": ctype, "name": label[:120], "id": auto_id[:80]})
            if len(controls) >= max_controls:
                break
        except Exception:
            continue
    return {"window": win.window_text(), "count": len(controls), "controls": controls}


@tool(
    name="ui_click",
    description="Click a named button, tab, or menu control inside a desktop app window via UI automation.",
    risk=RISK_MEDIUM,
    parameters={
        "type": "object",
        "properties": {
            "control_name": {"type": "string", "maxLength": 120},
            "window_title": {"type": "string", "maxLength": 200},
            "control_type": {"type": "string", "description": "Optional filter like Button, MenuItem, Edit"},
        },
        "required": ["control_name"],
    },
)
def ui_click(ctx, control_name: str, window_title: str | None = None, control_type: str | None = None) -> dict:
    win = _connect_uia_window(window_title)
    ctrl = _find_uia_control(win, control_name, control_type=control_type)
    try:
        ctrl.click_input()
    except Exception:
        ctrl.invoke()
    return {"window": win.window_text(), "clicked": ctrl.window_text() or control_name, "type": ctrl.friendly_class_name()}


@tool(
    name="ui_type",
    description="Type or set text in a named input box inside a desktop app window via UI automation.",
    risk=RISK_MEDIUM,
    parameters={
        "type": "object",
        "properties": {
            "control_name": {"type": "string", "maxLength": 120},
            "text": {"type": "string", "maxLength": 2000},
            "window_title": {"type": "string", "maxLength": 200},
            "press_enter": {"type": "boolean", "default": False},
        },
        "required": ["control_name", "text"],
    },
)
def ui_type(ctx, control_name: str, text: str, window_title: str | None = None, press_enter: bool = False) -> dict:
    win = _connect_uia_window(window_title)
    ctrl = _find_uia_control(win, control_name)
    ctrl.set_focus()
    try:
        ctrl.set_edit_text(text)
    except Exception:
        import pyautogui
        import pyperclip

        pyperclip.copy(text)
        pyautogui.hotkey("ctrl", "v")
    if press_enter:
        import pyautogui

        pyautogui.press("enter")
    return {"window": win.window_text(), "control": ctrl.window_text() or control_name, "chars": len(text)}

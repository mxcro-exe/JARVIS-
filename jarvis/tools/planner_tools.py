"""Planner and screen verification tools for multi-step execution."""
from __future__ import annotations

import logging
from typing import Any

from .registry import RISK_MEDIUM, RISK_SAFE, ToolError, tool

logger = logging.getLogger("jarvis.tools.planner")


@tool(
    name="verify_screen_state",
    description="Inspect the current screen state: active window, visible window titles, and optional screenshot + OCR text.",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "with_screenshot": {"type": "boolean", "default": False},
            "with_ocr": {"type": "boolean", "default": False},
        },
    },
)
def verify_screen_state(ctx, with_screenshot: bool = False, with_ocr: bool = False) -> dict:
    windows: list[str] = []
    active = ""
    try:
        import pygetwindow as gw

        active_win = gw.getActiveWindow()
        active = (active_win.title or "").strip() if active_win else ""
        windows = [(w.title or "").strip() for w in gw.getAllWindows() if (w.title or "").strip()][:30]
    except Exception as exc:
        logger.debug("Window capture skipped: %s", exc)

    payload: dict[str, Any] = {"active_window": active, "visible_windows": windows}

    if with_screenshot or with_ocr:
        from .system_tools import take_screenshot

        shot = take_screenshot(ctx)
        payload["screenshot"] = shot["path"]
        if with_ocr:
            try:
                from rapidocr_onnxruntime import RapidOCR

                engine = RapidOCR()
                result, _ = engine(shot["path"])
                lines = [item[1] for item in (result or []) if len(item) >= 2]
                payload["ocr_text"] = "\n".join(lines)[:4000]
            except Exception as exc:
                payload["ocr_error"] = str(exc)
    return payload


@tool(
    name="run_plan",
    description="Execute a multi-step plan sequentially, verifying each step before continuing. "
    "Each step is {'tool': '<name>', 'args': {...}, 'verify': {'window_open'|'file_exists'|'wait_seconds': ...}}.",
    risk=RISK_MEDIUM,
    parameters={
        "type": "object",
        "properties": {
            "steps": {
                "type": "array",
                "minItems": 1,
                "maxItems": 15,
                "items": {"type": "object"},
            },
            "stop_on_failure": {"type": "boolean", "default": True},
        },
        "required": ["steps"],
    },
    aliases=["do_in_steps", "execute_plan"],
)
def run_plan(ctx, steps: list[dict], stop_on_failure: bool = True) -> dict:
    registry = getattr(ctx, "extras", {}).get("registry")
    if registry is None:
        raise ToolError("Tool registry unavailable in ToolContext")
    from ..brain.planner import StepPlanner

    planner = StepPlanner(registry, ctx)
    report = planner.run(steps, stop_on_failure=stop_on_failure)
    return report.to_dict()

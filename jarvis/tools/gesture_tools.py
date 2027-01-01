"""Hand-gesture mouse control tools exposed to the LLM."""
from __future__ import annotations

from .registry import RISK_SAFE, tool


def _get_controller(ctx):
    ctrl = getattr(ctx, "extras", {}).get("gesture")
    if ctrl is None:
        from .gesture_controller import GestureController

        ctrl = GestureController(ctx.config, bus=ctx.bus)
        ctx.extras["gesture"] = ctrl
    return ctrl


@tool(
    name="gesture_mode_on",
    description="Turn on webcam hand-gesture mouse control (index finger move, pinch click/drag, two-finger scroll, fist pause, palm resume).",
    risk=RISK_SAFE,
    parameters={"type": "object", "properties": {"show_preview": {"type": "boolean", "default": False}}},
    aliases=["start_gestures", "enable_gesture_mode"],
)
def gesture_mode_on(ctx, show_preview: bool = False) -> dict:
    return _get_controller(ctx).start(show_preview=show_preview)


@tool(
    name="gesture_mode_off",
    description="Turn off webcam hand-gesture mouse control and release the camera.",
    risk=RISK_SAFE,
    aliases=["stop_gestures", "disable_gesture_mode"],
)
def gesture_mode_off(ctx) -> dict:
    return _get_controller(ctx).stop()


@tool(name="gesture_status", description="Get hand-gesture controller status and calibration settings.", risk=RISK_SAFE)
def gesture_status(ctx) -> dict:
    return _get_controller(ctx).status()


@tool(
    name="gesture_calibrate",
    description="Adjust hand-gesture cursor sensitivity, smoothing, or active webcam region.",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "sensitivity": {"type": "number", "minimum": 0.3, "maximum": 3.0},
            "smoothing": {"type": "number", "minimum": 0.05, "maximum": 0.9},
            "active_region": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
        },
    },
)
def gesture_calibrate(
    ctx,
    sensitivity: float | None = None,
    smoothing: float | None = None,
    active_region: list[float] | None = None,
) -> dict:
    return _get_controller(ctx).update_calibration(
        sensitivity=sensitivity, smoothing=smoothing, active_region=active_region
    )

"""General information tools."""
from __future__ import annotations

import datetime as _dt

from .registry import RISK_SAFE, tool


@tool(
    name="get_time",
    description="Get the current local date and time, weekday, and timezone.",
    risk=RISK_SAFE,
    aliases=["current_time", "date_time"],
)
def get_time(ctx) -> dict:
    now = _dt.datetime.now().astimezone()
    return {
        "datetime": now.strftime("%Y-%m-%d %H:%M:%S"),
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M"),
        "weekday": now.strftime("%A"),
        "timezone": str(now.tzinfo),
        "timestamp": int(now.timestamp()),
    }

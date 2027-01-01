"""Execution context handed to every tool: config, storage, permissions, memory."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolContext:
    config: Any
    db: Any
    actionlog: Any
    permissions: Any
    memory: Any
    bus: Any = None
    source: str = "unknown"
    extras: dict = field(default_factory=dict)

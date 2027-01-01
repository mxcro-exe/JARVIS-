"""Memory tools backed by the SQLite memory store."""
from __future__ import annotations

from .registry import RISK_MEDIUM, RISK_SAFE, tool


@tool(
    name="remember_fact",
    description="Remember something important about the user (name, preferences, routines, plans). "
    "Use this whenever the user shares facts worth remembering for later.",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "fact": {"type": "string", "maxLength": 1000},
            "kind": {"type": "string", "enum": ["fact", "preference", "routine", "note"], "default": "fact"},
        },
        "required": ["fact"],
    },
    aliases=["remember", "save_fact"],
)
def remember_fact(ctx, fact: str, kind: str = "fact") -> dict:
    entry = ctx.memory.add(kind=kind, text=fact)
    return {"remembered": entry["text"], "id": entry["id"], "kind": kind}


@tool(
    name="list_memories",
    description="Show what JARVIS remembers about the user.",
    risk=RISK_SAFE,
    parameters={"type": "object", "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50}}},
    aliases=["memories", "what_do_you_remember"],
)
def list_memories(ctx, limit: int = 50) -> dict:
    entries = ctx.memory.list(limit=limit)
    return {"count": len(entries), "memories": entries}


@tool(
    name="forget_memory",
    description="Delete a stored memory by its id. Use list_memories to find ids.",
    risk=RISK_MEDIUM,
    parameters={"type": "object", "properties": {"memory_id": {"type": "integer", "minimum": 1}},
               "required": ["memory_id"]},
)
def forget_memory(ctx, memory_id: int) -> dict:
    if not ctx.memory.remove(memory_id):
        raise ValueError(f"No memory with id {memory_id}")
    return {"forgotten_id": memory_id}

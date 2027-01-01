"""Macro management and settings export/import tools."""
from __future__ import annotations

import json

from .registry import RISK_MEDIUM, RISK_SAFE, ToolError, tool


def _get_macros(ctx):
    mgr = getattr(ctx, "extras", {}).get("macros")
    if mgr is None:
        from ..core.macros import MacroManager

        mgr = MacroManager(ctx.db, registry=getattr(ctx, "extras", {}).get("registry"), context=ctx)
        ctx.extras["macros"] = mgr
    return mgr


@tool(
    name="create_macro",
    description="Create or update a custom voice/text macro ('when I say trigger_phrase, run steps').",
    risk=RISK_MEDIUM,
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "maxLength": 100},
            "trigger_phrase": {"type": "string", "maxLength": 200},
            "steps": {"type": "array", "minItems": 1, "items": {"type": "object"}},
            "target": {"type": "string", "enum": ["pc", "phone", "mixed"], "default": "pc"},
        },
        "required": ["name", "trigger_phrase", "steps"],
    },
)
def create_macro(ctx, name: str, trigger_phrase: str, steps: list[dict], target: str = "pc") -> dict:
    return _get_macros(ctx).save(name=name, trigger_phrase=trigger_phrase, steps=steps, target=target)


@tool(name="list_macros", description="List saved custom macros.", risk=RISK_SAFE)
def list_macros(ctx) -> dict:
    items = _get_macros(ctx).list()
    return {"count": len(items), "macros": items}


@tool(
    name="run_macro",
    description="Run a saved custom macro by name or trigger phrase.",
    risk=RISK_MEDIUM,
    parameters={"type": "object", "properties": {"name": {"type": "string", "maxLength": 150}}, "required": ["name"]},
)
def run_macro(ctx, name: str) -> dict:
    try:
        return _get_macros(ctx).run(name)
    except ValueError as exc:
        raise ToolError(str(exc))


@tool(
    name="delete_macro",
    description="Delete a saved macro by name.",
    risk=RISK_MEDIUM,
    parameters={"type": "object", "properties": {"name": {"type": "string", "maxLength": 100}}, "required": ["name"]},
)
def delete_macro(ctx, name: str) -> dict:
    if not _get_macros(ctx).delete(name):
        raise ToolError(f"Macro '{name}' not found")
    return {"deleted": name}


@tool(
    name="export_jarvis_config",
    description="Export all JARVIS settings, macros, and memories to a JSON file.",
    risk=RISK_SAFE,
    parameters={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
)
def export_jarvis_config(ctx, path: str) -> dict:
    target = ctx.config.expand(path)
    bundle = _get_macros(ctx).export_bundle(ctx.config, ctx.memory)
    with open(target, "w", encoding="utf-8") as fh:
        json.dump(bundle, fh, indent=2, ensure_ascii=False)
    return {"exported": target, "macros": len(bundle["macros"]), "memories": len(bundle["memories"])}


@tool(
    name="import_jarvis_config",
    description="Import JARVIS settings, macros, and memories from a JSON bundle.",
    risk=RISK_MEDIUM,
    parameters={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
)
def import_jarvis_config(ctx, path: str) -> dict:
    target = ctx.config.expand(path)
    with open(target, "r", encoding="utf-8") as fh:
        bundle = json.load(fh)
    counts = _get_macros(ctx).import_bundle(bundle, ctx.config, ctx.memory)
    return {"imported": target, **counts}

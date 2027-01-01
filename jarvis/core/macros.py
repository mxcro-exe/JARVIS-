"""Custom multi-step voice/text macros and settings import/export."""
from __future__ import annotations

import json
import logging
from typing import Any

from .db import utc_now

logger = logging.getLogger("jarvis.core.macros")


class MacroManager:
    """Stores, matches, and executes multi-step user macros ('when I say X, do Y')."""

    def __init__(self, db, registry=None, context=None) -> None:
        self.db = db
        self.registry = registry
        self.context = context

    def save(self, name: str, trigger_phrase: str, steps: list[dict[str, Any]], target: str = "pc") -> dict[str, Any]:
        clean_name = name.strip()
        clean_trigger = trigger_phrase.strip().lower()
        steps_json = json.dumps(steps, ensure_ascii=False)
        existing = self.db.query_one("SELECT id FROM macros WHERE name = ?", (clean_name,))
        if existing:
            self.db.execute(
                "UPDATE macros SET trigger_phrase = ?, steps_json = ?, target = ?, enabled = 1 WHERE id = ?",
                (clean_trigger, steps_json, target, existing["id"]),
            )
            macro_id = existing["id"]
        else:
            cur = self.db.execute(
                "INSERT INTO macros (ts, name, trigger_phrase, steps_json, enabled, target) VALUES (?, ?, ?, ?, 1, ?)",
                (utc_now(), clean_name, clean_trigger, steps_json, target),
            )
            macro_id = int(cur.lastrowid)
        return {"id": macro_id, "name": clean_name, "trigger_phrase": clean_trigger, "steps": steps, "target": target}

    def list(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM macros ORDER BY id ASC")
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "trigger_phrase": r["trigger_phrase"],
                "steps": json.loads(r["steps_json"] or "[]"),
                "enabled": bool(r["enabled"]),
                "target": r["target"],
            }
            for r in rows
        ]

    def get_by_name_or_trigger(self, query: str) -> dict[str, Any] | None:
        q = (query or "").strip().lower()
        for macro in self.list():
            if not macro["enabled"]:
                continue
            if macro["name"].lower() == q or macro["trigger_phrase"] == q or (macro["trigger_phrase"] and macro["trigger_phrase"] in q):
                return macro
        return None

    def delete(self, name: str) -> bool:
        cur = self.db.execute("DELETE FROM macros WHERE LOWER(name) = LOWER(?)", (name.strip(),))
        return cur.rowcount > 0

    def run(self, name_or_trigger: str) -> dict[str, Any]:
        macro = self.get_by_name_or_trigger(name_or_trigger)
        if not macro:
            raise ValueError(f"Macro '{name_or_trigger}' not found")
        if self.registry is None or self.context is None:
            raise RuntimeError("Registry/context unavailable for macro execution")
        from ..brain.planner import StepPlanner

        planner = StepPlanner(self.registry, self.context)
        report = planner.run(macro["steps"], stop_on_failure=True)
        out = report.to_dict()
        out["macro"] = macro["name"]
        return out

    def export_bundle(self, config, memory) -> dict[str, Any]:
        return {
            "version": 1,
            "config": config.as_dict(),
            "macros": self.list(),
            "memories": memory.list(limit=500),
        }

    def import_bundle(self, bundle: dict[str, Any], config, memory) -> dict[str, int]:
        from .config import deep_merge

        if isinstance(bundle.get("config"), dict):
            config._data = deep_merge(config._data, bundle["config"])
        imported_macros = 0
        for m in bundle.get("macros") or []:
            if m.get("name") and isinstance(m.get("steps"), list):
                self.save(m["name"], m.get("trigger_phrase", m["name"]), m["steps"], target=m.get("target", "pc"))
                imported_macros += 1
        imported_memories = 0
        existing = {e["text"] for e in memory.list(limit=500)}
        for mem in bundle.get("memories") or []:
            text = (mem.get("text") or "").strip()
            if text and text not in existing:
                memory.add(text, kind=mem.get("kind", "fact"))
                existing.add(text)
                imported_memories += 1
        return {"macros": imported_macros, "memories": imported_memories}

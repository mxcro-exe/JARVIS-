"""Action log: every tool execution is recorded, with undo support for file ops."""
from __future__ import annotations

import json
import logging
import os
import shutil
from dataclasses import dataclass
from typing import Any

from .db import utc_now


@dataclass
class ActionRecord:
    id: int
    ts: str
    tool: str
    status: str
    risk: str | None
    approval: str | None
    args: dict
    result: Any = None
    undo: dict | None = None
    error: str | None = None
    duration_ms: int | None = None
    source: str | None = None

    def one_line(self) -> str:
        status = self.status.upper()
        if self.status == "ok":
            summary = self._summarize(self.result)
            return f"#{self.id} {self.ts[11:19]} {status:7} {self.risk or '-':9} {self.tool} {summary}"
        detail = self.error or self._summarize(self.result)
        return f"#{self.id} {self.ts[11:19]} {status:7} {self.risk or '-':9} {self.tool} {detail}"

    @staticmethod
    def _summarize(payload: Any) -> str:
        if payload is None:
            return ""
        try:
            text = json.dumps(payload, ensure_ascii=False)
        except (TypeError, ValueError):
            text = str(payload)
        return text if len(text) <= 140 else text[:137] + "..."


class ActionLog:
    def __init__(self, db, bus=None, logger: logging.Logger | None = None) -> None:
        self.db = db
        self.bus = bus
        self.logger = logger or logging.getLogger("jarvis.actionlog")

    def record(
        self,
        tool: str,
        args: dict,
        status: str,
        risk: str | None = None,
        approval: str | None = None,
        result: Any = None,
        undo: dict | None = None,
        error: str | None = None,
        duration_ms: int | None = None,
        source: str | None = None,
    ) -> int:
        cur = self.db.execute(
            """
            INSERT INTO actions (ts, tool, args, result, status, risk, approval, undo, error, duration_ms, source)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                utc_now(),
                tool,
                json.dumps(args, ensure_ascii=False),
                json.dumps(result, ensure_ascii=False) if result is not None else None,
                status,
                risk,
                approval,
                json.dumps(undo, ensure_ascii=False) if undo else None,
                error,
                duration_ms,
                source,
            ),
        )
        action_id = int(cur.lastrowid)
        if self.bus:
            self.bus.emit(
                "action.recorded",
                {"id": action_id, "tool": tool, "status": status, "risk": risk, "approval": approval},
            )
        return action_id

    def recent(self, limit: int = 50) -> list[ActionRecord]:
        rows = self.db.query("SELECT * FROM actions ORDER BY id DESC LIMIT ?", (limit,))
        return [self._to_record(row) for row in rows]

    def get(self, action_id: int) -> ActionRecord | None:
        row = self.db.query_one("SELECT * FROM actions WHERE id = ?", (action_id,))
        return self._to_record(row) if row else None

    def latest_undoable(self) -> ActionRecord | None:
        undoable_types = ("move", "copy", "rename", "delete", "restore_backup")
        rows = self.db.query(
            "SELECT * FROM actions WHERE status = 'ok' AND undo IS NOT NULL ORDER BY id DESC LIMIT 20"
        )
        for row in rows:
            record = self._to_record(row)
            if record.undo and record.undo.get("type") in undoable_types:
                already = self.db.query_one(
                    "SELECT 1 FROM actions WHERE tool = 'undo_last_action' AND args LIKE ?",
                    (f'%"action_id": {record.id}%',),
                )
                if not already:
                    return record
        return None

    def undo(self, action_id: int | None = None) -> dict[str, Any]:
        record = self.get(action_id) if action_id else self.latest_undoable()
        if not record:
            return {"ok": False, "error": "No undoable action found"}
        if not record.undo or record.undo.get("type") not in ("move", "copy", "rename", "delete", "restore_backup"):
            return {"ok": False, "error": f"Action #{record.id} ({record.tool}) cannot be undone"}
        undo = record.undo
        try:
            if undo["type"] == "move":
                if not os.path.exists(undo["to"]):
                    return {"ok": False, "error": f"'{undo['to']}' no longer exists"}
                if os.path.exists(undo["from"]):
                    return {"ok": False, "error": f"'{undo['from']}' already exists"}
                os.makedirs(os.path.dirname(undo["from"]) or ".", exist_ok=True)
                shutil.move(undo["to"], undo["from"])
                detail = f"Moved '{undo['to']}' back to '{undo['from']}'"
            elif undo["type"] == "rename":
                if not os.path.exists(undo["to"]):
                    return {"ok": False, "error": f"'{undo['to']}' no longer exists"}
                if os.path.exists(undo["from"]):
                    return {"ok": False, "error": f"'{undo['from']}' already exists"}
                os.rename(undo["to"], undo["from"])
                detail = f"Renamed '{undo['to']}' back to '{undo['from']}'"
            elif undo["type"] == "delete":
                if not os.path.exists(undo["path"]):
                    return {"ok": False, "error": f"'{undo['path']}' no longer exists"}
                os.remove(undo["path"])
                detail = f"Removed '{undo['path']}'"
            elif undo["type"] == "restore_backup":
                if not undo.get("backup") or not os.path.exists(undo["backup"]):
                    return {"ok": False, "error": f"Backup '{undo.get('backup')}' not found"}
                shutil.copy2(undo["backup"], undo["path"])
                detail = f"Restored '{undo['path']}' from {undo['backup']}"
            else:
                if not os.path.exists(undo["to"]):
                    return {"ok": False, "error": f"Copy '{undo['to']}' no longer exists"}
                if os.path.isdir(undo["to"]):
                    shutil.rmtree(undo["to"])
                else:
                    os.remove(undo["to"])
                detail = f"Removed copy '{undo['to']}'"
        except OSError as exc:
            self.logger.exception("Undo failed")
            return {"ok": False, "error": f"Undo failed: {exc}"}

        self.record(
            tool="undo_last_action",
            args={"action_id": record.id},
            status="ok",
            risk="safe",
            approval="auto-safe",
            result={"detail": detail},
            source="undo",
        )
        return {"ok": True, "undone_action_id": record.id, "detail": detail}

    @staticmethod
    def _to_record(row: dict) -> ActionRecord:
        def loads(value):
            if not value:
                return None
            try:
                return json.loads(value)
            except (TypeError, ValueError):
                return None

        return ActionRecord(
            id=row["id"],
            ts=row["ts"],
            tool=row["tool"],
            status=row["status"],
            risk=row["risk"],
            approval=row["approval"],
            args=loads(row["args"]) or {},
            result=loads(row["result"]),
            undo=loads(row["undo"]),
            error=row["error"],
            duration_ms=row["duration_ms"],
            source=row["source"],
        )

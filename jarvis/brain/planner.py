"""Multi-step plan execution and verification ("Do it in steps" mode)."""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("jarvis.brain.planner")


@dataclass
class StepOutcome:
    step_index: int
    tool: str
    args: dict[str, Any]
    ok: bool
    verified: bool
    result: Any = None
    error: str | None = None
    verification_detail: str = ""


@dataclass
class PlanReport:
    ok: bool
    completed_steps: int
    total_steps: int
    steps: list[StepOutcome] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "completed_steps": self.completed_steps,
            "total_steps": self.total_steps,
            "steps": [
                {
                    "step": s.step_index,
                    "tool": s.tool,
                    "ok": s.ok,
                    "verified": s.verified,
                    "result": s.result,
                    "error": s.error,
                    "verification": s.verification_detail,
                }
                for s in self.steps
            ],
        }


class StepPlanner:
    """Executes ordered tool steps with safety enforcement and post-step verification."""

    def __init__(self, registry, context) -> None:
        self.registry = registry
        self.context = context

    def verify(self, check: dict[str, Any] | None) -> tuple[bool, str]:
        if not check:
            return True, "no explicit verification requested"
        delay = float(check.get("wait_seconds", 0.0) or 0.0)
        if delay > 0:
            time.sleep(min(delay, 5.0))

        if "file_exists" in check:
            path = self.context.config.expand(str(check["file_exists"]))
            ok = os.path.exists(path)
            return ok, f"file {'exists' if ok else 'missing'}: {path}"

        if "window_open" in check:
            needle = str(check["window_open"]).strip().lower()
            try:
                import pygetwindow as gw

                titles = [(w.title or "") for w in gw.getAllWindows() if (w.title or "").strip()]
                matched = [t for t in titles if needle in t.lower()]
                return bool(matched), f"matching windows: {matched[:3]}"
            except Exception as exc:
                return False, f"window check failed: {exc}"

        if "clipboard_contains" in check:
            needle = str(check["clipboard_contains"])
            try:
                import pyperclip

                text = pyperclip.paste() or ""
                ok = needle in text
                return ok, "clipboard matched" if ok else "clipboard did not contain expected text"
            except Exception as exc:
                return False, f"clipboard check failed: {exc}"

        if "android_contains" in check:
            needle = str(check["android_contains"]).strip().lower()
            outcome = self.registry.execute("android_read_screen", {}, self.context)
            if not outcome.ok:
                return False, outcome.error or "android_read_screen failed"
            res = outcome.result or {}
            blob_parts = [str(res.get("text") or "")]
            for el in res.get("elements") or []:
                blob_parts.append(str(el.get("label") or el.get("text") or el.get("desc") or ""))
            ok = needle in "\n".join(blob_parts).lower()
            return ok, f"android screen {'matched' if ok else 'missing'} '{needle}'"

        if "tool" in check:
            tool_name = str(check["tool"])
            tool_args = dict(check.get("args") or {})
            outcome = self.registry.execute(tool_name, tool_args, self.context)
            return outcome.ok, outcome.error or "verification tool passed"

        return True, "unknown check ignored"

    def run(self, steps: list[dict[str, Any]], stop_on_failure: bool = True) -> PlanReport:
        outcomes: list[StepOutcome] = []
        all_ok = True
        for idx, raw_step in enumerate(steps, start=1):
            tool_name = str(raw_step.get("tool") or "").strip()
            args = dict(raw_step.get("args") or {})
            verify_cfg = raw_step.get("verify")
            if not tool_name:
                outcomes.append(StepOutcome(idx, "", args, False, False, error="Step missing 'tool' name"))
                all_ok = False
                if stop_on_failure:
                    break
                continue

            outcome = self.registry.execute(tool_name, args, self.context)
            if not outcome.ok:
                outcomes.append(
                    StepOutcome(idx, tool_name, args, False, False, error=outcome.error)
                )
                all_ok = False
                if stop_on_failure:
                    break
                continue

            verified, detail = self.verify(verify_cfg)
            outcomes.append(
                StepOutcome(
                    step_index=idx,
                    tool=tool_name,
                    args=args,
                    ok=outcome.ok and verified,
                    verified=verified,
                    result=outcome.result,
                    error=None if verified else f"Verification failed: {detail}",
                    verification_detail=detail,
                )
            )
            if not verified:
                all_ok = False
                if stop_on_failure:
                    break

        return PlanReport(
            ok=all_ok,
            completed_steps=sum(1 for o in outcomes if o.ok),
            total_steps=len(steps),
            steps=outcomes,
        )

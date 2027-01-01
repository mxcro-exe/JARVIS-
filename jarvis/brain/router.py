"""Smart query router: chooses fast 4B model, online search hint, or deep-think 8B."""
from __future__ import annotations

import re
from dataclasses import dataclass

_FRESH_PATTERNS = re.compile(
    r"\b(weather|forecast|temperature|rain|news|latest|today|indiraiku|innaiku|live|score|price|"
    r"stock|bitcoin|who won|current|exchange rate|search|google|wiki|trending)\b",
    re.I,
)
_COMPLEX_PATTERNS = re.compile(
    r"\b(deep think|think deeply|analyze|analyse|architecture|explain in detail|compare|"
    r"write a script|refactor|debug|plan step by step|pros and cons|summarize this long)\b",
    re.I,
)


@dataclass
class RouteDecision:
    route: str          # command | web | complex
    model: str
    think: bool
    needs_web: bool
    offline_notice: str = ""


class QueryRouter:
    """Routes requests between fast 4B commands, online search, and complex 8B reasoning."""

    def __init__(self, config, available_models_fn=None) -> None:
        self.config = config
        self._available_models_fn = available_models_fn

    def _has_model(self, model_name: str) -> bool:
        if not self._available_models_fn:
            return False
        try:
            models = self._available_models_fn() or []
            return any(m == model_name or m.startswith(model_name + ":") for m in models)
        except Exception:
            return False

    def _pick_installed(self, preferred: str, *fallbacks: str) -> str:
        if not self._available_models_fn:
            return preferred
        try:
            models = self._available_models_fn() or []
        except Exception:
            return preferred
        if not models:
            return preferred
        for cand in (preferred, *fallbacks):
            if cand and any(m == cand or m.startswith(cand + ":") for m in models):
                return cand
        return preferred

    def route(
        self,
        user_text: str,
        online: bool = True,
        explicit_think: bool | None = None,
        cloud_model: str | None = None,
    ) -> RouteDecision:
        if cloud_model:
            return RouteDecision(
                route="cloud",
                model=cloud_model,
                think=False,
                needs_web=bool(_FRESH_PATTERNS.search((user_text or "").strip())),
                offline_notice="",
            )
        raw_base = str(self.config.get("brain.model", "qwen2.5:1.5b"))
        base_model = self._pick_installed(raw_base, "qwen3:4b", "qwen2.5:3b", "qwen2.5:1.5b")
        complex_model = str(self.config.get("brain.model_complex", "qwen3:8b"))
        default_think = bool(self.config.get("brain.think", False))
        text = (user_text or "").strip()

        if _FRESH_PATTERNS.search(text):
            notice = "" if online else "Internet is offline: do NOT invent live weather/news/prices; tell the user clearly."
            return RouteDecision(
                route="web",
                model=base_model,
                think=explicit_think if explicit_think is not None else False,
                needs_web=True,
                offline_notice=notice,
            )

        if _COMPLEX_PATTERNS.search(text) or len(text) > 260:
            use_model = complex_model if self._has_model(complex_model) else self._pick_installed("qwen3:4b", base_model)
            return RouteDecision(
                route="complex",
                model=use_model,
                think=True if explicit_think is None else explicit_think,
                needs_web=False,
            )

        return RouteDecision(
            route="command",
            model=base_model,
            think=default_think if explicit_think is None else explicit_think,
            needs_web=False,
        )

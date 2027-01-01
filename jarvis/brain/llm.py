"""LLM clients: Ollama (Qwen3 function calling) and a built-in offline mock.

The mock lets the whole pipeline - tool calling, permissions, action log, CLI -
run and be tested without Ollama installed. It pattern-matches a command list
into tool calls, which is also what the evaluation harness uses as a baseline.
"""
from __future__ import annotations

import inspect
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Iterator

logger = logging.getLogger("jarvis.brain.llm")


@dataclass
class ChatResult:
    content: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_duration_ms: int = 0


class LLMError(RuntimeError):
    pass


def _normalize_tool_calls(raw_calls: list[dict]) -> list[dict]:
    calls = []
    for call in raw_calls or []:
        function = call.get("function") or {}
        arguments = function.get("arguments")
        if isinstance(arguments, str):
            import json

            try:
                arguments = json.loads(arguments)
            except (TypeError, ValueError):
                arguments = {"_raw": arguments}
        calls.append({"name": function.get("name", ""), "arguments": arguments if isinstance(arguments, dict) else {}})
    return [c for c in calls if c["name"]]


def _strip_thinking(text: str) -> str:
    """Remove Qwen3 <think>...</think> or orphan preamble...</think> reasoning blocks."""
    if not text:
        return ""
    cleaned = re.sub(r"<think>.*?</think>\s*", "", text, flags=re.DOTALL | re.IGNORECASE)
    if "</think>" in cleaned.lower():
        # Ollama's Qwen3 chat template often begins generation inside <think>, omitting the opening tag
        idx = cleaned.lower().rfind("</think>")
        cleaned = cleaned[idx + len("</think>"):].lstrip()
    cleaned = re.sub(r"<think>.*$", "", cleaned, flags=re.DOTALL | re.IGNORECASE)
    return cleaned.strip()


class OllamaLLM:
    """Thin wrapper around the `ollama` package with native tool calling."""

    def __init__(self, model: str, temperature: float = 0.2, top_p: float = 0.9,
                 num_ctx: int = 4096, max_output_tokens: int = 512,
                 keep_alive: str = "30m", think: bool = False,
                 request_timeout: int = 180) -> None:
        self.model = model
        self.temperature = temperature
        self.top_p = top_p
        self.num_ctx = num_ctx
        self.max_output_tokens = max_output_tokens
        self.keep_alive = keep_alive
        self.think = think
        self.request_timeout = request_timeout
        try:
            import ollama
        except ImportError as exc:
            raise LLMError(
                "The 'ollama' package is not installed. Run: pip install ollama"
            ) from exc
        self._client = ollama
        self._supports_think = "think" in inspect.signature(ollama.chat).parameters

    def is_available(self) -> bool:
        try:
            self._client.list()
            return True
        except Exception:
            return False

    def list_models(self) -> list[str]:
        try:
            resp = self._client.list()
            models = resp.get("models") if isinstance(resp, dict) else getattr(resp, "models", [])
            out = []
            for m in models or []:
                name = m.get("model") or m.get("name") if isinstance(m, dict) else getattr(m, "model", getattr(m, "name", ""))
                if name:
                    out.append(str(name))
            return out
        except Exception:
            return []

    def _base_kwargs(self, tools: list[dict] | None, think: bool | None) -> dict:
        predict_cap = int(self.max_output_tokens or 1024)
        kwargs: dict[str, Any] = {
            "model": self.model,
            "options": {
                "temperature": self.temperature,
                "top_p": self.top_p,
                "num_ctx": self.num_ctx,
                "num_predict": predict_cap,
                "repeat_penalty": 1.1,
            },
            "keep_alive": self.keep_alive,
        }
        if tools:
            kwargs["tools"] = tools
        if think is not None and self._supports_think:
            kwargs["think"] = think
        return kwargs

    @staticmethod
    def _build_result(response: Any) -> ChatResult:
        message = response.get("message") or {}
        raw_content = message.get("content") or ""
        calls = _normalize_tool_calls(message.get("tool_calls") or [])
        cleaned = _strip_thinking(raw_content)
        model_name = str(response.get("model") or "")
        if (
            "qwen3" in model_name.lower()
            and not calls
            and response.get("done_reason") == "length"
            and "</think>" not in raw_content.lower()
        ):
            cleaned = "Sorry boss, my reasoning got cut off before answering — try asking again simply."
        return ChatResult(
            content=cleaned,
            tool_calls=calls,
            model=model_name,
            prompt_tokens=response.get("prompt_eval_count") or 0,
            completion_tokens=response.get("eval_count") or 0,
            total_duration_ms=int((response.get("total_duration") or 0) / 1e6),
        )

    def chat(self, messages: list[dict], tools: list[dict] | None = None, think: bool | None = None) -> ChatResult:
        kwargs = self._base_kwargs(tools, think)
        try:
            response = self._client.chat(messages=messages, **kwargs)
        except Exception as exc:
            raise LLMError(f"Ollama request failed: {exc}") from exc
        return self._build_result(response)

    def stream_chat(self, messages: list[dict], tools: list[dict] | None = None,
                    think: bool | None = None) -> Iterator[dict]:
        kwargs = self._base_kwargs(tools, think)
        is_qwen3 = "qwen3" in (self.model or "").lower()
        raw_parts: list[str] = []
        hold_buf = ""
        think_cleared = not is_qwen3
        in_think_tag = False
        final: Any = None
        try:
            for chunk in self._client.chat(messages=messages, stream=True, **kwargs):
                final = chunk
                message = chunk.get("message") or {}
                delta = message.get("content")
                if delta:
                    raw_parts.append(delta)
                    if not think_cleared:
                        hold_buf += delta
                        if "</think>" in hold_buf.lower():
                            after = _strip_thinking(hold_buf)
                            hold_buf = ""
                            think_cleared = True
                            if after:
                                yield {"type": "delta", "content": after}
                    else:
                        if "<think>" in delta.lower() or in_think_tag:
                            hold_buf += delta
                            in_think_tag = True
                            if "</think>" in hold_buf.lower():
                                after = _strip_thinking(hold_buf)
                                hold_buf = ""
                                in_think_tag = False
                                if after:
                                    yield {"type": "delta", "content": after}
                        else:
                            yield {"type": "delta", "content": delta}
                if chunk.get("done"):
                    break
        except Exception as exc:
            raise LLMError(f"Ollama stream failed: {exc}") from exc
        if final is None:
            raise LLMError("Ollama returned an empty stream")
        joined_raw = "".join(raw_parts)
        result = self._build_result(final)
        truncated_think = (
            is_qwen3
            and not think_cleared
            and not result.tool_calls
            and final.get("done_reason") == "length"
            and "</think>" not in joined_raw.lower()
        )
        if truncated_think:
            fallback = "Sorry boss, my reasoning got cut off before answering — try asking again simply."
            result.content = fallback
            yield {"type": "delta", "content": fallback}
            yield {"type": "done", "result": result, "content_parts": fallback}
            return
        if hold_buf:
            leftover = _strip_thinking(hold_buf)
            if leftover:
                yield {"type": "delta", "content": leftover}
        full_clean = _strip_thinking(joined_raw)
        if full_clean:
            result.content = full_clean
        yield {"type": "done", "result": result, "content_parts": full_clean}


def _tool(call: str, **arguments) -> dict:
    return {"tool_calls": [{"name": call, "arguments": arguments}]}


class MockLLM:
    """Deterministic offline planner used for tests, dry runs, and evals.

    It maps English and Tanglish command patterns to tool calls, mimicking what
    we expect from qwen3:4b tool calling.
    """

    name = "mock-brain"

    def __init__(self) -> None:
        self.model = self.name
        self.think = False
        self.rules: list[tuple[re.Pattern, Any]] = [
            (re.compile(r"\bphone\s+la\s+(.+?)\s+open\s+(?:pannu|panu)\b", re.I),
             lambda m, t: _tool("android_open_app", app_name=m.group(1).strip())),
            (re.compile(r"\bphone\s+la\s+screenshot\b", re.I),
             lambda m, t: _tool("android_screenshot")),
            (re.compile(r"\bphone\s+la\s+wi-?fi\s+(on|off)\s+pannu\b", re.I),
             lambda m, t: _tool("android_setting", setting="wifi", value=m.group(1).lower())),
            (re.compile(r"\bphone\s+la\s+last\s+(\d+)\s+photos\b", re.I),
             lambda m, t: _tool("android_copy_recent_media", count=int(m.group(1)))),
            (re.compile(r"\b(?:open|launch|start)\s+(youtube|google|gmail|facebook|instagram|github)\b", re.I),
             lambda m, t: _tool("open_url", url=f"https://www.{m.group(1).lower()}.com")),
            (re.compile(r"^(?:hey jarvis[,\s]*)?(?:please\s+)?(?:open|visit|go to)\s+([\w.-]+\.[a-z]{2,})\s*$", re.I),
             lambda m, t: _tool("open_url", url=m.group(1).strip())),
            (re.compile(r"^(?:hey jarvis[,\s]*)?(?:please\s+)?(?:open|launch|start|run)\s+(?:the\s+)?(?:app\s+)?(.+?)(?:\s+please)?\s*(?:app)?$", re.I),
             lambda m, t: _tool("open_app", name=m.group(1).strip())),
            (re.compile(r"^([\w .+-]{2,40})\s+open\s+(?:pannu|panu|pannu da|pannuda)$", re.I),
             lambda m, t: _tool("open_app", name=m.group(1).strip())),
            (re.compile(r"\b(?:close|quit|exit|kill)\s+(?:the\s+)?(.+?)\s*(?:app)?$", re.I),
             lambda m, t: _tool("close_app", name=m.group(1).strip())),
            (re.compile(r"\brunning apps\b|\blist apps\b|\bwhat(?:'s| is) running\b", re.I),
             lambda m, t: _tool("list_running_apps")),
            (re.compile(r"\bfocus\s+(?:the\s+)?(.+?)\s*window", re.I),
             lambda m, t: _tool("focus_window", title=m.group(1).strip())),
            (re.compile(r"\bvolume\s*(?:to|=)?\s*(\d{1,3})\b", re.I),
             lambda m, t: _tool("set_volume", level=int(m.group(1)))),
            (re.compile(r"\b(?:volume|sound)\s+(up|increase|higher)\b", re.I),
             lambda m, t: _tool("set_volume", delta=10)),
            (re.compile(r"\b(?:volume|sound)\s+(down|decrease|lower)\b", re.I),
             lambda m, t: _tool("set_volume", delta=-10)),
            (re.compile(r"\b(mute|unmute|silence)\b", re.I),
             lambda m, t: _tool("set_volume", mute="unmute" not in m.group(1).lower())),
            (re.compile(r"\bbrightness\s*(?:to|=)?\s*(\d{1,3})\b", re.I),
             lambda m, t: _tool("set_brightness", level=int(m.group(1)))),
            (re.compile(r"\b(brightness|screen)\s+(?:kammi|lower|down|decrease)\b", re.I),
             lambda m, t: _tool("set_brightness", level=30)),
            (re.compile(r"\b(screenshot|screen\s?shot|capture the screen)\b", re.I),
             lambda m, t: _tool("take_screenshot")),
            (re.compile(r"\b(?:what(?:'s| is)\s+the\s+)?(?:time|date|day)\b|\bippudu\s+time\b|\b(date|dinam)\s+enna\b", re.I),
             lambda m, t: _tool("get_time")),
            (re.compile(r"\b(?:system|pc|computer)\s+(?:status|stats|health|report)\b|\bcpu\b.*\bram\b", re.I),
             lambda m, t: _tool("get_system_status")),
            (re.compile(r"\block\s+(?:the\s+)?(?:screen|pc|computer|laptop)\b", re.I),
             lambda m, t: _tool("lock_screen")),
            (re.compile(r"\b(?:read|open|show)\s+(?:the\s+)?(?:file|contents of)\s+(.+)$", re.I),
             lambda m, t: _tool("read_file", path=m.group(1).strip())),
            (re.compile(r"\blist\s+(?:the\s+)?(?:files|contents)\s+(?:in|of)\s+(.+)$", re.I),
             lambda m, t: _tool("list_folder", path=m.group(1).strip())),
            (re.compile(r"\blist\s+(?:the\s+)?(.+?)\s*(?:folder|directory)$", re.I),
             lambda m, t: _tool("list_folder", path=m.group(1).strip())),
            (re.compile(r"\bsearch\s+(?:for\s+)?(.+?)\s+in\s+(.+)$", re.I),
             lambda m, t: _tool("search_files", pattern=m.group(1).strip(), root=m.group(2).strip())),
            (re.compile(r"\bsearch\s+for\s+(.+)$", re.I),
             lambda m, t: _tool("search_files", pattern=m.group(1).strip())),
            (re.compile(r"^remember\s+(?:that\s+)?(.+)$", re.I),
             lambda m, t: _tool("remember_fact", fact=m.group(1).strip())),
            (re.compile(r"^enakku\s+(?:name\s+)?(.+?)\s+nu\s+remember\s+(?:pannu|panu|seiyu|seiyanum)", re.I),
             lambda m, t: _tool("remember_fact", fact=m.group(1).strip())),
            (re.compile(r"\bfolder contents\s+(?:kaattu|show|sollu)\b", re.I),
             lambda m, t: _tool("list_folder", path=t.split(" contents")[0].strip().removesuffix(" folder").removesuffix(" directory"))),
            (re.compile(r"\bcontents\s+(?:of\s+)?(?:the\s+)?(.+?)\s*(?:folder|directory)\b", re.I),
             lambda m, t: _tool("list_folder", path=m.group(1).strip())),
            (re.compile(r"\b(.+?)\s+file\s+(?:la|lay|lo)\s+(?:enna|yen|edhuvu|yenna)\b", re.I),
             lambda m, t: _tool("read_file", path=m.group(1).strip())),
            (re.compile(r"\bwhat\s+do\s+you\s+(?:remember|know)\b|\bmy memories\b", re.I),
             lambda m, t: _tool("list_memories")),
            (re.compile(r"\b(?:what(?:'s| is) on\s+)?(?:my\s+)?clipboard\b", re.I),
             lambda m, t: _tool("clipboard_read")),
            (re.compile(r"\bopen\s+(?:the\s+)?url\s+(.+)$|^https?://\S+$", re.I),
             lambda m, t: _tool("open_url", url=(m.group(1) or m.group(0)).strip())),
            (re.compile(r"\b(?:play|pause|resume)\s+(?:the\s+)?music\b|\bplay/pause\b", re.I),
             lambda m, t: _tool("media_control", action="play_pause")),
            (re.compile(r"\bnext\s+(?:track|song)\b", re.I),
             lambda m, t: _tool("media_control", action="next")),
            (re.compile(r"\bprevious\s+(?:track|song)\b", re.I),
             lambda m, t: _tool("media_control", action="previous")),
            (re.compile(r"\b(?:weather|forecast)\b.*?\b(?:in|at)\s+([a-zA-Z ]+?)\??$|\b(?:indiraiku|innaiku)\s+([a-zA-Z]+)\s+weather\b", re.I),
             lambda m, t: _tool("get_weather", city=(m.group(1) or m.group(2) or "Chennai").strip())),
            (re.compile(r"\bsearch\s+(?:the\s+)?web\s+(?:for\s+)?(.+)$", re.I),
             lambda m, t: _tool("web_search", query=m.group(1).strip())),
            (re.compile(r"\bgesture\s+mode\s+(?:on|start)\b", re.I),
             lambda m, t: _tool("gesture_mode_on")),
            (re.compile(r"\bgesture\s+mode\s+(?:off|stop)\b", re.I),
             lambda m, t: _tool("gesture_mode_off")),
            (re.compile(r"\b(?:read\s+my\s+screen|ocr\s+screen|screen\s+read)\b", re.I),
             lambda m, t: _tool("ocr_screen")),
            (re.compile(r"\b(?:see|look\s+at|inspect|analyze|analyse)\s+(?:my\s+)?screen\b|\bscreen\s+(?:la\s+enna\s+irukku|paru|paaru)\b", re.I),
             lambda m, t: _tool("inspect_screen")),
            (re.compile(r"\b(?:morning|daily)\s+briefing\b", re.I),
             lambda m, t: _tool("daily_briefing")),
            (re.compile(r"\b(?:new\s+messages|windows\s+notifications|read\s+notifications)\b", re.I),
             lambda m, t: _tool("read_notifications")),
            (re.compile(r"\b(?:new\s+mail|unread\s+emails|check\s+(?:my\s+)?e?mail)\b", re.I),
             lambda m, t: _tool("read_emails")),
            (re.compile(r"\bphone\s+battery\b|\bphone\s+status\b", re.I),
             lambda m, t: _tool("android_status")),
            (re.compile(r"\bphone\s+(?:notifications?|ena notification)\b", re.I),
             lambda m, t: _tool("android_notifications")),
            (re.compile(r"\bphone\s+screen\s+kaattu\b|\bphone\s+mirror\b", re.I),
             lambda m, t: _tool("android_screen_mirror")),
            (re.compile(r"\b(.+?)\s+ku\s+phone\s+la\s+call\s+pannu\b", re.I),
             lambda m, t: _tool("android_call", action="place", contact=m.group(1).strip())),
            (re.compile(r"\bcall\s+cut\s+pannu\b|\bend\s+phone\s+call\b", re.I),
             lambda m, t: _tool("android_call", action="end")),
            (re.compile(r"\bwhats?\s+on\s+my\s+phone\s+screen\b", re.I),
             lambda m, t: _tool("android_read_screen")),
            (re.compile(r"\bfind\s+my\s+phone\b", re.I),
             lambda m, t: _tool("android_find_phone")),
        ]

    def is_available(self) -> bool:
        return True

    def _respond(self, text: str) -> ChatResult:
        for pattern, handler in self.rules:
            match = pattern.search(text.strip())
            if match:
                payload = handler(match, text)
                tool_calls = payload.get("tool_calls", [])
                if tool_calls:
                    return ChatResult(content="", tool_calls=tool_calls, model=self.model)
        return ChatResult(
            content=self._chat_reply(text),
            model=self.model,
        )

    @staticmethod
    def _chat_reply(text: str) -> str:
        lowered = text.lower()
        if "joke" in lowered:
            return (
                "Why did the developer go broke? Because he used up all his cache. "
                "Seri boss, daily oru joke - free of cost!"
            )
        if any(word in lowered for word in ("vanakkam", "hi", "hello", "hey")):
            return "Vanakkam boss! Ready - sollu, enna panradhu?"
        if "who are you" in lowered:
            return "I am JARVIS, running fully offline on your PC. Voice, tools, memory - all local."
        if "thank" in lowered:
            return "Seri boss, adhaiya correct decision. Vera edhavadhu?"
        return f"Got it boss: '{text}'. (mock brain: no LLM loaded yet - everything else works)"

    @staticmethod
    def _summarize_tool_messages(messages: list[dict]) -> str:
        import json

        trailing: list[dict] = []
        for msg in reversed(messages or []):
            if msg.get("role") == "tool":
                trailing.append(msg)
            else:
                break
        trailing.reverse()
        if not trailing:
            return "Done."
        parts: list[str] = []
        for msg in trailing:
            tname = msg.get("tool_name") or "tool"
            raw = msg.get("content") or ""
            try:
                payload = json.loads(raw) if isinstance(raw, str) else raw
            except (TypeError, ValueError):
                parts.append(f"{tname}: {str(raw)[:160]}")
                continue
            if not isinstance(payload, dict):
                parts.append(f"{tname}: {str(payload)[:160]}")
                continue
            if not payload.get("ok", True):
                parts.append(f"{tname} failed: {payload.get('error', 'error')}")
                continue
            res = payload.get("result")
            if tname == "get_time" and isinstance(res, dict):
                parts.append(
                    f"It's {res.get('time', '')} on {res.get('weekday', '')}, {res.get('date', '')}".strip(" ,")
                    + (f" ({res['timezone']})." if res.get("timezone") else ".")
                )
            elif isinstance(res, dict):
                preview = json.dumps(res, ensure_ascii=False)
                if len(preview) > 180:
                    preview = preview[:177] + "..."
                parts.append(f"{tname} completed: {preview}")
            else:
                parts.append(f"{tname} completed.")
        return " | ".join(parts)

    def chat(self, messages: list[dict], tools: list[dict] | None = None, think: bool | None = None) -> ChatResult:
        if messages and messages[-1].get("role") == "tool":
            return ChatResult(content=self._summarize_tool_messages(messages), model=self.model)
        user_text = ""
        for message in reversed(messages or []):
            if message.get("role") == "user":
                user_text = message.get("content") or ""
                break
        if not user_text and messages:
            user_text = messages[-1].get("content") or ""
        return self._respond(user_text)

    def stream_chat(self, messages: list[dict], tools: list[dict] | None = None,
                    think: bool | None = None) -> Iterator[dict]:
        result = self.chat(messages, tools, think)
        if result.content:
            yield {"type": "delta", "content": result.content}
        yield {"type": "done", "result": result, "content_parts": result.content}


CLOUD_PROVIDER_PRESETS: dict[str, dict[str, Any]] = {
    "gemini": {
        "label": "Google Gemini (Free / Flash)",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-2.5-flash",
        "env_vars": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
        "secret_keys": ("cloud_api_key_gemini", "cloud_api_key"),
        "vision": True,
    },
    "groq": {
        "label": "Groq Cloud (Free / 70B Ultra-Fast)",
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "llama-3.3-70b-versatile",
        "env_vars": ("GROQ_API_KEY",),
        "secret_keys": ("cloud_api_key_groq", "cloud_api_key"),
        "vision": False,
    },
    "openrouter": {
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "google/gemini-2.5-flash",
        "env_vars": ("OPENROUTER_API_KEY",),
        "secret_keys": ("cloud_api_key_openrouter", "cloud_api_key"),
        "vision": True,
    },
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "env_vars": ("OPENAI_API_KEY",),
        "secret_keys": ("cloud_api_key_openai", "cloud_api_key"),
        "vision": True,
    },
    "custom": {
        "label": "Custom OpenAI-Compatible",
        "base_url": "",
        "default_model": "gpt-4o-mini",
        "env_vars": ("JARVIS_CLOUD_API_KEY",),
        "secret_keys": ("cloud_api_key_custom", "cloud_api_key"),
        "vision": True,
    },
}


def _encode_image_data_uri(image_path: str) -> str | None:
    import base64
    import mimetypes
    import os

    if not image_path or not os.path.isfile(image_path):
        return None
    mime, _ = mimetypes.guess_type(image_path)
    mime = mime or "image/png"
    try:
        with open(image_path, "rb") as fh:
            b64 = base64.b64encode(fh.read()).decode("ascii")
        return f"data:{mime};base64,{b64}"
    except OSError:
        return None


def _open_ai_normalize_tools(tools: list[dict] | None) -> list[dict] | None:
    if not tools:
        return None
    normalized: list[dict] = []
    for t in tools:
        if t.get("type") == "function" and isinstance(t.get("function"), dict):
            normalized.append(t)
        elif isinstance(t, dict) and t.get("name"):
            normalized.append({"type": "function", "function": t})
    return normalized or None


class CloudLLM:
    """OpenAI-compatible cloud client supporting Gemini, Groq, OpenRouter, OpenAI, and Vision."""

    backend_kind = "cloud"

    def __init__(
        self,
        provider: str = "gemini",
        model: str = "",
        base_url: str = "",
        api_key: str = "",
        secrets=None,
        temperature: float = 0.2,
        top_p: float = 0.9,
        max_output_tokens: int = 1024,
        request_timeout: int = 45,
        transport=None,
    ) -> None:
        self.provider = (provider or "gemini").strip().lower()
        preset = CLOUD_PROVIDER_PRESETS.get(self.provider, CLOUD_PROVIDER_PRESETS["custom"])
        self.model = (model or preset["default_model"]).strip()
        self.base_url = (base_url or preset["base_url"]).strip().rstrip("/")
        self._explicit_api_key = (api_key or "").strip()
        self._secrets = secrets
        self.temperature = temperature
        self.top_p = top_p
        self.max_output_tokens = max_output_tokens
        self.request_timeout = request_timeout
        self._transport = transport

    @property
    def supports_vision(self) -> bool:
        preset = CLOUD_PROVIDER_PRESETS.get(self.provider, {})
        low_model = (self.model or "").lower()
        if any(k in low_model for k in ("vision", "gemini", "gpt-4o", "gpt-4.1", "claude", "llava", "qwen2.5vl")):
            return True
        return bool(preset.get("vision", False))

    def resolve_api_key(self) -> str:
        import os

        if self._explicit_api_key:
            return self._explicit_api_key
        preset = CLOUD_PROVIDER_PRESETS.get(self.provider, CLOUD_PROVIDER_PRESETS["custom"])
        for env_name in preset["env_vars"]:
            val = os.environ.get(env_name, "").strip()
            if val:
                return val
        if self._secrets is not None:
            for s_key in preset["secret_keys"]:
                val = (self._secrets.get_secret(s_key) or "").strip()
                if val:
                    return val
        return ""

    def is_available(self) -> bool:
        return bool(self.base_url and self.resolve_api_key())

    def list_models(self) -> list[str]:
        return [self.model] if self.model else []

    def _to_openai_messages(self, messages: list[dict]) -> list[dict]:
        out: list[dict] = []
        pending_ids: list[tuple[str, str]] = []
        call_seq = 0
        for msg in messages or []:
            role = msg.get("role", "user")
            content = msg.get("content") or ""
            if role == "assistant":
                raw_calls = msg.get("tool_calls") or []
                entry: dict[str, Any] = {"role": "assistant", "content": content or None}
                if raw_calls:
                    oai_calls = []
                    pending_ids.clear()
                    for tc in raw_calls:
                        fn = tc.get("function") or {}
                        tname = str(fn.get("name") or "")
                        args = fn.get("arguments")
                        args_json = args if isinstance(args, str) else json_dumps_safe(args or {})
                        cid = f"call_{call_seq}"
                        call_seq += 1
                        pending_ids.append((tname, cid))
                        oai_calls.append({
                            "id": cid,
                            "type": "function",
                            "function": {"name": tname, "arguments": args_json},
                        })
                    entry["tool_calls"] = oai_calls
                out.append(entry)
            elif role == "tool":
                tname = str(msg.get("tool_name") or "")
                cid = ""
                for idx, (pname, pid) in enumerate(pending_ids):
                    if not tname or pname == tname:
                        cid = pid
                        pending_ids.pop(idx)
                        break
                if not cid:
                    cid = f"call_{call_seq}"
                    call_seq += 1
                out.append({
                    "role": "tool",
                    "tool_call_id": cid,
                    "content": str(content),
                })
            elif role == "user" and msg.get("images") and self.supports_vision:
                parts: list[dict] = [{"type": "text", "text": str(content)}]
                for img in msg.get("images") or []:
                    uri = img if str(img).startswith("data:") else _encode_image_data_uri(str(img))
                    if uri:
                        parts.append({"type": "image_url", "image_url": {"url": uri}})
                out.append({"role": "user", "content": parts})
            else:
                out.append({"role": role, "content": str(content)})
        return out

    def _build_payload(self, messages: list[dict], tools: list[dict] | None, stream: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._to_openai_messages(messages),
            "temperature": float(self.temperature),
            "top_p": float(self.top_p),
            "max_tokens": int(self.max_output_tokens or 1024),
            "stream": stream,
        }
        norm_tools = _open_ai_normalize_tools(tools)
        if norm_tools:
            payload["tools"] = norm_tools
        return payload

    def _headers(self) -> dict[str, str]:
        key = self.resolve_api_key()
        if not key:
            raise LLMError(
                f"No API key configured for '{self.provider}'. Open Log & Settings -> AI Brain to paste your free key."
            )
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        if self.provider == "openrouter":
            headers["HTTP-Referer"] = "https://localhost.jarvis"
            headers["X-Title"] = "JARVIS Desktop AI"
        return headers

    def _client(self):
        import httpx

        kwargs: dict[str, Any] = {"timeout": float(self.request_timeout)}
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.Client(**kwargs)

    @staticmethod
    def _parse_oai_tool_calls(raw_calls: list[dict]) -> list[dict]:
        import json

        parsed: list[dict] = []
        for tc in raw_calls or []:
            fn = tc.get("function") or {}
            name = str(fn.get("name") or "").strip()
            raw_args = fn.get("arguments")
            if isinstance(raw_args, str):
                try:
                    args = json.loads(raw_args) if raw_args.strip() else {}
                except ValueError:
                    args = {"_raw": raw_args}
            elif isinstance(raw_args, dict):
                args = raw_args
            else:
                args = {}
            if name:
                parsed.append({"name": name, "arguments": args if isinstance(args, dict) else {}})
        return parsed

    def chat(self, messages: list[dict], tools: list[dict] | None = None, think: bool | None = None) -> ChatResult:
        started = time.perf_counter()
        url = f"{self.base_url}/chat/completions"
        payload = self._build_payload(messages, tools, stream=False)
        try:
            with self._client() as client:
                resp = client.post(url, headers=self._headers(), json=payload)
        except Exception as exc:
            raise LLMError(f"Cloud AI request failed ({self.provider}): {exc}") from exc
        if resp.status_code >= 400:
            raise LLMError(f"Cloud AI error {resp.status_code} ({self.provider}): {resp.text[:300]}")
        data = resp.json()
        choices = data.get("choices") or []
        msg = (choices[0].get("message") or {}) if choices else {}
        content = _strip_thinking(msg.get("content") or "")
        calls = self._parse_oai_tool_calls(msg.get("tool_calls") or [])
        usage = data.get("usage") or {}
        return ChatResult(
            content=content,
            tool_calls=calls,
            model=str(data.get("model") or self.model),
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            total_duration_ms=int((time.perf_counter() - started) * 1000),
        )

    def stream_chat(self, messages: list[dict], tools: list[dict] | None = None,
                    think: bool | None = None) -> Iterator[dict]:
        import json

        started = time.perf_counter()
        url = f"{self.base_url}/chat/completions"
        payload = self._build_payload(messages, tools, stream=True)
        raw_parts: list[str] = []
        tc_acc: dict[int, dict[str, str]] = {}
        model_name = self.model
        try:
            with self._client() as client:
                with client.stream("POST", url, headers=self._headers(), json=payload) as resp:
                    if resp.status_code >= 400:
                        body = resp.read().decode("utf-8", errors="replace")
                        raise LLMError(f"Cloud AI error {resp.status_code} ({self.provider}): {body[:300]}")
                    for line in resp.iter_lines():
                        if not line:
                            continue
                        text_line = line.strip()
                        if not text_line.startswith("data:"):
                            continue
                        chunk_str = text_line[5:].strip()
                        if chunk_str == "[DONE]":
                            break
                        try:
                            data = json.loads(chunk_str)
                        except ValueError:
                            continue
                        if data.get("model"):
                            model_name = str(data["model"])
                        choices = data.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        c_piece = delta.get("content")
                        if c_piece:
                            raw_parts.append(c_piece)
                            yield {"type": "delta", "content": c_piece}
                        for tc in delta.get("tool_calls") or []:
                            idx = int(tc.get("index", 0))
                            slot = tc_acc.setdefault(idx, {"name": "", "arguments": ""})
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                slot["name"] += str(fn["name"])
                            if fn.get("arguments"):
                                slot["arguments"] += str(fn["arguments"])
        except LLMError:
            raise
        except Exception as exc:
            raise LLMError(f"Cloud AI stream failed ({self.provider}): {exc}") from exc

        assembled_calls = [
            {"function": {"name": tc_acc[i]["name"], "arguments": tc_acc[i]["arguments"]}}
            for i in sorted(tc_acc)
            if tc_acc[i]["name"]
        ]
        full_content = _strip_thinking("".join(raw_parts))
        result = ChatResult(
            content=full_content,
            tool_calls=self._parse_oai_tool_calls(assembled_calls),
            model=model_name,
            total_duration_ms=int((time.perf_counter() - started) * 1000),
        )
        yield {"type": "done", "result": result, "content_parts": full_content}


def json_dumps_safe(obj: Any) -> str:
    import json

    try:
        return json.dumps(obj, ensure_ascii=False)
    except (TypeError, ValueError):
        return "{}"


class HybridLLM:
    """Automatic frontier-cloud + offline-local Ollama router with instant failover."""

    def __init__(self, cloud: CloudLLM | None, local: OllamaLLM | None, connectivity=None, mode: str = "hybrid") -> None:
        self.cloud = cloud
        self.local = local
        self.connectivity = connectivity
        self.mode = (mode or "hybrid").lower()
        self.last_active_backend = "cloud" if self.use_cloud() else "ollama"
        self.last_fallback_reason = ""

    def _is_online(self) -> bool:
        if self.connectivity is None:
            return True
        try:
            return bool(self.connectivity.is_online())
        except Exception:
            return True

    def use_cloud(self) -> bool:
        if self.mode == "ollama":
            return False
        if self.cloud is None:
            return False
        if not self.cloud.is_available():
            return False
        if self.mode == "cloud":
            return True
        return self._is_online()

    @property
    def backend_kind(self) -> str:
        return "cloud" if self.use_cloud() else "ollama"

    @property
    def active_backend(self) -> str:
        return self.backend_kind

    @property
    def supports_vision(self) -> bool:
        if self.use_cloud() and self.cloud is not None:
            return self.cloud.supports_vision
        return False

    @property
    def model(self) -> str:
        if self.use_cloud() and self.cloud is not None:
            return self.cloud.model
        if self.local is not None:
            return self.local.model
        return self.cloud.model if self.cloud else "unconfigured"

    @model.setter
    def model(self, value: str) -> None:
        if self.use_cloud() and self.cloud is not None:
            self.cloud.model = value
        elif self.local is not None:
            self.local.model = value

    @property
    def badge_text(self) -> str:
        if self.use_cloud() and self.cloud is not None:
            return f"{self.cloud.model} [CLOUD:{self.cloud.provider.upper()}]"
        local_name = self.local.model if self.local is not None else "none"
        return f"{local_name} [LOCAL]"

    def is_available(self) -> bool:
        if self.use_cloud():
            return True
        return bool(self.local and self.local.is_available())

    def list_models(self) -> list[str]:
        if self.use_cloud() and self.cloud is not None:
            return self.cloud.list_models()
        return self.local.list_models() if self.local else []

    def chat(self, messages: list[dict], tools: list[dict] | None = None, think: bool | None = None) -> ChatResult:
        if self.use_cloud() and self.cloud is not None:
            try:
                res = self.cloud.chat(messages, tools=tools, think=think)
                self.last_active_backend = "cloud"
                self.last_fallback_reason = ""
                return res
            except LLMError as exc:
                self.last_fallback_reason = str(exc)
                if self.mode == "cloud" or self.local is None:
                    raise
                logger.warning("Cloud AI failed (%s); failing over to local Ollama.", exc)
        if self.local is None:
            raise LLMError("No AI backend available.")
        self.last_active_backend = "ollama"
        return self.local.chat(messages, tools=tools, think=think)

    def stream_chat(self, messages: list[dict], tools: list[dict] | None = None,
                    think: bool | None = None) -> Iterator[dict]:
        if self.use_cloud() and self.cloud is not None:
            yielded_any = False
            try:
                for ev in self.cloud.stream_chat(messages, tools=tools, think=think):
                    if ev.get("type") == "delta":
                        yielded_any = True
                    yield ev
                self.last_active_backend = "cloud"
                self.last_fallback_reason = ""
                return
            except LLMError as exc:
                self.last_fallback_reason = str(exc)
                if yielded_any or self.mode == "cloud" or self.local is None:
                    raise
                logger.warning("Cloud stream failed before output (%s); failing over to local Ollama.", exc)
        if self.local is None:
            raise LLMError("No AI backend available.")
        self.last_active_backend = "ollama"
        yield from self.local.stream_chat(messages, tools=tools, think=think)


def build_llm(config, mock: bool = False, secrets=None, connectivity=None):
    if mock or config.get("brain.dry_run", False):
        return MockLLM()

    local = OllamaLLM(
        model=config.get("brain.model", "qwen2.5:1.5b"),
        temperature=float(config.get("brain.temperature", 0.2)),
        top_p=float(config.get("brain.top_p", 0.9)),
        num_ctx=int(config.get("brain.num_ctx", 2048)),
        max_output_tokens=int(config.get("brain.max_output_tokens", 512)),
        keep_alive=str(config.get("brain.keep_alive", "2m")),
        think=bool(config.get("brain.think", False)),
        request_timeout=int(config.get("brain.request_timeout", 180)),
    )
    provider = str(config.get("brain.provider", "hybrid")).strip().lower()
    if provider == "ollama":
        return local

    if secrets is None:
        try:
            from ..core.secrets import SecretsVault

            secrets = SecretsVault()
        except Exception:
            secrets = None

    cloud_cfg = config.get("brain.cloud") or {}
    cloud = CloudLLM(
        provider=str(cloud_cfg.get("provider", "gemini")),
        model=str(cloud_cfg.get("model", "")),
        base_url=str(cloud_cfg.get("base_url", "")),
        secrets=secrets,
        temperature=float(config.get("brain.temperature", 0.2)),
        top_p=float(config.get("brain.top_p", 0.9)),
        max_output_tokens=max(512, int(config.get("brain.max_output_tokens", 1024))),
        request_timeout=int(cloud_cfg.get("request_timeout", 45)),
    )
    return HybridLLM(cloud=cloud, local=local, connectivity=connectivity, mode=provider)

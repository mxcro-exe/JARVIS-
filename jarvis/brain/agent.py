"""The agent loop: user text -> LLM -> tool calls -> results -> spoken reply."""
from __future__ import annotations

import datetime as _dt
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator

from ..tools.registry import Registry, tool_result_message
from ..core.context import ToolContext
from . import prompts
from .router import QueryRouter

logger = logging.getLogger("jarvis.brain.agent")

MAX_TOOL_RESULT_CHARS = 6000


@dataclass
class ToolCallRecord:
    name: str
    arguments: dict
    risk: str = "safe"
    approval: str = ""
    ok: bool = False
    result: Any = None
    error: str | None = None
    error_type: str | None = None
    duration_ms: int = 0

    def preview(self) -> str:
        if self.ok:
            try:
                text = json.dumps(self.result, ensure_ascii=False)
            except (TypeError, ValueError):
                text = str(self.result)
            return text[:160] + ("..." if len(text) > 160 else "")
        return f"{self.error_type}: {self.error}"


@dataclass
class AgentResult:
    text: str
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    iterations: int = 0
    duration_ms: int = 0
    model: str = ""

    @property
    def ok(self) -> bool:
        return all(call.ok for call in self.tool_calls)


AgentEvent = dict


class Agent:
    def __init__(
        self,
        llm,
        registry: Registry,
        memory,
        config,
        context: ToolContext,
        logger: logging.Logger | None = None,
    ) -> None:
        self.llm = llm
        self.registry = registry
        self.memory = memory
        self.config = config
        self.context = context
        self.logger = logger or logging.getLogger("jarvis.brain.agent")
        self.history: list[dict] = []
        self._system_prompt: str = ""
        self.connectivity = getattr(context, "extras", {}).get("connectivity")
        self.router = QueryRouter(config, available_models_fn=getattr(llm, "list_models", None))
        self._fast_llm = None

    def reset_history(self) -> None:
        self.history = []

    def _is_online(self) -> bool | None:
        if self.connectivity is None:
            return None
        try:
            return bool(self.connectivity.is_online())
        except Exception:
            return None

    def _build_messages(self, user_text: str, extra_notice: str = "") -> list[dict]:
        online = self._is_online()
        system_prompt = prompts.build_system_prompt(
            assistant_name=str(self.config.get("assistant.name", "JARVIS")),
            mode=str(self.config.get("assistant.mode", "friend")),
            persona_extra=str(self.config.get("assistant.persona_prompt", "")),
            memory_block=self.memory.prompt_block(query=user_text),
            online=online,
            now_str=_dt.datetime.now().strftime("%A, %d %b %Y %H:%M"),
        )
        if extra_notice:
            system_prompt += f"\n\nRouting note: {extra_notice}"
        self._system_prompt = system_prompt
        turns = int(self.config.get("brain.history_turns", 8))
        recent = self.history[-(turns * 2):]
        return [{"role": "system", "content": system_prompt}] + recent + [{"role": "user", "content": user_text}]

    _TOOL_HINT_RE = re.compile(
        r"\b(open|close|launch|kill|volume|sound|mute|brightness|screen|screenshot|ocr|see|look|inspect|vision|"
        r"file|folder|dir|search|find|weather|forecast|news|time|date|status|cpu|ram|battery|memory|remember|forget|"
        r"remind|alarm|todo|note|macro|email|mail|telegram|notification|clipboard|window|click|type|slow|hang|temp|clean|fix|"
        r"scroll|wifi|bluetooth|lock|shutdown|restart|gesture|camera|phone|adb|call|sms|whatsapp|"
        r"flashlight|hotspot|record|mirror|calculate|convert|translate|undo|permission|pannu|sollu|kaattu|edu|paru|paaru)\b",
        re.I,
    )

    def _tool_schemas(self, user_text: str = "", needs_web: bool = False) -> list[dict]:
        is_cloud = getattr(self.llm, "backend_kind", "ollama") == "cloud"
        if (
            not needs_web
            and getattr(self.llm, "model", "") != "mock-brain"
            and not self._TOOL_HINT_RE.search(user_text or "")
        ):
            return []
        cfg_max = int(self.config.get("brain.max_tools_per_request", 14))
        max_tools = max(24, cfg_max) if is_cloud else cfg_max
        if self.config.get("brain.tool_retrieval", True) or len(self.registry.names()) > max_tools:
            recent = " ".join(m.get("content", "") for m in self.history[-2:] if isinstance(m.get("content"), str))
            query = f"{user_text} {recent}".strip()
            always = [
                "get_time", "open_app", "close_app", "set_volume", "set_brightness",
                "take_screenshot", "inspect_screen", "get_system_status", "list_running_apps",
                "list_folder", "read_file", "remember_fact", "web_search", "get_weather", "android_status",
            ]
            names = self.registry.select_tools(query, max_tools=max_tools, always=always)
            return self.registry.schemas(names)
        return self.registry.schemas()

    def _try_macro(self, text: str, source: str, emit, started: float) -> AgentResult | None:
        macros = getattr(self.context, "extras", {}).get("macros")
        if macros is None:
            return None
        q = (text or "").strip().lower()
        for macro in macros.list():
            if not macro.get("enabled"):
                continue
            name_low = macro["name"].lower()
            trig_low = macro["trigger_phrase"].lower()
            if q in (trig_low, f"run {name_low}", f"{name_low} run pannu"):
                self.context.source = source
                emit({"type": "status", "text": "running macro", "macro": macro["name"]})
                report = macros.run(macro["name"])
                summary = (
                    f"Macro '{macro['name']}' finished: "
                    f"{report['completed_steps']}/{report['total_steps']} steps completed."
                )
                result = AgentResult(
                    text=summary,
                    iterations=1,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    model="macro",
                )
                emit({"type": "final", "text": summary, "result": result})
                return result
        return None

    def _try_fast_path(self, text: str, source: str, emit, started: float) -> AgentResult | None:
        if not bool(self.config.get("brain.fast_path", True)):
            return None
        if getattr(self.llm, "model", "") == "mock-brain" or self.config.get("brain.dry_run", False):
            return None
        raw = (text or "").strip()
        if not raw or len(raw) > 120:
            return None
        low = raw.lower()
        # Instant smalltalk / greetings without spinning up Ollama
        smalltalk = re.match(
            r"^(?:hey\s+jarvis[,\s]*)?(?:hi+|hello+|hey+|vanakkam|namaste|good\s+(?:morning|afternoon|evening|night)|"
            r"how\s+are\s+you|epdi\s+iruk(?:ka|keenga)|who\s+are\s+you|thank(?:s|\s+you)|ok+|okay|seri|bye)[!.,?\s]*$",
            low,
        )
        if smalltalk:
            if any(w in low for w in ("vanakkam", "epdi", "seri")):
                reply = "Vanakkam boss! All systems online — sollu, enna help venum?"
            elif "who are you" in low:
                reply = "I am JARVIS, your Windows & Android AI co-pilot."
            elif "thank" in low:
                reply = "Always at your service, sir."
            elif "how are you" in low:
                reply = "All systems nominal and at your service, sir. What do you need?"
            elif "bye" in low:
                reply = "Signing off whenever you need me, sir."
            else:
                reply = "At your service, sir. How can I assist you?"
            return self._emit_quick_reply(raw, reply, "fast-path", emit, started)

        is_cloud = getattr(self.llm, "backend_kind", "ollama") == "cloud"
        if not is_cloud:
            local_guard = self._try_local_chat_guard(raw, low)
            if local_guard is not None:
                return self._emit_quick_reply(raw, local_guard, "local-guard", emit, started)

        # Skip fast-path on multi-step or analytical queries
        if any(sep in low for sep in (" and ", " then ", " apram ", "explain ", "why ", "compare ", "write ")):
            return None

        from .llm import MockLLM

        if self._fast_llm is None:
            self._fast_llm = MockLLM()
        match = self._fast_llm._respond(raw)
        if not match.tool_calls:
            return None
        # Let vision/reasoning tools summarize visually or contextually via the LLM
        if any(tc.get("name") in ("inspect_screen", "ocr_screen") for tc in match.tool_calls):
            return None

        self.context.source = source
        tool_records: list[ToolCallRecord] = []
        msgs: list[dict] = []
        for call in match.tool_calls:
            record = self._execute_call(call, self.context, emit)
            tool_records.append(record)
            msgs.append(tool_result_message(call["name"], record_to_outcome(record)))
        summary = self._fast_llm._summarize_tool_messages(msgs)
        return self._emit_quick_reply(raw, summary, "fast-path", emit, started, tool_records=tool_records)

    def _emit_quick_reply(
        self,
        raw: str,
        reply: str,
        model_label: str,
        emit,
        started: float,
        tool_records: list[ToolCallRecord] | None = None,
    ) -> AgentResult:
        emit({"type": "delta", "content": reply, "interim": False})
        self.history.append({"role": "user", "content": raw})
        self.history.append({"role": "assistant", "content": reply})
        turns = int(self.config.get("brain.history_turns", 8))
        self.history = self.history[-(turns * 2):]
        result = AgentResult(
            text=reply,
            tool_calls=tool_records or [],
            iterations=1,
            duration_ms=int((time.perf_counter() - started) * 1000),
            model=model_label,
        )
        emit({"type": "final", "text": reply, "result": result})
        return result

    def _try_local_chat_guard(self, raw: str, low: str) -> str | None:
        """Prevent tiny offline local models from hallucinating on casual Tanglish self/meta chat."""
        if re.search(r"\b(?:en+a|yena)\s+pan(?:dra|ra)\b|\bwhat\s+(?:are|r)\s+you\s+doing\b", low):
            return (
                "All subsystems online and monitoring your PC cleanly, boss. "
                "Sollunga — open an app, inspect your screen, check system RAM, or control your phone?"
            )
        if re.search(
            r"\bun+ala\s+en+al+am\s+pan+a\s+mud(?:ium|iyum)\b|\bwhat\s+can\s+you\s+do\b|\byour\s+capabilities\b|\byour\s+features\b",
            low,
        ):
            n_tools = len(self.registry.names())
            return (
                f"I run {n_tools} live tools, boss: PC automation (apps, volume, brightness, RAM/temp cleanup, PowerShell), "
                "live screen inspection/OCR, Hey JARVIS voice with British & Tamil neural speech, webcam hand-gesture mouse, "
                "web search/weather, reminders/macros, and wireless Android phone control."
            )
        if re.search(r"\bep+a?di\s+work\s+aag(?:ura|uthu)\b|\bhow\s+(?:do|does)\s+(?:you|it|jarvis)\s+work\b", low):
            n_tools = len(self.registry.names())
            return (
                f"I run a hybrid AI pipeline with {n_tools} local Windows & Android tools. "
                f"Right now I am on local fallback ({getattr(self.llm, 'model', 'ollama')}); add a free Gemini or Groq API key "
                "in Log & Settings -> AI Brain for instant Movie-JARVIS Tanglish conversation and screen vision with 0 MB local RAM."
            )
        if re.search(r"\bthap+a+\s+(?:answer|pesura|solra)\b|\bwrong\s+answer\b|\btalking\s+nonsense\b|\boluga\s+pesu\b", low):
            return (
                "My apologies, boss — local fallback is compact and misread that Tanglish phrasing. "
                "Tell me what you need directly (or paste a free Gemini/Groq API key in Log & Settings -> AI Brain for full frontier reasoning)."
            )
        if re.search(r"\bintroduce\s+your\s*self\b", low):
            n_tools = len(self.registry.names())
            return (
                f"I am JARVIS, your Windows & Android desktop AI co-pilot ({n_tools} active tools, natural voice, hand gestures, and live system telemetry). "
                "How may I assist you, sir?"
            )
        return None

    def handle(
        self,
        text: str,
        source: str = "cli",
        on_event: Callable[[AgentEvent], None] | None = None,
        stream: bool = False,
    ) -> AgentResult:
        started = time.perf_counter()
        emit = on_event or (lambda _event: None)
        macro_result = self._try_macro(text, source, emit, started)
        if macro_result is not None:
            return macro_result
        fast_result = self._try_fast_path(text, source, emit, started)
        if fast_result is not None:
            return fast_result
        online = self._is_online()
        is_cloud = getattr(self.llm, "backend_kind", "ollama") == "cloud"
        decision = self.router.route(
            text,
            online=True if online is None else online,
            explicit_think=True if self.config.get("brain.think", False) else None,
            cloud_model=self.llm.model if is_cloud else None,
        )
        messages = self._build_messages(text, extra_notice=decision.offline_notice)
        schemas = self._tool_schemas(text, needs_web=decision.needs_web)
        tool_records: list[ToolCallRecord] = []
        final_text = ""
        iterations = 0
        max_iterations = int(self.config.get("brain.max_tool_iterations", 8))
        ctx = self.context
        ctx.source = source
        prev_model = getattr(self.llm, "model", None)
        if not is_cloud and prev_model and prev_model != "mock-brain" and decision.model:
            self.llm.model = decision.model

        emit({"type": "status", "text": "thinking", "route": decision.route})
        try:
            while iterations <= max_iterations:
                iterations += 1
                if stream and hasattr(self.llm, "stream_chat"):
                    result = self._stream_turn(messages, schemas, decision.think, emit)
                else:
                    result = self.llm.chat(messages, tools=schemas, think=decision.think)
                    if result.content and not result.tool_calls:
                        emit({"type": "delta", "content": result.content, "interim": False})
                assistant_message = {"role": "assistant", "content": result.content}
                if result.tool_calls:
                    assistant_message["tool_calls"] = [
                        {"function": {"name": call["name"], "arguments": call["arguments"]}} for call in result.tool_calls
                    ]
                messages.append(assistant_message)

                if not result.tool_calls:
                    final_text = result.content
                    break

                if iterations > max_iterations:
                    messages.append({
                        "role": "tool",
                        "tool_name": result.tool_calls[0]["name"],
                        "content": json.dumps({"ok": False, "error": "Too many tool iterations. Aborting this request."}),
                    })
                    break

                vision_images: list[str] = []
                for call in result.tool_calls:
                    record = self._execute_call(call, ctx, emit)
                    tool_records.append(record)
                    message = tool_result_message(call["name"], record_to_outcome(record))
                    message["content"] = message["content"][:MAX_TOOL_RESULT_CHARS]
                    messages.append(message)
                    if record.ok and isinstance(record.result, dict):
                        img = record.result.get("image") or record.result.get("path")
                        if isinstance(img, str) and img.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                            vision_images.append(img)
                if vision_images and getattr(self.llm, "supports_vision", False):
                    messages.append({
                        "role": "user",
                        "content": "Inspect the attached screen capture visually and answer my request concisely.",
                        "images": vision_images[:2],
                    })
            else:
                final_text = "I hit my step limit for this request. Let me stop here and you can continue."
        finally:
            if not is_cloud and prev_model and hasattr(self.llm, "model"):
                self.llm.model = prev_model

        self.history.append({"role": "user", "content": text})
        self.history.append({"role": "assistant", "content": final_text})
        turns = int(self.config.get("brain.history_turns", 8))
        self.history = self.history[-(turns * 2):]

        agent_result = AgentResult(
            text=final_text,
            tool_calls=tool_records,
            iterations=iterations,
            duration_ms=int((time.perf_counter() - started) * 1000),
            model=getattr(result, "model", "") or self.llm.model,
        )
        emit({"type": "final", "text": final_text, "result": agent_result})
        return agent_result

    def _stream_turn(self, messages: list[dict], schemas: list[dict], think: bool | None, emit):
        sentence_buf = ""
        final_result = None
        for ev in self.llm.stream_chat(messages, tools=schemas, think=think):
            if ev.get("type") == "delta":
                chunk = ev.get("content", "")
                emit({"type": "delta", "content": chunk, "interim": False})
                sentence_buf += chunk
                if any(p in sentence_buf for p in (". ", "! ", "? ", "\n")):
                    for sep in (". ", "! ", "? ", "\n"):
                        if sep in sentence_buf:
                            part, rest = sentence_buf.split(sep, 1)
                            sentence = (part + sep).strip()
                            if sentence:
                                emit({"type": "sentence", "content": sentence})
                            sentence_buf = rest
                            break
            elif ev.get("type") == "done":
                final_result = ev["result"]
        if sentence_buf.strip() and final_result and not final_result.tool_calls:
            emit({"type": "sentence", "content": sentence_buf.strip()})
        return final_result

    def _think_flag(self) -> bool | None:
        return bool(self.config.get("brain.think", False))

    def _execute_call(self, call: dict, ctx, emit) -> ToolCallRecord:
        name = call.get("name", "")
        arguments = call.get("arguments") or {}
        risk = self.registry.risk_of(name) or "safe"
        emit({"type": "tool_start", "name": name, "arguments": arguments, "risk": risk})
        outcome = self.registry.execute(name, arguments, ctx)
        record = ToolCallRecord(
            name=name,
            arguments=arguments,
            risk=outcome.risk,
            approval=outcome.approval,
            ok=outcome.ok,
            result=outcome.result,
            error=outcome.error,
            error_type=outcome.error_type,
            duration_ms=outcome.duration_ms,
        )
        emit({"type": "tool_end", "record": record})
        return record


def record_to_outcome(record: ToolCallRecord):
    from ..tools.registry import ExecutionOutcome

    return ExecutionOutcome(
        ok=record.ok,
        tool=record.name,
        risk=record.risk,
        approval=record.approval,
        result=record.result,
        error=record.error,
        error_type=record.error_type,
        duration_ms=record.duration_ms,
    )

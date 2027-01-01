"""Tool registry: schema generation, strict validation, risk tiers, execution.

Tools are registered with the @tool decorator. JSON schemas are inferred from
type hints and the function docstring, so a tool is defined once and exposed to
the LLM as a native OpenAI/Ollama-style function definition.
"""
from __future__ import annotations

import difflib
import inspect
import json
import logging
import time
import typing
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from ..core.permissions import RISK_DANGEROUS, RISK_MEDIUM, RISK_SAFE, describe_action

logger = logging.getLogger("jarvis.tools")


class ToolError(Exception):
    pass


class SchemaError(ToolError):
    pass


class PermissionDenied(ToolError):
    pass


_PENDING: list["ToolDef"] = []


def _annotation_to_schema(annotation: Any) -> dict:
    if annotation is inspect.Parameter.empty or annotation is Any:
        return {}
    origin = typing.get_origin(annotation)
    if origin is typing.Union or (hasattr(typing, "UnionType") and origin is getattr(typing, "UnionType", None)):
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        if args:
            return _annotation_to_schema(args[0])
        return {}
    if origin is Literal:
        values = list(typing.get_args(annotation))
        return {"type": _json_type_of(values[0]), "enum": values}
    if origin in (list, typing.List):
        args = typing.get_args(annotation)
        return {"type": "array", "items": _annotation_to_schema(args[0]) if args else {}}
    if origin in (dict, typing.Dict):
        return {"type": "object"}
    return {"type": _json_type_of(annotation)}


def _json_type_of(annotation: Any) -> str | None:
    mapping = {str: "string", int: "integer", float: "number", bool: "boolean", dict: "object", list: "array"}
    for py_type, json_type in mapping.items():
        if annotation is py_type:
            return json_type
    for py_type, json_type in mapping.items():
        try:
            if isinstance(annotation, type) and issubclass(annotation, py_type) and py_type is not bool:
                return json_type
        except TypeError:
            continue
    return None


def _parse_param_docs(docstring: str | None) -> dict[str, str]:
    docs: dict[str, str] = {}
    if not docstring:
        return docs
    for line in docstring.splitlines():
        line = line.strip()
        if line.startswith(":param "):
            body = line[len(":param "):]
            if ":" in body:
                name, _, desc = body.partition(":")
                docs[name.strip()] = desc.strip()
    return docs


def build_schema(fn: Callable, overrides: dict | None = None) -> dict:
    """Infer a JSON schema object from the function signature."""
    if overrides:
        return overrides
    signature = inspect.signature(fn)
    param_docs = _parse_param_docs(inspect.getdoc(fn))
    properties: dict[str, Any] = {}
    required: list[str] = []
    for index, (name, param) in enumerate(signature.parameters.items()):
        if index == 0 and name in ("ctx", "context"):
            continue
        if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        schema = _annotation_to_schema(param.annotation)
        if name in param_docs:
            schema["description"] = param_docs[name]
        if param.default is not inspect.Parameter.empty and not schema.get("enum"):
            schema["default"] = param.default
        elif param.default is not inspect.Parameter.empty and schema.get("enum"):
            schema["default"] = param.default
        else:
            required.append(name)
        properties[name] = schema
    parameters = {"type": "object", "properties": properties}
    if required:
        parameters["required"] = required
    return parameters


@dataclass
class ToolDef:
    name: str
    description: str
    parameters: dict
    handler: Callable
    risk: str = RISK_SAFE
    aliases: list[str] = field(default_factory=list)
    examples: list[str] = field(default_factory=list)
    returns: str = ""

    def function_schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    @classmethod
    def from_function(cls, fn: Callable, **kwargs) -> "ToolDef":
        name = kwargs.pop("name", None) or fn.__name__
        description = kwargs.pop("description", "") or (inspect.getdoc(fn) or "").split("\n")[0]
        parameters = build_schema(fn, kwargs.pop("parameters", None))
        return cls(name=name, description=description, parameters=parameters, handler=fn, **kwargs)


def tool(
    name: str | None = None,
    description: str = "",
    risk: str = RISK_SAFE,
    parameters: dict | None = None,
    aliases: list[str] | None = None,
    examples: list[str] | None = None,
    returns: str = "",
):
    """Register a function as a JARVIS tool.

    :param risk: safe | medium | dangerous
    """

    def decorator(fn: Callable) -> Callable:
        tool_name = name or fn.__name__
        full_description = description or (inspect.getdoc(fn) or "").split("\n")[0]
        schema = build_schema(fn, parameters)
        definition = ToolDef(
            name=tool_name,
            description=full_description,
            parameters=schema,
            handler=fn,
            risk=risk,
            aliases=aliases or [],
            examples=examples or [],
            returns=returns,
        )
        _PENDING.append(definition)
        fn.__jarvis_tool__ = definition
        return fn

    return decorator


def pending_tools() -> list[ToolDef]:
    """Every tool decorated with @tool, whether already registered or not.

    The list is never cleared: a new Registry (tests, UI process, plugin reload)
    always picks up all decorated tools.
    """
    return list(_PENDING)


def _coerce(value: Any, target: str, path: str) -> Any:
    if target == "integer":
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return value
        if isinstance(value, float) and float(value).is_integer():
            return int(value)
        if isinstance(value, str):
            text = value.strip()
            if text.lstrip("-").isdigit():
                return int(text)
    if target == "number":
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value.strip())
            except ValueError:
                pass
    if target == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            if value.strip().lower() in ("true", "yes", "1", "on"):
                return True
            if value.strip().lower() in ("false", "no", "0", "off"):
                return False
        if isinstance(value, int):
            return bool(value)
    return value


def _type_ok(value: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def validate_args(args: dict, schema: dict) -> tuple[dict, list[str]]:
    """Validate and coerce arguments against a JSON schema.

    Returns (coerced_args, warnings). Raises SchemaError on any violation.
    """
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise SchemaError(f"Arguments must be an object, got {type(args).__name__}")
    coerced, warnings = {}, []
    properties = schema.get("properties", {})
    required = schema.get("required", [])

    for key in required:
        if key not in args or args[key] is None:
            raise SchemaError(f"Missing required argument '{key}'")

    for key, value in args.items():
        if key not in properties:
            raise SchemaError(
                f"Unknown argument '{key}' for tool (expected one of: {', '.join(sorted(properties)) or 'none'})"
            )
        spec = properties[key]
        if value is None:
            coerced[key] = None
            continue
        expected = spec.get("type")
        if expected and not _type_ok(value, expected):
            coerced_value = _coerce(value, expected, key)
            if _type_ok(coerced_value, expected):
                warnings.append(f"Coerced '{key}' from {type(value).__name__} to {expected}")
                value = coerced_value
            else:
                raise SchemaError(f"Argument '{key}' must be of type {expected}")
        elif expected:
            value = _coerce(value, expected, key)

        if "enum" in spec and value not in spec["enum"]:
            raise SchemaError(f"Argument '{key}' must be one of {spec['enum']}, got {value!r}")
        if spec.get("type") == "string":
            if "minLength" in spec and len(value) < spec["minLength"]:
                raise SchemaError(f"Argument '{key}' is too short (min {spec['minLength']})")
            if "maxLength" in spec and len(value) > spec["maxLength"]:
                warnings.append(f"Argument '{key}' truncated to {spec['maxLength']} characters")
                value = value[: spec["maxLength"]]
        if spec.get("type") == "array":
            if "minItems" in spec and len(value) < spec["minItems"]:
                raise SchemaError(f"Argument '{key}' needs at least {spec['minItems']} items")
            if "maxItems" in spec and len(value) > spec["maxItems"]:
                raise SchemaError(f"Argument '{key}' allows at most {spec['maxItems']} items")
            item_schema = spec.get("items") or {}
            if item_schema.get("type"):
                value = [_coerce(item, item_schema["type"], key) if not _type_ok(item, item_schema["type"]) else item for item in value]
        if expected in ("integer", "number"):
            if "minimum" in spec and value < spec["minimum"]:
                raise SchemaError(f"Argument '{key}' must be >= {spec['minimum']}")
            if "maximum" in spec and value > spec["maximum"]:
                raise SchemaError(f"Argument '{key}' must be <= {spec['maximum']}")
        coerced[key] = value

    return coerced, warnings


@dataclass
class ExecutionOutcome:
    ok: bool
    tool: str
    risk: str
    approval: str
    result: Any = None
    error: str | None = None
    error_type: str | None = None
    duration_ms: int = 0
    warnings: list[str] = field(default_factory=list)


class Registry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolDef] = {}

    def register(self, definition: ToolDef) -> None:
        if definition.name in self._tools:
            raise ValueError(f"Duplicate tool name: {definition.name}")
        self._tools[definition.name] = definition
        logger.debug("Registered tool %s (%s)", definition.name, definition.risk)

    def register_function(self, fn: Callable, **kwargs) -> ToolDef:
        definition = ToolDef.from_function(fn, **kwargs)
        self.register(definition)
        return definition

    def register_pending(self) -> list[str]:
        registered = []
        for definition in pending_tools():
            if definition.name in self._tools:
                continue
            self.register(definition)
            registered.append(definition.name)
        return registered

    def get(self, name: str) -> ToolDef | None:
        tool_def = self._tools.get(name)
        if tool_def:
            return tool_def
        for candidate in self._tools.values():
            if name in candidate.aliases:
                return candidate
        close = difflib.get_close_matches(name, list(self._tools), n=1, cutoff=0.7)
        if close:
            return self._tools[close[0]]
        return None

    def names(self) -> list[str]:
        return sorted(self._tools)

    def risk_of(self, name: str) -> str | None:
        definition = self._tools.get(name)
        return definition.risk if definition else None

    def schemas(self, names: list[str] | None = None) -> list[dict]:
        selected = [self._tools[n] for n in names if n in self._tools] if names else list(self._tools.values())
        return [definition.function_schema() for definition in selected]

    def definitions(self) -> list[ToolDef]:
        return list(self._tools.values())

    def select_tools(self, query: str, query_keywords: dict[str, list[str]] | None = None,
                     max_tools: int = 40, always: list[str] | None = None) -> list[str]:
        """Keyword-based tool retrieval so the 4B model only sees relevant tools."""
        query_lower = (query or "").lower()
        words = {w for w in query_lower.replace(",", " ").replace(".", " ").split() if len(w) > 2}
        scored: list[tuple[float, str]] = []
        for definition in self._tools.values():
            text = " ".join(
                [definition.name, definition.description, " ".join(definition.aliases), " ".join(definition.examples)]
            ).lower()
            score = sum(1.0 for word in words if word in text)
            if (query_keywords or {}).get(definition.name):
                score += sum(2.0 for kw in query_keywords[definition.name] if kw in query_lower)
            if score > 0:
                scored.append((score, definition.name))
        scored.sort(reverse=True)
        chosen = sorted({name for _, name in scored[:max_tools]} | set(always or []))
        if len(chosen) < len(self._tools):
            return chosen
        return self.names()

    def execute(self, name: str, args: dict, ctx=None) -> ExecutionOutcome:
        started = time.perf_counter()
        tool_def = self._tools.get(name)
        if not tool_def:
            matches = difflib.get_close_matches(name, list(self._tools), n=3, cutoff=0.5)
            hint = f" Did you mean: {', '.join(matches)}?" if matches else ""
            return ExecutionOutcome(False, name, "safe", "n/a", error=f"Unknown tool '{name}'.{hint}", error_type="unknown_tool")

        try:
            coerced, warnings = validate_args(args, tool_def.parameters)
        except SchemaError as exc:
            duration = int((time.perf_counter() - started) * 1000)
            self._log(ctx, tool_def, args or {}, "failed", "schema", str(exc), duration)
            return ExecutionOutcome(False, name, tool_def.risk, "rejected-schema", error=str(exc), error_type="schema")

        decision = ctx.permissions.authorize(
            tool_def.name,
            tool_def.risk,
            coerced,
            source=getattr(ctx, "source", "unknown"),
            description=describe_action(tool_def.name, coerced),
        )
        if not decision.allowed:
            duration = int((time.perf_counter() - started) * 1000)
            self._log(ctx, tool_def, coerced, "denied", decision.approval, decision.reason, duration)
            return ExecutionOutcome(
                False, name, tool_def.risk, decision.approval,
                error=f"Permission denied for '{name}' ({tool_def.risk}): {decision.reason}",
                error_type="permission",
            )

        try:
            raw = tool_def.handler(ctx, **coerced) if self._wants_context(tool_def.handler) else tool_def.handler(**coerced)
            duration = int((time.perf_counter() - started) * 1000)
            result, undo = self._unwrap(raw)
            self._log(ctx, tool_def, coerced, "ok", decision.approval, result, duration, undo=undo)
            return ExecutionOutcome(True, name, tool_def.risk, decision.approval, result=result, duration_ms=duration, warnings=warnings)
        except PermissionDenied as exc:
            duration = int((time.perf_counter() - started) * 1000)
            self._log(ctx, tool_def, coerced, "denied", decision.approval, str(exc), duration)
            return ExecutionOutcome(False, name, tool_def.risk, decision.approval, error=str(exc), error_type="permission", duration_ms=duration)
        except ToolError as exc:
            duration = int((time.perf_counter() - started) * 1000)
            self._log(ctx, tool_def, coerced, "failed", decision.approval, str(exc), duration)
            return ExecutionOutcome(False, name, tool_def.risk, decision.approval, error=str(exc), error_type="tool", duration_ms=duration)
        except Exception as exc:
            duration = int((time.perf_counter() - started) * 1000)
            logger.exception("Tool %s crashed", name)
            self._log(ctx, tool_def, coerced, "error", decision.approval, str(exc), duration)
            return ExecutionOutcome(
                False, name, tool_def.risk, decision.approval,
                error=f"{type(exc).__name__}: {exc}", error_type="crash", duration_ms=duration,
            )

    @staticmethod
    def _wants_context(handler: Callable) -> bool:
        try:
            params = list(inspect.signature(handler).parameters)
            return bool(params) and params[0] in ("ctx", "context")
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _unwrap(raw: Any) -> tuple[Any, dict | None]:
        if isinstance(raw, dict):
            undo = raw.pop("_undo", None)
            if undo and "type" not in undo:
                undo = None
            return raw, undo
        if raw is None:
            return {"ok": True}, None
        return {"value": raw}, None

    @staticmethod
    def _log(ctx, tool_def: ToolDef, args: dict, status: str, approval: str, detail: Any, duration: int, undo: dict | None = None) -> None:
        actionlog = getattr(ctx, "actionlog", None)
        if not actionlog:
            return
        error = None
        result = detail
        if isinstance(detail, str):
            result = None
            error = detail if status in ("failed", "error") else None
            if status == "ok":
                result = detail
        actionlog.record(
            tool=tool_def.name,
            args=args,
            status=status,
            risk=tool_def.risk,
            approval=approval,
            result=result,
            undo=undo,
            error=error,
            duration_ms=duration,
            source=getattr(ctx, "source", "unknown"),
        )


def tool_result_message(name: str, outcome: ExecutionOutcome) -> dict:
    """Format an outcome as a tool message for the LLM conversation."""
    if outcome.ok:
        try:
            content = json.dumps({"ok": True, "result": outcome.result}, ensure_ascii=False)
        except (TypeError, ValueError):
            content = json.dumps({"ok": True, "result": str(outcome.result)}, ensure_ascii=False)
    else:
        content = json.dumps(
            {"ok": False, "error_type": outcome.error_type, "error": outcome.error, "hint": "Fix the arguments and call the tool again, or explain the failure."},
            ensure_ascii=False,
        )
    return {"role": "tool", "tool_name": name, "content": content}

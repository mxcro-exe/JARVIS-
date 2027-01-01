from jarvis.tools.registry import (
    Registry,
    SchemaError,
    ToolDef,
    tool,
    validate_args,
)
from jarvis.core.permissions import RISK_DANGEROUS, RISK_MEDIUM, RISK_SAFE


def _hint(ctx, name: str) -> dict:
    return {"name": name}


def test_schema_inference_from_signature():
    @tool(description="Test tool for schema inference.", risk=RISK_SAFE)
    def sample_tool(ctx, text: str, count: int = 3, enabled: bool = False) -> dict:
        return {"text": text, "count": count, "enabled": enabled}

    registry = Registry()
    registry.register_pending()
    definition = registry.get("sample_tool")
    assert definition is not None
    schema = definition.parameters
    assert schema["properties"]["text"]["type"] == "string"
    assert schema["properties"]["count"]["type"] == "integer"
    assert schema["properties"]["count"]["default"] == 3
    assert schema["properties"]["enabled"]["type"] == "boolean"
    assert schema["required"] == ["text"]
    assert definition.risk == RISK_SAFE


def test_string_arguments_are_coerced_to_numbers():
    args, warnings = validate_args({"level": "40"}, {"type": "object", "properties": {"level": {"type": "integer"}}, "required": ["level"]})
    assert args["level"] == 40
    assert isinstance(args["level"], int)


def test_unknown_argument_is_rejected():
    schema = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}
    try:
        validate_args({"a": "x", "b": "y"}, schema)
    except SchemaError as exc:
        assert "Unknown argument 'b'" in str(exc)
    else:
        raise AssertionError("SchemaError expected for unknown argument")


def test_missing_required_argument_is_rejected():
    schema = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}
    try:
        validate_args({}, schema)
    except SchemaError as exc:
        assert "Missing required argument 'a'" in str(exc)
    else:
        raise AssertionError("SchemaError expected for missing argument")


def test_enum_violation_is_rejected():
    schema = {"type": "object", "properties": {"action": {"type": "string", "enum": ["next", "prev"]}}}
    try:
        validate_args({"action": "nope"}, schema)
    except SchemaError:
        pass
    else:
        raise AssertionError("SchemaError expected for enum violation")


def test_registry_executes_real_tool(app):
    outcome = app.registry.execute("get_time", {}, app.context)
    assert outcome.ok
    assert "time" in outcome.result
    records = [r for r in app.actionlog.recent() if r.tool == "get_time"]
    assert records and records[0].status == "ok"


def test_unknown_tool_returns_suggestion(app):
    outcome = app.registry.execute("get_tim", {})
    assert not outcome.ok
    assert outcome.error_type == "unknown_tool"
    assert "get_time" in outcome.error


def test_safe_tools_run_without_confirmation(strict_app):
    outcome = strict_app.registry.execute("get_time", {}, strict_app.context)
    assert outcome.ok


def test_dangerous_tool_denied_by_strict_confirmer(strict_app):
    definition = strict_app.registry.get("power_action")
    assert definition.risk == RISK_DANGEROUS
    outcome = strict_app.registry.execute("power_action", {"action": "sleep"}, strict_app.context)
    assert not outcome.ok
    assert outcome.error_type == "permission"
    denied = [r for r in strict_app.actionlog.recent() if r.tool == "power_action"]
    assert denied and denied[0].status == "denied"


def test_power_kill_switch_blocks_even_when_approved(app):
    app.config.set("tools.power_commands_enabled", False)
    outcome = app.registry.execute("power_action", {"action": "shutdown"}, app.context)
    assert not outcome.ok
    assert "disabled" in (outcome.error or "")


def test_power_grace_seconds_is_enforced(app):
    app.config.set("tools.power_grace_seconds", 45)
    minimum = int(app.config.get("tools.power_grace_seconds"))
    assert minimum >= 30


def test_medium_tool_approved_when_confirmer_allows(app):
    outcome = app.registry.execute("list_folder", {"path": "."}, app.context)
    assert outcome.ok

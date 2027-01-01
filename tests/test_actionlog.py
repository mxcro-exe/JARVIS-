import os


def test_action_log_records_everything(app):
    app.registry.execute("get_time", {}, app.context)
    app.registry.execute("get_tim", {})
    app.registry.execute("power_action", {"action": "sleep"}, app.context)
    records = app.actionlog.recent()
    assert {r.tool for r in records} >= {"get_time", "power_action"}
    by_tool = {}
    for record in records:
        by_tool.setdefault(record.tool, record)
    assert by_tool["get_time"].status == "ok"
    assert by_tool["power_action"].status in ("ok", "denied")
    for record in records:
        assert record.ts and record.risk is not None


def test_action_log_contents(app):
    app.registry.execute("get_time", {}, app.context)
    record = app.actionlog.recent()[0]
    assert record.tool == "get_time"
    assert record.args == {}
    assert record.result and "time" in record.result
    assert record.approval == "auto-safe"


def test_undo_move(app, tmp_path):
    source = tmp_path / "a.txt"
    source.write_text("hello", encoding="utf-8")
    dest_dir = tmp_path / "dest"
    dest_dir.mkdir()
    outcome = app.registry.execute("move_path", {"src": str(source), "dst": str(dest_dir)}, app.context)
    assert outcome.ok
    assert (dest_dir / "a.txt").exists()
    assert not source.exists()
    undo = app.actionlog.undo()
    assert undo["ok"]
    assert source.exists() and not (dest_dir / "a.txt").exists()


def test_undo_last_tool(app, tmp_path):
    source = tmp_path / "b.txt"
    source.write_text("world", encoding="utf-8")
    dest_dir = tmp_path / "dest2"
    dest_dir.mkdir()
    app.registry.execute("move_path", {"src": str(source), "dst": str(dest_dir)}, app.context)
    outcome = app.registry.execute("undo_last_action", {}, app.context)
    assert outcome.ok
    assert source.exists()

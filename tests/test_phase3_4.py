"""Tests for Phase 3 (system/planner) and Phase 4 (connectivity/router/web/memory)."""
from __future__ import annotations

import os

from jarvis.brain.connectivity import ConnectivityMonitor
from jarvis.brain.memory import MemoryStore
from jarvis.brain.planner import StepPlanner
from jarvis.brain.router import QueryRouter


def test_step_planner_executes_and_verifies_files(app, tmp_path):
    target = tmp_path / "hello.txt"
    planner = StepPlanner(app.registry, app.context)
    report = planner.run([
        {"tool": "create_file", "args": {"path": str(target), "content": "vanakkam"}, "verify": {"file_exists": str(target)}},
        {"tool": "read_file", "args": {"path": str(target)}},
    ])
    assert report.ok is True
    assert report.completed_steps == 2
    assert os.path.isfile(target)


def test_step_planner_stops_on_permission_denial(strict_app, tmp_path):
    target = tmp_path / "blocked.txt"
    planner = StepPlanner(strict_app.registry, strict_app.context)
    report = planner.run([
        {"tool": "create_file", "args": {"path": str(target), "content": "nope"}},
        {"tool": "get_time", "args": {}},
    ])
    assert report.ok is False
    assert report.completed_steps == 0
    assert len(report.steps) == 1


def test_query_router_modes(app):
    router = QueryRouter(app.config, available_models_fn=lambda: ["qwen3:4b", "qwen3:8b"])
    cmd = router.route("set volume 40", online=True)
    assert cmd.route == "command"
    assert cmd.model == "qwen3:4b"

    web_off = router.route("Indiraiku Chennai weather enna?", online=False)
    assert web_off.route == "web"
    assert web_off.needs_web is True
    assert "offline" in web_off.offline_notice.lower()

    comp = router.route("Please analyze and compare this system architecture step by step", online=True)
    assert comp.route == "complex"
    assert comp.model == "qwen3:8b"
    assert comp.think is True


def test_memory_hybrid_cosine_retrieval(app):
    store = MemoryStore(app.db)
    store.add("My favorite coffee is filter kaapi", kind="preference")
    store.add("I live in Chennai", kind="fact")
    hits = store.relevant("what coffee do I like?")
    assert hits and "kaapi" in hits[0]["text"]


def test_calculate_convert_tool(app):
    r1 = app.registry.execute("calculate_convert", {"expression": "12 * 5 + 4"}, app.context)
    assert r1.ok and r1.result["result"] == 64
    r2 = app.registry.execute("calculate_convert", {"expression": "100 c to f"}, app.context)
    assert r2.ok and r2.result["result"] == 212.0


def test_web_search_fails_gracefully_when_offline(app):
    app.context.extras["connectivity"] = type("FakeNet", (), {"is_online": lambda self: False})()
    out = app.registry.execute("web_search", {"query": "python 3.11"}, app.context)
    assert not out.ok
    assert "offline" in (out.error or "").lower()
    assert ConnectivityMonitor is not None

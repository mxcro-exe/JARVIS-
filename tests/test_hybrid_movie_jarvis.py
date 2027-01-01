"""Tests for Hybrid Cloud/Local LLM, Tanglish prompts, screen vision, and upgraded HUD/Wizard."""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import httpx

from jarvis.brain.llm import ChatResult, CloudLLM, HybridLLM, LLMError
from jarvis.brain.prompts import build_system_prompt
from jarvis.core.app import build_app
from jarvis.core.permissions import AutoApproveConfirmer


def test_system_prompt_has_no_echo_poison_and_guides_tanglish():
    prompt = build_system_prompt(
        assistant_name="JARVIS",
        mode="friend",
        persona_extra="",
        memory_block="",
        online=True,
        now_str="Wed 09 Dec 2026 13:30",
    )
    assert "ippudu time enna" not in prompt.lower()
    assert "small local model" not in prompt.lower()
    assert "[get_time" not in prompt.lower()
    assert "ena pandra" in prompt.lower()
    assert "unala enalam panna mudium" in prompt.lower()


def test_cloud_llm_chat_stream_tool_calls_and_vision(tmp_path):
    img = tmp_path / "screen.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")

    captured_requests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append(body)
        if body.get("stream"):
            sse = (
                'data: {"model":"gemini-2.5-flash","choices":[{"delta":{"tool_calls":[{"index":0,"function":{"name":"get_system_status","arguments":"{\\"quick\\": "}}]}}]}\n\n'
                'data: {"model":"gemini-2.5-flash","choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"true}"}}]}}]}\n\n'
                'data: [DONE]\n\n'
            ).encode("utf-8")
            return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})
        return httpx.Response(
            200,
            json={
                "model": "gemini-2.5-flash",
                "choices": [{"message": {"content": "Screen looks clear, sir."}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 6},
            },
        )

    transport = httpx.MockTransport(handler)
    cloud = CloudLLM(
        provider="gemini",
        model="gemini-2.5-flash",
        api_key="test-key-123",
        transport=transport,
    )
    assert cloud.is_available()
    assert cloud.supports_vision

    stream_events = list(
        cloud.stream_chat(
            [{"role": "user", "content": "check pc status and inspect", "images": [str(img)]}],
            tools=[{"type": "function", "function": {"name": "get_system_status", "parameters": {"type": "object", "properties": {}}}}],
        )
    )
    done_ev = [e for e in stream_events if e.get("type") == "done"][0]
    assert done_ev["result"].tool_calls == [{"name": "get_system_status", "arguments": {"quick": True}}]

    # Verify multimodal image attachment was encoded for vision model
    sent_user = captured_requests[0]["messages"][0]
    assert isinstance(sent_user["content"], list)
    assert any(p.get("type") == "image_url" for p in sent_user["content"])

    # Follow-up tool output correlation -> final text
    res2 = cloud.chat([
        {"role": "user", "content": "check"},
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "get_system_status", "arguments": {}}}]},
        {"role": "tool", "tool_name": "get_system_status", "content": '{"ok": true}'},
    ])
    assert res2.content == "Screen looks clear, sir."
    assert captured_requests[1]["messages"][-1]["tool_call_id"] == "call_0"


def test_hybrid_llm_failover_between_cloud_and_local():
    class _Conn:
        online = True

        def is_online(self):
            return self.online

    class _FakeLocal:
        model = "qwen2.5:1.5b"

        def is_available(self):
            return True

        def list_models(self):
            return ["qwen2.5:1.5b"]

        def chat(self, messages, tools=None, think=None):
            return ChatResult(content="local reply", model=self.model)

        def stream_chat(self, messages, tools=None, think=None):
            res = ChatResult(content="local stream", model=self.model)
            yield {"type": "delta", "content": "local stream"}
            yield {"type": "done", "result": res, "content_parts": "local stream"}

    def cloud_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="upstream busy")

    cloud = CloudLLM(provider="groq", api_key="gsk_test", transport=httpx.MockTransport(cloud_handler))
    conn = _Conn()
    hybrid = HybridLLM(cloud=cloud, local=_FakeLocal(), connectivity=conn, mode="hybrid")
    assert hybrid.backend_kind == "cloud"
    assert "[CLOUD:GROQ]" in hybrid.badge_text

    # When cloud fails in hybrid mode, falls back cleanly to local Ollama
    out = hybrid.chat([{"role": "user", "content": "hi"}])
    assert out.content == "local reply"
    assert "503" in hybrid.last_fallback_reason

    # When offline, skips cloud immediately
    conn.online = False
    assert hybrid.backend_kind == "ollama"
    assert "[LOCAL]" in hybrid.badge_text
    assert hybrid.stream_chat([{"role": "user", "content": "hi"}]) is not None


def test_agent_local_tanglish_guard_vs_cloud_freedom(tmp_path):
    app = build_app(data_dir=str(tmp_path / "data"), mock=False, confirmer=AutoApproveConfirmer(), with_plugins=False)
    try:
        # Simulate local Ollama fallback without Cloud key
        class _FakeOllama:
            model = "qwen2.5:1.5b"

            def is_available(self):
                return True

            def list_models(self):
                return ["qwen2.5:1.5b"]

            def chat(self, *a, **kw):
                raise AssertionError("Tiny local LLM should NOT be invoked on guarded Tanglish meta queries")

        app.llm = HybridLLM(cloud=CloudLLM(provider="gemini", api_key=""), local=_FakeOllama(), mode="hybrid")
        app.agent.llm = app.llm

        r1 = app.agent.handle("ena pandra")
        assert "online" in r1.text.lower()
        assert "ippudu time" not in r1.text.lower()

        r2 = app.agent.handle("unala enalam panna mudium ?")
        assert "tools" in r2.text.lower()
        assert "balasubramaniyan" not in r2.text.lower()

        r3 = app.agent.handle("nii epadi work aagura?")
        assert "hybrid" in r3.text.lower()

        r4 = app.agent.handle("thapa answer pandar nii")
        assert "apologies" in r4.text.lower() or "misread" in r4.text.lower()

        # When Cloud IS active, requests go straight to Cloud without overwriting model name
        def ok_handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            assert body["model"] == "gemini-2.5-flash"
            return httpx.Response(
                200,
                json={"model": "gemini-2.5-flash", "choices": [{"message": {"content": "Monitoring diagnostics cleanly, boss."}}]},
            )

        app.llm = HybridLLM(
            cloud=CloudLLM(provider="gemini", model="gemini-2.5-flash", api_key="AIzaTest", transport=httpx.MockTransport(ok_handler)),
            local=_FakeOllama(),
            mode="hybrid",
        )
        app.agent.llm = app.llm
        r_cloud = app.agent.handle("ena pandra")
        assert r_cloud.text == "Monitoring diagnostics cleanly, boss."
        assert r_cloud.model == "gemini-2.5-flash"
    finally:
        app.close()


def test_inspect_screen_and_hud_cloud_controls(app, tmp_path):
    from PySide6.QtWidgets import QApplication
    from jarvis.ui.hologram import HologramWindow
    from jarvis.ui.wizard import SetupWizard
    from PIL import Image

    shot = tmp_path / "shot.png"
    Image.new("RGB", (64, 64), (10, 20, 30)).save(shot)
    out = app.registry.execute("inspect_screen", {"image_path": str(shot)}, app.context)
    assert out.ok
    assert out.result["image"] == str(shot)
    assert "visible_windows" in out.result

    QApplication.instance() or QApplication([])
    app.config.config_path = str(tmp_path / "hud_cfg.yaml")
    win = HologramWindow(app)
    assert hasattr(win, "chat_speak_chk")
    assert hasattr(win, "set_brain_provider")
    assert hasattr(win, "set_cloud_provider")
    assert hasattr(win, "set_cloud_key")
    assert hasattr(win, "voice_level_bar")
    win.set_cloud_provider.setCurrentText("groq")
    assert "llama" in win.set_cloud_model.text().lower()
    win._apply_settings()
    assert app.config.get("brain.cloud.provider") == "groq"

    wiz = SetupWizard(app)
    assert hasattr(wiz, "wiz_cloud_prov")
    assert hasattr(wiz, "wiz_cloud_key")
    win.close()
    wiz.close()

"""Comprehensive tests for hidden subprocesses, PID isolation, OS permissions, COM fixes, and full feature smoke matrix."""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from jarvis.audio.tts import EdgeEngine, SapiEngine, TtsConfig
from jarvis.core.app import build_app
from jarvis.core.os_permissions import (
    SETTINGS_URIS,
    open_windows_privacy_settings,
    run_startup_permission_check,
    scan_required_permissions,
)
from jarvis.core.permissions import AutoApproveConfirmer
from jarvis.core.process import (
    ProcessTracker,
    hidden_subprocess_kwargs,
    run_hidden,
)


def test_hidden_subprocess_kwargs_windows():
    kw = hidden_subprocess_kwargs(hide_window=True, sw_hide=True, capture_output=True)
    assert kw["stdin"] == subprocess.DEVNULL
    assert kw["stdout"] == subprocess.PIPE
    assert kw["stderr"] == subprocess.PIPE
    if os.name == "nt":
        assert kw["creationflags"] == subprocess.CREATE_NO_WINDOW
        si = kw["startupinfo"]
        assert (si.dwFlags & subprocess.STARTF_USESHOWWINDOW) != 0
        assert si.wShowWindow == subprocess.SW_HIDE

    kw_gui = hidden_subprocess_kwargs(hide_window=True, sw_hide=False, capture_output=False)
    if os.name == "nt":
        assert kw_gui["creationflags"] == subprocess.CREATE_NO_WINDOW
        assert "startupinfo" not in kw_gui


def test_run_hidden_executes_without_window():
    proc = run_hidden([sys.executable, "-c", "print('jarvis-hidden-ok')"], timeout=10)
    assert proc.returncode == 0
    assert "jarvis-hidden-ok" in proc.stdout


def test_process_tracker_strict_pid_isolation():
    tracker = ProcessTracker()
    # External unmanaged process (simulates user's own app/terminal — JARVIS must NEVER touch it)
    ext_kw = hidden_subprocess_kwargs(hide_window=True, sw_hide=True, capture_output=True)
    ext_proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], **ext_kw)
    try:
        child_a = tracker.popen_hidden(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            label="unit-child-a",
        )
        child_b = tracker.popen_hidden(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            label="unit-child-b",
        )

        pids = tracker.tracked_pids()
        assert child_a.pid in pids and child_b.pid in pids
        assert ext_proc.pid not in pids

        # Refuses to terminate any PID not spawned by this tracker
        assert tracker.terminate_pid(ext_proc.pid) is False
        assert ext_proc.poll() is None

        # Terminating child_a leaves child_b and external process untouched
        assert tracker.terminate_pid(child_a.pid) is True
        assert child_a.poll() is not None
        assert child_b.poll() is None
        assert ext_proc.poll() is None

        # cleanup_all kills only remaining JARVIS child_b
        cleaned = tracker.cleanup_all()
        assert cleaned >= 1
        assert child_b.poll() is not None
        assert tracker.tracked_pids() == {}
        assert ext_proc.poll() is None
    finally:
        if ext_proc.poll() is None:
            ext_proc.terminate()
            try:
                ext_proc.wait(timeout=2)
            except Exception:
                ext_proc.kill()


def test_app_close_idempotent_and_cleans_only_own_children(tmp_path):
    inst = build_app(data_dir=str(tmp_path / "data"), mock=True, confirmer=AutoApproveConfirmer(), with_plugins=False)
    tracker = inst.context.extras["processes"]
    child = tracker.popen_hidden([sys.executable, "-c", "import time; time.sleep(30)"], label="app-child")
    assert child.poll() is None
    inst.close()
    assert child.poll() is not None
    # Closing twice must remain safe/idempotent
    inst.close()


def test_close_app_protects_self_and_critical_windows_procs(app, monkeypatch):
    import psutil

    killed = []

    class FakeProc:
        def __init__(self, pid: int, name: str):
            self.info = {"pid": pid, "name": name}

        def terminate(self):
            killed.append(self.info["pid"])

        def wait(self, timeout=None):
            return 0

        def kill(self):
            killed.append(self.info["pid"])

    fake_list = [
        FakeProc(os.getpid(), "python.exe"),
        FakeProc(4, "System"),
        FakeProc(888, "csrss.exe"),
        FakeProc(999991, "notepad.exe"),
    ]
    monkeypatch.setattr(psutil, "process_iter", lambda attrs=None: fake_list)

    out_csrss = app.registry.execute("close_app", {"name": "csrss"}, app.context)
    assert not out_csrss.ok

    out_self = app.registry.execute("close_app", {"name": "python"}, app.context)
    assert not out_self.ok

    out_note = app.registry.execute("close_app", {"name": "notepad"}, app.context)
    assert out_note.ok
    assert killed == [999991]


def test_os_permissions_scan_startup_dedup_and_tools(app, monkeypatch, caplog):
    report = scan_required_permissions(app.config, request_os_prompts=False, probe_camera=False)
    ids = {c["id"] for c in report["checks"]}
    assert {
        "storage",
        "microphone",
        "camera",
        "notifications",
        "admin_rights",
        "credential_vault",
        "network_and_services",
    }.issubset(ids)

    # Simulate one denied OS permission to verify logging + one-time alert deduplication
    fake_denied_report = {
        "checks": [
            {
                "id": "camera",
                "name": "Camera / Webcam Privacy",
                "required_by": ["gesture_mode_on"],
                "status": "denied",
                "ok": False,
                "optional": True,
                "detail": "Simulated deny",
                "fix_steps": "Enable Camera privacy access.",
                "settings_uri": SETTINGS_URIS["camera"],
            },
            {
                "id": "storage",
                "name": "File & Folder Access",
                "required_by": ["database"],
                "status": "granted",
                "ok": True,
                "optional": False,
                "detail": "OK",
                "fix_steps": "",
                "settings_uri": "",
            },
        ],
        "passed": ["storage"],
        "warnings": [],
        "denied": ["camera"],
        "all_required_ok": True,
    }
    monkeypatch.setattr(
        "jarvis.core.os_permissions.scan_required_permissions",
        lambda *a, **kw: fake_denied_report,
    )

    alerts = []
    app.bus.subscribe("alert", alerts.append)
    with caplog.at_level(logging.INFO, logger="jarvis.core.permissions_os"):
        run_startup_permission_check(app, request_os_prompts=False, emit_alert=True)
        run_startup_permission_check(app, request_os_prompts=False, emit_alert=True)

    assert len(alerts) == 1
    assert alerts[0]["kind"] == "permissions"
    assert "[PERM SELF-CHECK]" in caplog.text

    # Tool wrappers
    out_check = app.registry.execute("check_os_permissions", {"probe_camera": False}, app.context)
    assert out_check.ok and isinstance(out_check.result, dict) and "checks" in out_check.result

    opened_uris = []
    monkeypatch.setattr(os, "startfile", lambda uri: opened_uris.append(uri), raising=False)
    out_open = app.registry.execute("open_permission_settings", {"area": "microphone"}, app.context)
    assert out_open.ok
    if os.name == "nt":
        assert opened_uris == [SETTINGS_URIS["microphone"]]

    out_bad = app.registry.execute("open_permission_settings", {"area": "invalid_area"}, app.context)
    assert not out_bad.ok


def test_open_windows_privacy_settings_validation():
    with pytest.raises(ValueError):
        open_windows_privacy_settings("nonexistent")


def test_sapi_com_init_and_edge_hidden_tracker(monkeypatch, tmp_path):
    calls = []
    fake_pythoncom = SimpleNamespace(CoInitialize=lambda: calls.append(threading.get_ident()))
    monkeypatch.setitem(sys.modules, "pythoncom", fake_pythoncom)

    t = threading.Thread(target=SapiEngine._com_init)
    t.start()
    t.join()
    assert len(calls) == 1

    edge = EdgeEngine(TtsConfig(engine="edge"))
    dummy_mp3 = tmp_path / "test.mp3"
    dummy_mp3.write_bytes(b"ID3")
    spawned_labels = []

    class FakeTracker:
        def popen_hidden(self, argv, **kw):
            spawned_labels.append((kw.get("label"), kw.get("hide_window"), kw.get("sw_hide")))
            return SimpleNamespace(pid=424242, poll=lambda: 0)

        def terminate_pid(self, pid, timeout=1.0):
            return True

    monkeypatch.setattr("jarvis.core.process.get_global_process_tracker", lambda: FakeTracker())
    edge._play_async(str(dummy_mp3))
    assert spawned_labels == [("edge-tts-player", True, True)]
    edge.stop()


def test_full_feature_smoke_matrix(tmp_path, monkeypatch):
    """End-to-end execution check across every major JARVIS feature domain."""
    app = build_app(
        data_dir=str(tmp_path / "data"),
        mock=True,
        confirmer=AutoApproveConfirmer(),
        with_plugins=True,
    )
    try:
        app.config.set("tools.screenshot_dir", str(tmp_path / "shots"))

        # 1. Core time, memory, clipboard, usage, system status, alerts
        assert app.registry.execute("get_time", {}, app.context).ok
        assert app.registry.execute("remember_fact", {"fact": "Unit test user builds Jarvis"}, app.context).ok
        assert app.registry.execute("list_memories", {}, app.context).ok
        assert app.registry.execute("get_system_status", {}, app.context).ok
        assert app.registry.execute("system_performance_report", {}, app.context).ok
        assert app.registry.execute("get_alerts_status", {}, app.context).ok
        assert app.registry.execute("configure_alerts", {"battery_thresholds": [20]}, app.context).ok
        assert app.registry.execute("scan_temp_files", {}, app.context).ok
        assert app.registry.execute("list_windows", {}, app.context).ok
        assert app.registry.execute("list_running_apps", {}, app.context).ok
        assert app.registry.execute("usage_summary", {"days": 7}, app.context).ok

        # 2. Clipboard read/history
        assert app.registry.execute("clipboard_read", {}, app.context).ok
        assert app.registry.execute("clipboard_history_list", {}, app.context).ok

        # 3. Screenshot & offline OCR tool (handle headless sessions cleanly + verify PNG save & OCR)
        from PIL import Image

        shot = app.registry.execute("take_screenshot", {}, app.context)
        if not shot.ok:
            # Non-interactive/locked Windows sessions disallow BitBlt; verify full save path with mock grab
            assert "screenshot failed" in (shot.error or "").lower()
            monkeypatch.setattr(
                "jarvis.tools.system_tools._grab_screen_image",
                lambda: Image.new("RGB", (64, 32), color=(20, 40, 60)),
            )
            shot = app.registry.execute("take_screenshot", {}, app.context)
        assert shot.ok and os.path.isfile(shot.result["path"])
        bad_ocr = app.registry.execute("ocr_screen", {"image_path": str(tmp_path / "missing.png")}, app.context)
        assert not bad_ocr.ok

        sample_png = tmp_path / "sample.png"
        Image.new("RGB", (120, 40), color=(255, 255, 255)).save(sample_png)
        ocr_out = app.registry.execute("ocr_screen", {"image_path": str(sample_png)}, app.context)
        assert ocr_out.ok and "text" in ocr_out.result

        # 4. Daily productivity: todo, notes, reminders, drafts
        todo = app.registry.execute("todo_add", {"text": "Verify build"}, app.context)
        assert todo.ok
        assert app.registry.execute("todo_list", {}, app.context).ok
        assert app.registry.execute("todo_done", {"todo_id": todo.result["id"]}, app.context).ok
        assert app.registry.execute("quick_note_add", {"title": "QA", "content": "All green"}, app.context).ok
        assert app.registry.execute("quick_note_list", {}, app.context).ok
        rem = app.registry.execute("set_reminder", {"message": "Break", "when": "in 5 minutes"}, app.context)
        assert rem.ok
        assert app.registry.execute("list_reminders", {}, app.context).ok
        assert app.registry.execute("complete_reminder", {"reminder_id": rem.result["id"]}, app.context).ok
        draft = app.registry.execute("draft_email", {"to": "a@example.com", "subject": "Hi", "body": "Test"}, app.context)
        assert draft.ok and draft.result["sent"] is False and isinstance(draft.result["draft"], dict)

        # 5. Gestures tools (status & calibrate without hardware camera lock)
        assert app.registry.execute("gesture_status", {}, app.context).ok
        assert app.registry.execute("gesture_calibrate", {"sensitivity": 1.4}, app.context).ok

        # 6. Plugins loaded
        assert app.registry.execute("roll_dice", {"sides": 6}, app.context).ok
        assert app.registry.execute("flip_coin", {}, app.context).ok
        assert app.registry.execute("echo_word", {"word": "jarvis", "times": 2}, app.context).ok

        # 7. Comms notifications (mock hidden PowerShell response -> clean parse, no hang)
        monkeypatch.setattr(
            "jarvis.core.process.run_hidden",
            lambda *a, **kw: subprocess.CompletedProcess(a[0], 0, stdout="[]", stderr=""),
        )
        notif = app.registry.execute("read_notifications", {"limit": 5}, app.context)
        assert notif.ok
        # 8. Agent mock-mode tool loop terminates cleanly after 1 tool call (no 8x repeat bug)
        reply = app.agent.handle("what time is it?", source="test")
        assert len(reply.tool_calls) == 1
        assert reply.tool_calls[0].name == "get_time"
        assert reply.iterations == 2
        assert reply.text and "It's " in reply.text
    finally:
        app.close()


def test_wizard_and_hud_permission_and_gesture_hooks(app, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from jarvis.ui.wizard import SetupWizard
    from jarvis.ui.hologram import HologramWindow

    qt_app = QApplication.instance() or QApplication([])
    assert qt_app is not None

    wiz = SetupWizard(app)
    assert hasattr(wiz, "perm_status")
    wiz._run_setup_script("does_not_exist.ps1", wiz.ollama_status)
    assert "Could not find" in wiz.ollama_status.text()
    wiz.close()

    hud = HologramWindow(app)
    states = []
    hud.hw_indicators_changed.connect(lambda mic, cam: states.append((mic, cam)))
    hud._on_gesture_error({"message": "Webcam busy"})
    assert (None, False) in states
    assert "Camera error:" in hud.gesture_preview.text()
    hud.close()


def test_mock_llm_single_tool_turn_and_summary(app):
    res = app.agent.handle("what time is it?", source="test")
    assert len(res.tool_calls) == 1
    assert res.tool_calls[0].name == "get_time"
    assert res.iterations == 2
    assert "It's " in res.text


def test_frameserver_disabled_detection(monkeypatch):
    from jarvis.core import os_permissions

    monkeypatch.setattr(os_permissions, "is_frameserver_disabled", lambda: True)
    monkeypatch.setattr(os_permissions, "_read_consent_store", lambda cap: "granted")
    chk = os_permissions._check_camera(probe_device=False)
    assert chk["ok"] is False
    assert chk["status"] == "denied"
    assert "FrameServer" in chk["detail"]
    assert "Set-Service" in chk["fix_steps"]


def test_piper_speak_uses_wave_writer_and_router_fallback(tmp_path, monkeypatch):
    import wave
    import winsound
    from jarvis.audio.tts import PiperEngine, SapiEngine, TTSRouter, TtsConfig

    eng = PiperEngine(TtsConfig(engine="piper", model_dir=str(tmp_path)))
    seen_types = []

    class FakePiperVoice:
        def synthesize_wav(self, text, wav_file, syn_config=None):
            seen_types.append(type(wav_file))
            assert isinstance(wav_file, wave.Wave_write)
            wav_file.setframerate(16000)
            wav_file.setsampwidth(2)
            wav_file.setnchannels(1)
            wav_file.writeframes(b"\x00\x00" * 160)

    eng._voice = FakePiperVoice()
    monkeypatch.setattr(eng, "ensure_installed", lambda download=True: None)
    monkeypatch.setattr(winsound, "PlaySound", lambda *a, **kw: None)
    eng.speak("Hello Jarvis")
    eng.stop()
    assert seen_types == [wave.Wave_write]

    # Router falls back cleanly on unexpected runtime errors from Piper/Edge
    router = TTSRouter(TtsConfig(engine="piper"))
    bad_engine = SimpleNamespace(name="piper", speak=lambda t: (_ for _ in ()).throw(RuntimeError("boom")))
    sapi_called = []
    monkeypatch.setattr(router, "ensure_engine", lambda lang="": bad_engine)
    monkeypatch.setattr(SapiEngine, "__init__", lambda self, cfg: None)
    monkeypatch.setattr(SapiEngine, "speak", lambda self, txt: sapi_called.append(txt))
    router.speak("Fallback check")
    assert sapi_called == ["Fallback check"]


def test_whisper_silence_returns_empty_without_hallucination(monkeypatch):
    import numpy as np
    from jarvis.audio.stt import SttConfig, WhisperSTT

    stt = WhisperSTT(SttConfig())
    called = []
    stt._model = SimpleNamespace(transcribe=lambda *a, **kw: called.append(True))
    res = stt.transcribe(np.zeros(16000, dtype=np.int16))
    assert res.text == ""
    assert res.confidence == 0.0
    assert called == []


def test_logger_closes_file_handler_cleanly(tmp_path):
    import shutil

    d = tmp_path / "log_lock_check"
    inst = build_app(data_dir=str(d), mock=True, confirmer=AutoApproveConfirmer(), with_plugins=False)
    inst.logger.info("hello log")
    inst.close()
    shutil.rmtree(d)
    assert not d.exists()


def test_network_check_detects_missing_ollama_model(monkeypatch, tmp_path):
    import contextlib
    import io
    import json as _json
    import socket
    import urllib.request
    from jarvis.core.config import Config
    from jarvis.core.os_permissions import _check_network_services

    cfg = Config(data_dir=str(tmp_path / "data"), overrides={"brain": {"dry_run": False, "model": "qwen3:4b"}})
    monkeypatch.setattr(socket, "create_connection", lambda addr, timeout=1.0: contextlib.nullcontext())
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda url, timeout=1.0: contextlib.nullcontext(io.BytesIO(_json.dumps({"models": []}).encode("utf-8"))),
    )
    res = _check_network_services(cfg)
    assert res["ollama_up"] is True
    assert res["ollama_model_ready"] is False
    assert res["status"] == "warning"
    assert "qwen3:4b" in res["detail"]


def test_voice_session_dispatch_error_does_not_crash_worker(app, monkeypatch):
    from jarvis.audio.pipeline import VoiceSession

    events = []
    sess = VoiceSession(app, on_event=events.append)
    monkeypatch.setattr(sess, "_speak", lambda *a, **kw: None)
    monkeypatch.setattr(app.agent, "handle", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("model not found")))
    sess._dispatch("what time is it")
    assert any(e.get("type") == "error" and "model not found" in e.get("message", "") for e in events)


def test_qwen3_think_stripping_stream_and_num_predict(monkeypatch):
    from jarvis.brain.llm import OllamaLLM, _strip_thinking

    assert _strip_thinking("<think>internal notes</think>\n\nHello!") == "Hello!"
    assert _strip_thinking("rambling thought...\n</think>\n\nCurrent time: 15:10") == "Current time: 15:10"
    assert _strip_thinking("<think>unclosed run...") == ""

    fake_ollama = SimpleNamespace(chat=lambda **kw: {"message": {"content": "ok"}})
    monkeypatch.setitem(sys.modules, "ollama", fake_ollama)
    llm = OllamaLLM(model="qwen3:4b", num_ctx=4096, max_output_tokens=1024, think=False)
    kw = llm._base_kwargs(tools=None, think=False)
    assert kw["options"]["num_predict"] == 1024
    assert kw["options"]["repeat_penalty"] == 1.1
    assert kw["options"]["num_ctx"] == 4096

    # Simulate Qwen3 stream returning preamble + </think> + real answer
    chunks = [
        {"message": {"content": "Okay, user said hi. "}, "done": False},
        {"message": {"content": "Let me reply.\n</think>\n\nVanakkam"}, "done": False},
        {"message": {"content": " boss!"}, "done": True, "model": "qwen3:4b"},
    ]
    llm._client = SimpleNamespace(chat=lambda **kw: iter(chunks))
    events = list(llm.stream_chat([{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}], think=False))
    streamed = "".join(ev["content"] for ev in events if ev["type"] == "delta")
    assert streamed == "Vanakkam boss!"
    assert events[-1]["type"] == "done"
    assert events[-1]["result"].content == "Vanakkam boss!"

    # Simulate truncated Qwen3 thinking hitting token budget without </think>
    trunc_chunks = [
        {"message": {"content": "Okay, let me think for a long time..."}, "done": True, "done_reason": "length", "model": "qwen3:4b"},
    ]
    llm._client = SimpleNamespace(chat=lambda **kw: iter(trunc_chunks))
    trunc_ev = list(llm.stream_chat([{"role": "user", "content": "hi"}], think=False))
    assert "cut off before answering" in trunc_ev[-1]["result"].content
    assert "let me think" not in trunc_ev[-1]["result"].content


def test_android_flashlight_never_taps_flight_mode(tmp_path):
    from jarvis.core.app import build_app
    from jarvis.tools.android.adb_client import AdbConnectionManager

    commands = []
    qs_xml_only_flight = (
        '<hierarchy><node text="Flight mode" content-desc="Flight mode" clickable="true" '
        'bounds="[50,200][250,350]" /></hierarchy>'
    )
    qs_xml_both = (
        '<hierarchy>'
        '<node text="Flight mode" content-desc="Flight mode" clickable="true" bounds="[50,200][250,350]" />'
        '<node text="Flashlight" content-desc="Flashlight" clickable="true" bounds="[300,200][500,350]" />'
        '</hierarchy>'
    )

    state = {"xml": qs_xml_only_flight}

    def runner(argv, timeout=15):
        commands.append(list(argv))
        joined = " ".join(argv)
        if "devices" in argv:
            return subprocess.CompletedProcess(argv, 0, stdout="List of devices attached\nEMU1\tdevice\n", stderr="")
        if "set-torch-mode" in joined:
            return subprocess.CompletedProcess(argv, 0, stdout="Unknown command", stderr="")
        if "cat /sdcard/jarvis_ui.xml" in joined:
            return subprocess.CompletedProcess(argv, 0, stdout=state["xml"], stderr="")
        if "dumpsys window" in joined:
            return subprocess.CompletedProcess(argv, 0, stdout="mCurrentFocus=Window{SystemUI}", stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    app = build_app(data_dir=str(tmp_path / "data"), mock=True, confirmer=AutoApproveConfirmer(), with_plugins=False)
    try:
        mgr = AdbConnectionManager(app.config, app.db, bus=app.bus, runner=runner)
        mgr.adb_path = lambda: "adb.exe"  # type: ignore[method-assign]
        app.context.extras["android"] = mgr

        # 1. When only "Flight mode" is visible, flashlight MUST fail safely instead of tapping Flight mode!
        out1 = app.registry.execute("android_setting", {"setting": "flashlight", "value": "on"}, app.context)
        assert not out1.ok
        assert "flashlight" in (out1.error or "").lower()
        assert any("statusbar expand-settings" in " ".join(c) for c in commands)
        assert any("statusbar collapse" in " ".join(c) for c in commands)
        assert not any("input tap 150 275" in " ".join(c) for c in commands)

        # 2. When both "Flight mode" and "Flashlight" are visible, it MUST tap ONLY Flashlight (400, 275)!
        commands.clear()
        state["xml"] = qs_xml_both
        out2 = app.registry.execute("android_setting", {"setting": "flashlight", "value": "on"}, app.context)
        assert out2.ok
        assert any("input tap 400 275" in " ".join(c) for c in commands)
        assert not any("input tap 150 275" in " ".join(c) for c in commands)
    finally:
        app.close()


def test_tts_router_uses_natural_british_and_tamil_voices_online():
    from jarvis.audio.tts import EdgeEngine, TTSRouter, TtsConfig

    cfg = TtsConfig()
    router = TTSRouter(cfg, online=True)
    eng_en = router.ensure_engine("")
    assert isinstance(eng_en, EdgeEngine)
    assert eng_en.voice == "en-GB-RyanNeural"

    eng_ta = router.ensure_engine("ta")
    assert isinstance(eng_ta, EdgeEngine)
    assert eng_ta.voice == "ta-IN-ValluvarNeural"


def test_agent_fast_path_and_ergonomic_gesture_defaults(tmp_path):
    from jarvis.brain.agent import Agent
    from jarvis.brain.memory import MemoryStore
    from jarvis.tools.gesture_controller import GestureConfig

    assert GestureConfig().active_region == (0.30, 0.42, 0.72, 0.76)

    app = build_app(data_dir=str(tmp_path / "data"), mock=True, confirmer=AutoApproveConfirmer(), with_plugins=False)
    try:
        app.config.set("brain.dry_run", False)
        llm_calls = []

        class SpyOllama:
            model = "qwen2.5:1.5b"

            def list_models(self):
                return ["qwen2.5:1.5b", "qwen3:4b"]

            def chat(self, messages, tools=None, think=None):
                llm_calls.append((len(tools or []), messages[-1]["content"]))
                from jarvis.brain.llm import ChatResult

                return ChatResult(content="Gravity keeps planets in orbit.", model=self.model)

        agent = Agent(SpyOllama(), app.registry, MemoryStore(app.db), app.config, app.context)

        # 1. Greeting hits fast-path with 0 LLM calls
        r_hi = agent.handle("hi")
        assert r_hi.model == "fast-path" and "At your service" in r_hi.text
        assert llm_calls == []

        # 2. Direct tool command hits fast-path + real tool execution with 0 LLM calls
        r_time = agent.handle("what time is it?")
        assert r_time.model == "fast-path" and r_time.tool_calls[0].name == "get_time"
        assert llm_calls == []

        # 3. General open question goes to LLM cleanly with 0 bloated tool schemas
        r_open = agent.handle("explain how gravity works")
        assert "orbit" in r_open.text
        assert llm_calls == [(0, "explain how gravity works")]
    finally:
        app.close()

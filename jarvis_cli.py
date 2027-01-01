#!/usr/bin/env python3
"""JARVIS Phase 1 CLI - text brain with tool calling, permissions and action log.

Examples:
    python jarvis_cli.py --mock --once "set volume 40"
    python jarvis_cli.py
    python jarvis_cli.py --model qwen3:8b
    python jarvis_cli.py --tools
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

BANNER = r"""
      _   ___   ___  ___ ___
     | | / _ \ / _ \| _ \ _ \
     | || (_) | (_) |   /\_) |
  _  | |\__, |\__, || |\__, |
 | |_| |  / /   / / | |_| |
  \___/  /_/   /_/  |_| /_/
  Desktop AI Assistant - Full Local PC & Android Suite
"""

COLORS = {
    "reset": "\033[0m", "dim": "\033[2m", "bold": "\033[1m",
    "cyan": "\033[36m", "green": "\033[32m", "yellow": "\033[33m",
    "red": "\033[31m", "magenta": "\033[35m", "blue": "\033[34m",
}
RISK_COLOR = {"safe": "green", "medium": "yellow", "dangerous": "red"}


def enable_ansi() -> bool:
    if os.name != "nt":
        return True
    if os.environ.get("NO_COLOR"):
        return False
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_ulong()
        kernel32.GetConsoleMode(handle, ctypes.byref(mode))
        kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        return True
    except Exception:
        return os.environ.get("WT_SESSION") is not None or os.environ.get("TERM") is not None


_ANSI_OK = enable_ansi()


def c(text: str, color: str | None = None, bold: bool = False) -> str:
    if not _ANSI_OK or color is None:
        return text
    codes = []
    if bold:
        codes.append(COLORS["bold"])
    codes.append(COLORS.get(color, ""))
    return "".join(codes) + text + COLORS["reset"]


def print_help() -> None:
    print(c("\nType a command in English, Tamil or Tanglish. Slash commands:\n", "cyan"))
    for line in [
        "/help              show this help",
        "/tools             list every tool the LLM can call (with risk tier)",
        "/model [name]      show or switch the Ollama model",
        "/think on|off      enable/disable Qwen3 thinking mode",
        "/mock on|off       switch between real LLM and the offline mock brain",
        "/voice on [mode]   start the microphone (mode: wake | always | ptt)",
        "/voice off         stop the microphone (kill switch)",
        "/voice mode <m>    switch mode while running",
        "/voice push|end    push-to-talk: start/stop capturing speech",
        "/voice test        5-second mic + Whisper self-test",
        "/voice status      voice subsystem status",
        "/say <text>        speak a line through the TTS engine",
        "/log [n]           show the last n entries of the action log",
        "/undo              undo the last reversible file action",
        "/memory            list memories (/memory add <text>, /memory forget <id>, /memory clear)",
        "/status            app status (tools, model, data dir)",
        "/reset             clear conversation history",
        "/exit              quit",
    ]:
        print("  " + line)
    print()


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="JARVIS Phase 1 CLI")
    parser.add_argument("--config", help="Path to config.yaml (default: ./config.yaml)")
    parser.add_argument("--data-dir", help="Override the data directory (db, logs)")
    parser.add_argument("--mock", action="store_true", help="Use the offline mock brain (no Ollama needed)")
    parser.add_argument("--model", help="Ollama model name (overrides config)")
    parser.add_argument("--think", choices=["on", "off"], help="Enable/disable Qwen3 thinking mode")
    parser.add_argument("--yes", action="store_true", help="Auto-approve every confirmation (logged as user-confirmed)")
    parser.add_argument("--once", help="Run a single request and exit")
    parser.add_argument("--tools", action="store_true", help="List available tools and exit")
    parser.add_argument("--no-plugins", action="store_true", help="Do not load the plugins folder")
    parser.add_argument("--voice", nargs="?", const="wake", default=None,
                        choices=["wake", "always", "ptt"], help="Start with the microphone on")
    return parser.parse_args(argv)


def make_app(args: argparse.Namespace):
    from jarvis.core.app import build_app
    from jarvis.core.permissions import AutoApproveConfirmer

    overrides: dict[str, str] = {}
    if args.model:
        overrides["brain.model"] = args.model
    if args.think:
        overrides["brain.think"] = args.think == "on"
    app = build_app(
        config_path=args.config,
        data_dir=args.data_dir,
        mock=args.mock,
        overrides=overrides or None,
        with_plugins=not args.no_plugins,
    )
    if args.yes:
        from jarvis.core.permissions import AutoApproveConfirmer as Approve

        app.permissions.confirmer = Approve()
    if args.mock and args.model is None:
        app.config.set("brain.model", app.llm.model)
    return app


def show_tools(app) -> None:
    print(c(f"\n{len(app.registry.names())} tools registered for the LLM:\n", "cyan", bold=True))
    for definition in sorted(app.registry.definitions(), key=lambda d: (d.risk, d.name)):
        badge = RISK_COLOR.get(definition.risk, "yellow")
        print(f"  {c(f'[{definition.risk:9}]', badge)} {c(definition.name, 'bold')} - {definition.description}")
    print()
    print(c("Risk tiers: [safe] runs directly  [medium] confirmed once  [dangerous] always confirmed\n", "dim"))


def show_log(app, limit: int) -> None:
    records = app.actionlog.recent(limit=limit)
    if not records:
        print(c("Action log is empty.", "dim"))
        return
    print(c(f"\nLast {len(records)} actions:\n", "cyan", bold=True))
    for record in records:
        color = "green" if record.status == "ok" else ("red" if record.status in ("denied", "error") else "yellow")
        print("  " + c(record.one_line(), color))
    print()


def handle_slash_command(app, command: str, voice=None) -> bool:
    parts = command.split(maxsplit=1)
    head = parts[0].lower()
    tail = parts[1] if len(parts) > 1 else ""
    if head in ("/help", "/?"):
        print_help()
    elif head in ("/exit", "/quit"):
        return False
    elif head == "/tools":
        show_tools(app)
    elif head == "/log":
        show_log(app, int(tail) if tail.strip().isdigit() else 15)
    elif head == "/undo":
        result = app.registry.execute("undo_last_action", {}, app.context)
        print(c("  " + (json.dumps(result.result if result.ok else {"error": result.error}, ensure_ascii=False)),
                  "green" if result.ok else "red"))
    elif head == "/memory":
        memory_command(app, tail)
    elif head == "/model":
        if tail.strip():
            app.config.set("brain.model", tail.strip())
            app.agent.llm.model = tail.strip()
            print(c(f"  Model switched to {tail.strip()}", "green"))
        else:
            print(f"  Current model: {c(str(app.config.get('brain.model')), 'bold')}")
    elif head == "/think":
        if tail.strip().lower() in ("on", "off"):
            enabled = tail.strip().lower() == "on"
            app.config.set("brain.think", enabled)
            if hasattr(app.agent.llm, "think"):
                app.agent.llm.think = enabled
            print(c(f"  Thinking mode {'on' if enabled else 'off'}", "green"))
        else:
            print(f"  Thinking mode is {'on' if app.config.get('brain.think') else 'off'} (Qwen3 /think)")
    elif head == "/mock":
        if tail.strip().lower() in ("on", "off"):
            print(c("  Mock brain switching requires a restart: rerun with/without --mock", "yellow"))
        else:
            print(f"  Mock brain: {'on' if app.config.get('brain.dry_run') else 'off'}")
    elif head == "/status":
        status = app.status()
        for key, value in status.items():
            print(f"  {c(key, 'bold')}: {value}")
    elif head == "/reset":
        app.agent.reset_history()
        print(c("  Conversation history cleared.", "dim"))
    elif head == "/voice":
        if voice is None:
            printer = make_printer()
            voice = VoiceController(app, printer)
        voice_command(app, voice, tail)
    elif head == "/say":
        if not tail.strip():
            print(c("  usage: /say <text>", "yellow"))
        else:
            say_command(app, tail.strip())
    else:
        print(c(f"  Unknown command '{command}'. /help for the list.", "red"))
    return True


def memory_command(app, tail: str) -> None:
    parts = tail.split(maxsplit=1)
    sub = parts[0].lower() if parts else "list"
    rest = parts[1] if len(parts) > 1 else ""
    if sub == "add" and rest.strip():
        entry = app.memory.add(kind="note", text=rest.strip())
        print(c(f"  Remembered #{entry['id']}: {entry['text']}", "green"))
    elif sub == "clear":
        count = app.memory.clear()
        print(c(f"  Cleared {count} memories.", "yellow"))
    elif sub == "forget" and rest.strip().isdigit():
        removed = app.memory.remove(int(rest.strip()))
        print(c(f"  Memory #{rest.strip()} removed." if removed else "  No such memory.",
                  "green" if removed else "red"))
    else:
        entries = app.memory.list()
        if not entries:
            print(c("  No memories stored yet.", "dim"))
        for entry in entries:
            print(f"  #{entry['id']} [{entry['kind']}] {entry['text']}")


def make_printer():
    state = {"line_open": False}

    def on_event(event: dict) -> None:
        kind = event.get("type")
        if kind == "tool_start":
            if state["line_open"]:
                print()
                state["line_open"] = False
            risk = event.get("risk", "safe")
            badge = RISK_COLOR.get(risk, "yellow")
            try:
                args = json.dumps(event.get("arguments") or {}, ensure_ascii=False)
            except (TypeError, ValueError):
                args = str(event.get("arguments"))
            print(c(f"\n  -> {event.get('name')}", "cyan", bold=True) + c(f" {args} ", "dim") + c(f"[{risk}]", badge))
        elif kind == "tool_end":
            record = event.get("record")
            if record is None:
                return
            preview = record.preview()
            if record.ok:
                print(c(f"  <- ok in {record.duration_ms}ms: ", "green") + preview)
            else:
                print(c(f"  <- FAILED ({record.error_type}): ", "red") + (record.error or preview))
        elif kind == "delta":
            content = event.get("content", "")
            if content:
                print(content, end="", flush=True)
                state["line_open"] = True
        elif kind == "final":
            if state["line_open"]:
                print()
                state["line_open"] = False

    return on_event


def run_request(app, text: str, printer) -> None:
    from jarvis.brain.llm import LLMError

    try:
        result = app.agent.handle(text, source="cli", on_event=printer)
    except LLMError as exc:
        print(c(f"\n  LLM error: {exc}", "red"))
        print(c("  Tip: start Ollama (ollama serve) and pull the model (ollama pull qwen3:4b),"
                " or run with --mock.", "dim"))
        return
    except Exception as exc:
        print(c(f"\n  Unexpected error: {exc}", "red"))
        return
    if not result.text.strip():
        print(c("  (no spoken reply - the request may have needed more steps)", "dim"))


class VoiceController:
    """Owns the VoiceSession, prints mic/speaker indicators, bridges voice to the agent."""

    INDICATORS = {
        "listening": ("🎙", "listening for 'hey jarvis'"),
        "awaiting_command": ("🎙", "listening for your command"),
        "transcribing": ("🎙", "transcribing speech"),
        "thinking": ("🧠", "thinking"),
        "speaking": ("🔊", "speaking - say 'hey jarvis' to interrupt"),
        "confirming": ("🎙", "waiting for your confirmation"),
        "idle": ("⏹", "voice off"),
    }

    def __init__(self, app, printer) -> None:
        self.app = app
        self.printer = printer
        self.session = None
        self.last_heard = ""

    def on_event(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "state":
            label = self.INDICATORS.get(event.get("state"), ("🎙", event.get("state", "")))
            print(c(f"\r  {label[0]} {label[1]}".ljust(78), "cyan"), end="", flush=True)
        elif kind == "error":
            print(c(f"\n  voice error: {event.get('message')}", "red"))
        elif kind == "wake":
            print(c(f"\n  [wake] -> '{event.get('reply')}'", "magenta"))
        elif kind == "heard":
            text = event.get("text", "")
            confidence = event.get("confidence", 0.0)
            self.last_heard = text
            if text:
                print(f"\r  you 🎙 : {c(text, 'bold')} " + c(f"(confidence {confidence:.2f})", "dim"))
            else:
                print(f"\r  you 🎙 : " + c("(nothing heard)", "red"))
        elif kind == "confirm":
            print(c(f"\n  {event.get('text')}", "yellow"))
        elif kind == "confirm_denied":
            print(c(f"\n  ok, cancelled: '{event.get('text')}'", "dim"))
        elif kind == "interrupted":
            print(c("\n  [interrupted by wake word]", "yellow"))
        elif kind == "handle":
            print()
        elif kind == "reply":
            pass

    def handle_voice_text(self, text: str) -> str:
        from jarvis.brain.llm import LLMError

        try:
            result = self.app.agent.handle(text, source="voice", on_event=self.printer)
        except LLMError as exc:
            message = f"LLM error: {exc}"
            print(c(f"\n  {message}", "red"))
            return message
        except Exception as exc:
            message = f"Error: {exc}"
            print(c(f"\n  {message}", "red"))
            return message
        if result.text.strip():
            print()
            print(c(f"  jarvis 🔊: {result.text}", "green"))
        return result.text

    def start(self, mode: str) -> None:
        if self.session and self.session.running:
            self.session.set_mode(mode)
            return
        from jarvis.audio.pipeline import VoiceSession

        self.session = VoiceSession(self.app, on_event=self.on_event)
        self.app.handle_voice_text = self.handle_voice_text
        self.session.start(mode=mode)
        print(c(f"  voice on (mode={mode}). Say 'hey jarvis' to wake.", "green"))

    def stop(self) -> None:
        if self.session:
            self.session.stop()
            print(c("\n  ⏹ voice off (microphone released)", "cyan"))

    def status(self) -> dict:
        if not self.session or not self.session.running:
            return {"running": False, "tts": "n/a", "mode": self.app.config.get("voice.mode", "wake")}
        return {
            "running": True,
            "mode": self.session.mode.value,
            "tts": self.session.tts.engine_name,
            "stt_ready": self.session.stt.ready,
            "wake_ready": self.session.wake_detector.ready,
            "last_heard": self.last_heard,
        }

    def test_mic(self) -> None:
        from jarvis.audio.devices import AudioDeviceError

        try:
            import numpy as np
            import sounddevice as sd

            seconds = 5
            rate = int(self.app.config.get("voice.sample_rate", 16000))
            print(c(f"  🎙 recording {seconds}s - speak now...", "cyan"))
            audio = sd.rec(int(seconds * rate), samplerate=rate, channels=1, dtype="int16")
            sd.wait()
            from jarvis.audio.pipeline import VoiceSession

            session = self.session or VoiceSession(self.app, on_event=self.on_event)
            session.stt.load()
            result = session.stt.transcribe(np.asarray(audio).reshape(-1))
            print(c(f"  heard : {result.text!r}", "green"))
            print(c(f"  conf  : {result.confidence:.2f} | lang: {result.language} | "
                    f"audio {result.duration_seconds:.1f}s -> STT {result.processing_seconds:.2f}s", "dim"))
            if not result.text.strip():
                print(c("  No speech detected. Check Windows input device + mic permissions.", "yellow"))
        except AudioDeviceError as exc:
            print(c(f"  {exc}", "red"))
        except Exception as exc:
            print(c(f"  mic test failed: {exc}", "red"))


def voice_command(app, controller: VoiceController, tail: str) -> None:
    parts = tail.split(maxsplit=1)
    sub = (parts[0] if parts else "on").lower()
    rest = parts[1] if len(parts) > 1 else ""
    if sub in ("on", "start"):
        mode = rest.strip().lower() or str(app.config.get("voice.mode", "wake"))
        if mode not in ("wake", "always", "ptt"):
            print(c(f"  unknown mode '{mode}' (wake | always | ptt)", "red"))
            return
        controller.start(mode)
    elif sub in ("off", "stop"):
        controller.stop()
    elif sub == "mode":
        if rest.strip().lower() in ("wake", "always", "ptt"):
            if controller.session:
                controller.session.set_mode(rest.strip().lower())
            app.config.set("voice.mode", rest.strip().lower())
            print(c(f"  voice mode: {rest.strip().lower()}", "green"))
        else:
            print(c("  usage: /voice mode wake|always|ptt", "yellow"))
    elif sub == "push":
        if controller.session and controller.session.running:
            controller.session.push_to_talk_start()
            print(c("  🎙 recording (push-to-talk) - /voice end when done", "cyan"))
        else:
            print(c("  start voice first: /voice on ptt", "yellow"))
    elif sub == "end":
        if controller.session and controller.session.running:
            controller.session.push_to_talk_stop()
        else:
            print(c("  voice is not running", "yellow"))
    elif sub == "test":
        controller.test_mic()
    elif sub == "status":
        for key, value in controller.status().items():
            print(f"  {c(key, 'bold')}: {value}")
    else:
        print(c("  usage: /voice on|off|mode|push|end|test|status", "yellow"))


def say_command(app, text: str) -> None:
    from jarvis.audio.tts import TTSRouter, TtsConfig

    tts_cfg = app.config.get("voice.tts") or {}
    router = TTSRouter(TtsConfig(
        engine=str(tts_cfg.get("engine", "auto")),
        voice=str(tts_cfg.get("voice", "en_US-lessac-medium")),
        model_dir=str(tts_cfg.get("model_dir", "%APPDATA%/Jarvis/voices")),
        speed=float(tts_cfg.get("speed", 1.0)),
        online_tamil=bool(tts_cfg.get("online_tamil", True)),
    ))
    router.speak(text)
    if not router.wait(timeout=60):
        print(c("  (still speaking)", "dim"))


def repl(app, voice_mode: str | None = None) -> int:
    print(c(BANNER, "cyan"))
    status = app.status()
    print(f"  data dir : {status['data_dir']}")
    print(f"  model    : {c(str(status['model']), 'bold')}" + (" (mock)" if status["mock_mode"] else ""))
    print(f"  tools    : {status['tools']}")
    print(c("  Type /help for commands, /voice on for the microphone, /exit to quit.\n", "dim"))
    printer = make_printer()
    voice = VoiceController(app, printer)
    if voice_mode:
        try:
            voice.start(voice_mode)
        except Exception as exc:
            print(c(f"  voice could not start: {exc}", "red"))
    try:
        while True:
            try:
                text = input(c("you > ", "magenta", bold=True)).strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            if not text:
                continue
            if text.startswith("/"):
                if not handle_slash_command(app, text, voice):
                    return 0
                continue
            run_request(app, text, printer)
    finally:
        voice.stop()
        app.close()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    app = make_app(args)
    if args.tools:
        try:
            show_tools(app)
            return 0
        finally:
            app.close()
    if args.once:
        try:
            run_request(app, args.once, make_printer())
            return 0
        finally:
            app.close()
    return repl(app, voice_mode=args.voice)


if __name__ == "__main__":
    sys.exit(main())

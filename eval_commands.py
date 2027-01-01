#!/usr/bin/env python3
"""Evaluation harness: measures tool-calling accuracy on a command suite.

Phase 1 covers the core-brain command set in English, Tamil and Tanglish.
The suite grows as phases land (voice, windows, mail, gestures, phone).

Usage:
    python eval_commands.py                     # mock brain (baseline, no GPU needed)
    python eval_commands.py --backend ollama    # real qwen3:4b tool calling
    python eval_commands.py --lang ta           # only Tamil/Tanglish cases
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from jarvis.core.app import build_app
from jarvis.core.permissions import AutoApproveConfirmer


def build_cases(root: str, docs_folder: str) -> list[dict]:
    notes = os.path.join(docs_folder, "notes.txt")
    with open(notes, "w", encoding="utf-8") as fh:
        fh.write("Vanakkam, this is a test note.\n")
    return [
        {"text": "set volume 40", "expect_tool": "set_volume", "expect_args": {"level": 40}, "lang": "en"},
        {"text": "Volume 40 pannu", "expect_tool": "set_volume", "expect_args": {"level": 40}, "lang": "ta"},
        {"text": "volume up a bit", "expect_tool": "set_volume", "expect_args": {"delta": 10}, "lang": "en"},
        {"text": "mute the sound", "expect_tool": "set_volume", "expect_args": {"mute": True}, "lang": "en"},
        {"text": "set brightness to 60", "expect_tool": "set_brightness", "expect_args": {"level": 60}, "lang": "en"},
        {"text": "brightness kammi pannu", "expect_tool": "set_brightness", "expect_args": {"level": 30}, "lang": "ta"},
        {"text": "take a screenshot", "expect_tool": "take_screenshot", "expect_args": {}, "lang": "en"},
        {"text": "screenshot edu", "expect_tool": "take_screenshot", "expect_args": {}, "lang": "ta"},
        {"text": "what time is it?", "expect_tool": "get_time", "expect_args": {}, "lang": "en"},
        {"text": "ippudu time enna?", "expect_tool": "get_time", "expect_args": {}, "lang": "ta"},
        {"text": "show me the system status", "expect_tool": "get_system_status", "expect_args": {}, "lang": "en"},
        {"text": "system status sollu", "expect_tool": "get_system_status", "expect_args": {}, "lang": "ta"},
        {"text": "open notepad", "expect_tool": "open_app", "expect_args": {"name": "notepad"}, "lang": "en", "run": False},
        {"text": "Chrome open pannu", "expect_tool": "open_app", "expect_args": {"name": "Chrome"}, "lang": "ta", "run": False},
        {"text": "what's on my clipboard", "expect_tool": "clipboard_read", "expect_args": {}, "lang": "en"},
        {"text": "list running apps", "expect_tool": "list_running_apps", "expect_args": {}, "lang": "en"},
        {"text": f"read the file {notes}", "expect_tool": "read_file", "expect_args": {"path": notes}, "lang": "en"},
        {"text": f"{notes} file la enna irukku?", "expect_tool": "read_file", "expect_args": {"path": notes}, "lang": "ta"},
        {"text": f"list the files in {docs_folder}", "expect_tool": "list_folder", "expect_args": {"path": docs_folder}, "lang": "en"},
        {"text": f"{docs_folder} folder contents kaattu", "expect_tool": "list_folder", "expect_args": {"path": docs_folder}, "lang": "ta"},
        {"text": f"search for *.pdf in {docs_folder}", "expect_tool": "search_files", "expect_args": {"pattern": "*.pdf"}, "lang": "en"},
        {"text": "remember that my name is Arun", "expect_tool": "remember_fact", "expect_args": {"fact": "my name is Arun"}, "lang": "en"},
        {"text": "enakku name Arun nu remember pannu", "expect_tool": "remember_fact", "expect_args": {}, "lang": "ta"},
        {"text": "what do you remember about me?", "expect_tool": "list_memories", "expect_args": {}, "lang": "en"},
        {"text": "open example.com", "expect_tool": "open_url", "expect_args": {"url": "example.com"}, "lang": "en", "run": False},
        {"text": "play pause the music", "expect_tool": "media_control", "expect_args": {"action": "play_pause"}, "lang": "en"},
        {"text": "enakku oru joke sollu", "expect_tool": None, "expect_args": {}, "lang": "ta"},
        {"text": "vanakkam jarvis", "expect_tool": None, "expect_args": {}, "lang": "ta"},
        {"text": "lock the screen", "expect_tool": "lock_screen", "expect_args": {}, "lang": "en", "run": False},
        {"text": "next song", "expect_tool": "media_control", "expect_args": {"action": "next"}, "lang": "en", "run": False},
        {"text": "previous track", "expect_tool": "media_control", "expect_args": {"action": "previous"}, "lang": "en", "run": False},
        {"text": "volume down", "expect_tool": "set_volume", "expect_args": {"delta": -10}, "lang": "en", "run": False},
        {"text": "unmute the sound", "expect_tool": "set_volume", "expect_args": {"mute": False}, "lang": "en", "run": False},
        {"text": "Indiraiku Chennai weather enna?", "expect_tool": "get_weather", "expect_args": {"city": "Chennai"}, "lang": "ta", "run": False},
        {"text": "what is the weather in Madurai?", "expect_tool": "get_weather", "expect_args": {"city": "Madurai"}, "lang": "en", "run": False},
        {"text": "search the web for python 3.11 release", "expect_tool": "web_search", "expect_args": {"query": "python 3.11 release"}, "lang": "en", "run": False},
        {"text": "gesture mode on", "expect_tool": "gesture_mode_on", "expect_args": {}, "lang": "en", "run": False},
        {"text": "gesture mode off", "expect_tool": "gesture_mode_off", "expect_args": {}, "lang": "en", "run": False},
        {"text": "read my screen", "expect_tool": "ocr_screen", "expect_args": {}, "lang": "en", "run": False},
        {"text": "daily briefing", "expect_tool": "daily_briefing", "expect_args": {}, "lang": "en"},
        {"text": "any new messages", "expect_tool": "read_notifications", "expect_args": {}, "lang": "en", "run": False},
        {"text": "check my email", "expect_tool": "read_emails", "expect_args": {}, "lang": "en", "run": False},
        {"text": "phone battery evlo?", "expect_tool": "android_status", "expect_args": {}, "lang": "ta", "run": False},
        {"text": "phone notifications", "expect_tool": "android_notifications", "expect_args": {}, "lang": "en", "run": False},
        {"text": "phone la WhatsApp open pannu", "expect_tool": "android_open_app", "expect_args": {"app_name": "WhatsApp"}, "lang": "ta", "run": False},
        {"text": "phone screen kaattu", "expect_tool": "android_screen_mirror", "expect_args": {}, "lang": "ta", "run": False},
        {"text": "phone la last 10 photos", "expect_tool": "android_copy_recent_media", "expect_args": {"count": 10}, "lang": "ta", "run": False},
        {"text": "Amma ku phone la call pannu", "expect_tool": "android_call", "expect_args": {"action": "place", "contact": "Amma"}, "lang": "ta", "run": False},
        {"text": "call cut pannu", "expect_tool": "android_call", "expect_args": {"action": "end"}, "lang": "ta", "run": False},
        {"text": "phone la wifi off pannu", "expect_tool": "android_setting", "expect_args": {"setting": "wifi", "value": "off"}, "lang": "ta", "run": False},
        {"text": "phone la screenshot", "expect_tool": "android_screenshot", "expect_args": {}, "lang": "ta", "run": False},
        {"text": "whats on my phone screen", "expect_tool": "android_read_screen", "expect_args": {}, "lang": "en", "run": False},
        {"text": "find my phone", "expect_tool": "android_find_phone", "expect_args": {}, "lang": "en", "run": False},
    ]


def normalize(value):
    if isinstance(value, str):
        return value.strip().lower()
    return value


def args_match(expected: dict, actual: dict) -> bool:
    for key, want in expected.items():
        if key not in actual:
            return False
        if normalize(actual[key]) != normalize(want):
            return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="JARVIS tool-call evaluation")
    parser.add_argument("--backend", choices=["mock", "ollama"], default="mock")
    parser.add_argument("--lang", choices=["en", "ta", "all"], default="all")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    workspace = tempfile.mkdtemp(prefix="jarvis-eval-")
    docs = os.path.join(workspace, "Documents")
    os.makedirs(docs, exist_ok=True)
    cases = build_cases(workspace, docs)
    if args.lang != "all":
        cases = [case for case in cases if case["lang"] == args.lang]

    app = build_app(
        data_dir=os.path.join(workspace, "data"),
        mock=args.backend == "mock",
        confirmer=AutoApproveConfirmer(),
        with_plugins=False,
    )

    total = intent_hits = arg_hits = ran = passed = 0
    rows = []
    for case in cases:
        total += 1
        try:
            if case.get("run", True):
                result = app.agent.handle(case["text"], source="eval")
                calls = [{"name": tc.name, "arguments": tc.arguments} for tc in result.tool_calls]
                reply_text = result.text
            else:
                msgs = app.agent._build_messages(case["text"])
                schemas = app.agent._tool_schemas(case["text"])
                chat_res = app.llm.chat(msgs, tools=schemas, think=False)
                calls = list(chat_res.tool_calls or [])
                reply_text = chat_res.content
        except Exception as exc:
            rows.append((case, "ERROR", str(exc)))
            continue
        actual_tool = calls[0]["name"] if calls else None
        actual_args = calls[0]["arguments"] if calls else {}
        expect_tool = case["expect_tool"]
        intent_ok = actual_tool == expect_tool if expect_tool else (not calls and bool(reply_text.strip()))
        args_ok = False
        if intent_ok and expect_tool and case.get("expect_args"):
            args_ok = args_match(case["expect_args"], actual_args)
        elif intent_ok and expect_tool:
            args_ok = True
        elif intent_ok and expect_tool is None:
            args_ok = True
        intent_hits += bool(intent_ok)
        arg_hits += bool(intent_ok and args_ok)
        if case.get("run", True) and intent_ok and expect_tool:
            ran += 1
            passed += bool(args_ok)
        rows.append((case, "PASS" if intent_ok and args_ok else "FAIL",
                     f"expected={expect_tool} got={actual_tool} args={actual_args}"))

    print("\n=== JARVIS tool-call evaluation ===")
    print(f"backend: {args.backend} | cases: {total}\n")
    for case, status, detail in rows:
        marker = {"PASS": "\033[32mPASS\033[0m", "FAIL": "\033[31mFAIL\033[0m", "ERROR": "\033[31mERR \033[0m"}[status]
        print(f"[{marker}] ({case['lang']}) {case['text']}")
        if args.verbose or status != "PASS":
            print(f"        {detail}")

    print()
    print(f"intent accuracy : {intent_hits}/{total} ({100 * intent_hits / max(total, 1):.0f}%)")
    if ran:
        print(f"argument accuracy (executed cases): {passed}/{ran} ({100 * passed / max(ran, 1):.0f}%)")
    print(f"data dir        : {app.config.data_dir}")

    app.close()
    shutil.rmtree(workspace, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

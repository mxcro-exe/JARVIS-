"""Configuration loading: built-in defaults, optional user YAML, env overrides."""
from __future__ import annotations

import copy
import os
from typing import Any

import yaml

DEFAULTS: dict[str, Any] = {
    "assistant": {
        "name": "JARVIS",
        "mode": "friend",
        "language": "en",
        "wake_word": "hey_jarvis",
        "wake_replies": ["Yes boss", "Sollunga boss", "At your service"],
        "persona_prompt": "",
    },
    "brain": {
        "provider": "hybrid",
        "model": "qwen2.5:1.5b",
        "model_complex": "qwen3:8b",
        "temperature": 0.2,
        "top_p": 0.9,
        "num_ctx": 2048,
        "max_output_tokens": 512,
        "think": False,
        "keep_alive": "2m",
        "request_timeout": 180,
        "fast_path": True,
        "dry_run": False,
        "max_tool_iterations": 8,
        "max_tools_per_request": 14,
        "tool_retrieval": True,
        "history_turns": 8,
        "cloud": {
            "provider": "gemini",
            "model": "gemini-2.5-flash",
            "base_url": "",
            "request_timeout": 45,
        },
    },
    "tools": {
        "confirmation_timeout_seconds": 60,
        "max_file_read_bytes": 131072,
        "max_search_results": 50,
        "max_list_entries": 200,
        "screenshot_dir": "~/Pictures/Jarvis",
        "allow_system_paths": False,
        "create_parent_dirs": True,
        "command_timeout_seconds": 60,
        "max_command_output_chars": 4000,
        "power_commands_enabled": True,
        "power_grace_seconds": 30,
    },
    "permissions": {
        "allow": [],
        "deny": [],
    },
    "apps": {
        "aliases": {},
    },
    "plugins": {
        "enabled": True,
        "dir": "plugins",
    },
    "storage": {
        "data_dir": "%APPDATA%/Jarvis",
    },
    "logging": {
        "level": "INFO",
        "console": True,
    },
    "voice": {
        "enabled": False,
        "mode": "wake",
        "sample_rate": 16000,
        "input_device": None,
        "barge_in_with_wake_word": True,
        "listen_timeout_seconds": 8,
        "no_wake_replies_seconds": 6,
        "wake": {
            "word": "hey_jarvis",
            "threshold": 0.5,
            "refractory_seconds": 2.0,
        },
        "wake_replies": [
            "Yes boss",
            "Sollunga boss",
            "At your service",
            "Eppadi help pannanum boss?",
        ],
        "stt": {
            "model": "small",
            "compute": "int8",
            "device": "cpu",
            "language": "",
            "beam_size": 1,
            "initial_prompt": "",
            "confidence_threshold": 0.55,
            "confirm_low_confidence": True,
        },
        "vad": {
            "engine": "auto",
            "silence_timeout_ms": 700,
            "min_speech_ms": 250,
            "max_utterance_seconds": 15,
            "energy_threshold": 300,
        },
        "tts": {
            "engine": "auto",
            "voice": "en_GB-alan-medium",
            "english_voice": "en-GB-RyanNeural",
            "tamil_voice": "ta-IN-ValluvarNeural",
            "pitch": "-3Hz",
            "natural_online": True,
            "model_dir": "%APPDATA%/Jarvis/voices",
            "speed": 1.0,
            "online_tamil": True,
        },
    },
    "ui": {
        "theme": "cyan",
        "glow_intensity": 0.85,
        "orb_size": 76,
        "hologram_effects": True,
        "performance_mode": False,
        "font_family": "Consolas",
        "animation_speed": 1.0,
        "dark_mode": True,
        "hud_sounds": True,
        "speak_chat_replies": True,
        "start_with_windows": False,
        "hotkey_toggle": "ctrl+alt+j",
        "hotkey_ptt": "ctrl+alt+space",
        "first_run_complete": False,
    },
    "alerts": {
        "spoken_enabled": True,
        "battery_enabled": True,
        "battery_thresholds": [20, 10, 5],
        "storage_enabled": True,
        "disk_low_gb": 10.0,
        "health_enabled": True,
        "cpu_threshold": 92,
        "ram_threshold": 90,
        "temp_threshold": 85.0,
        "clipboard_history_enabled": True,
        "quiet_hours_enabled": False,
        "quiet_start": "23:00",
        "quiet_end": "07:00",
    },
    "comms": {
        "email": {
            "address": "",
            "imap_host": "imap.gmail.com",
            "smtp_host": "smtp.gmail.com",
            "smtp_port": 465,
            "oauth_credentials_path": "",
            "auto_check": False,
            "poll_interval_minutes": 15,
            "trusted_auto_reply": [],
        },
        "telegram": {
            "enabled": False,
            "default_chat_id": "",
            "allowed_user_ids": [],
        },
    },
    "gestures": {
        "camera_index": 0,
        "target_fps": 30,
        "sensitivity": 1.4,
        "smoothing": 0.45,
        "pinch_threshold": 0.055,
        "active_region": [0.30, 0.42, 0.72, 0.76],
        "show_preview_window": False,
    },
    "android": {
        "enabled": True,
        "adb_path": "",
        "scrcpy_path": "",
        "vision_model": "qwen2.5vl",
        "allow_pin_unlock": False,
        "auto_reconnect": True,
    },
}


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


class Config:
    """Access to JARVIS settings.

    Resolution order for the user config file:
    explicit path -> JARVIS_CONFIG env var -> ./config.yaml -> built-in defaults only
    """

    def __init__(
        self,
        path: str | None = None,
        data_dir: str | None = None,
        overrides: dict[str, Any] | None = None,
    ) -> None:
        self.config_path = self._resolve_path(path)
        merged = copy.deepcopy(DEFAULTS)
        if self.config_path:
            with open(self.config_path, "r", encoding="utf-8") as fh:
                merged = deep_merge(merged, yaml.safe_load(fh) or {})
        if overrides:
            for dotted, value in overrides.items():
                self.set_in(merged, dotted, value)
        self._data: dict[str, Any] = merged
        env_dir = os.environ.get("JARVIS_DATA_DIR")
        self._explicit_data_dir = data_dir or env_dir

    @staticmethod
    def _resolve_path(path: str | None) -> str | None:
        import sys

        meipass = getattr(sys, "_MEIPASS", "")
        exe_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else ""
        user_data = os.path.expandvars(os.path.expanduser(os.environ.get("JARVIS_DATA_DIR") or "%APPDATA%/Jarvis"))
        candidates = [
            path,
            os.environ.get("JARVIS_CONFIG"),
            os.path.join(os.getcwd(), "config.yaml"),
            os.path.join(user_data, "config.yaml"),
            os.path.join(exe_dir, "config.yaml") if exe_dir else "",
            os.path.join(meipass, "config.yaml") if meipass else "",
        ]
        for cand in candidates:
            if cand and os.path.isfile(cand):
                return os.path.abspath(cand)
        return None

    @staticmethod
    def set_in(target: dict, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        node = target
        for part in parts[:-1]:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                raise KeyError(f"Cannot set '{dotted}': '{part}' is not a section")
        node[parts[-1]] = value

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self._data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value: Any) -> None:
        self.set_in(self._data, dotted, value)

    def as_dict(self) -> dict:
        return copy.deepcopy(self._data)

    def save(self, path: str | None = None) -> str:
        target = path or self.config_path or os.path.join(os.getcwd(), "config.yaml")
        try:
            with open(target, "w", encoding="utf-8") as fh:
                yaml.safe_dump(self._data, fh, sort_keys=False, allow_unicode=True)
        except OSError:
            os.makedirs(self.data_dir, exist_ok=True)
            target = self.path("config.yaml")
            with open(target, "w", encoding="utf-8") as fh:
                yaml.safe_dump(self._data, fh, sort_keys=False, allow_unicode=True)
        self.config_path = os.path.abspath(target)
        return target

    @property
    def data_dir(self) -> str:
        if self._explicit_data_dir:
            return self.expand(self._explicit_data_dir)
        return self.expand(self.get("storage.data_dir", "%APPDATA%/Jarvis"))

    @staticmethod
    def expand(value: Any) -> Any:
        if not isinstance(value, str):
            return value
        return os.path.abspath(os.path.expanduser(os.path.expandvars(value)))

    def path(self, *parts: str) -> str:
        return os.path.join(self.data_dir, *parts)

    @property
    def db_path(self) -> str:
        return self.path("jarvis.db")

    @property
    def log_dir(self) -> str:
        return self.path("logs")

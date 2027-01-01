<div align="center">

<img src="./assets/live-banner.svg" alt="JARVIS AI Arc Reactor Command Deck" width="100%"/>

<br/>

[![Release Zip](https://img.shields.io/badge/RELEASE_ZIP-1.35_GB-00E5FF?style=for-the-badge&logo=github)](https://github.com/mxcro-exe/JARVIS-/releases/tag/v1.0-release)
[![Python](https://img.shields.io/badge/Python-3.11-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![Ollama](https://img.shields.io/badge/Ollama-Qwen3_%2F_Hybrid_Cloud-0EA5E9?style=for-the-badge)](https://ollama.com)
![PySide6](https://img.shields.io/badge/HUD-PySide6_Hologram_Orb-818CF8?style=for-the-badge)
![ADB](https://img.shields.io/badge/Android-Wireless_ADB_%2B_scrcpy-10B981?style=for-the-badge&logo=android&logoColor=white)

[![Author](https://img.shields.io/badge/BUILT_BY-mxcro--exe-0F172A?style=for-the-badge&logo=github)](https://github.com/mxcro-exe)
[![License](https://img.shields.io/badge/LICENSE-PROPRIETARY_%C2%A9_mxcro-EF4444?style=for-the-badge)](./LICENSE)

</div>

> **Offline-first 10-phase Windows desktop & Android AI assistant** engineered for `16 GB RAM / 4 GB VRAM (RTX 3050)` laptops: **CPU runs voice (wake word, STT, TTS)** so GPU VRAM stays dedicated to local **Ollama (`qwen2.5:1.5b` / `qwen3:4b` / `qwen3:8b`)** — plus optional **Hybrid Cloud AI** (`Gemini 2.5 Flash`, `Groq`, `OpenRouter`, `OpenAI`) with automatic offline fallback.

<div align="center">
<img src="./assets/showcase.svg" alt="JARVIS Neural Voice-to-Action Pipeline" width="100%"/>
</div>

---

## Step-by-Step Setup & Launch

### 1. Install Python Packages & Models
```powershell
# Core, Voice (CPU), PySide6 HUD, Web, OCR, Gestures & Wireless ADB
pip install -r requirements.txt

# Install Ollama & pull default local model
powershell -ExecutionPolicy Bypass -File install_ollama.ps1

# Download CPU voice models (hey_jarvis wake word, Whisper small int8, Piper voice)
powershell -ExecutionPolicy Bypass -File setup_voice.ps1
```

### 2. Run JARVIS (GUI, CLI, or Instant Mock Mode)
```powershell
# Launch Hologram HUD + Floating Edge-Snapping Orb + System Tray + First-Run Wizard
python jarvis_app.py

# Test immediately WITHOUT Ollama using the built-in Mock Brain:
python jarvis_app.py --mock
python jarvis_cli.py --mock
python jarvis_cli.py --mock --voice wake
```

### CLI Flag Reference (`jarvis_cli.py`)
| Flag | Example | Description |
| :--- | :--- | :--- |
| `--once "cmd"` | `--once "volume 40"` | Execute a single instruction and exit |
| `--model` | `--model qwen3:8b` | Override Ollama model for complex reasoning |
| `--think` | `--think on` | Toggle Qwen3 thinking mode (`/no_think` is default for fast commands) |
| `--mock` | `--mock` | Run built-in offline `MockLLM` (zero API/GPU needed) |
| `--voice` | `--voice wake \| always \| ptt` | Choose Wake Word (`hey_jarvis`), Always-Listening, or Push-to-Talk |
| `--yes` | `--yes` | Auto-confirm eligible low-risk tool calls |
| `--tools` | `--tools` | Print all registered tools and permission tiers |
| `--data-dir` | `--data-dir PATH` | Override SQLite memory & logs directory (default `%APPDATA%/Jarvis`) |

---

## Voice Commands (English, Tamil & Tanglish)

- **System & Hardware:** `"Volume 40 pannu"` · `"brightness kammi pannu"` · `"screenshot edu"` · `"Chrome open pannu"` · `"read my screen"` (offline `rapidocr-onnxruntime`) · `"scan temp files"`
- **Multi-Step Planning & Files:** `"Downloads folder la irukka *.pdf search panni organize pannu"` · `/undo` rolls back file actions logged in SQLite `actionlog.py`
- **Web & Knowledge (when online):** DuckDuckGo search (`ddgs`) + page extraction (`trafilatura`) + weather, translate & math
- **Android Wireless Control:** Pair via `adb pair` / `adb connect`, mirror with `scrcpy`, type Tamil/Unicode with `ADBKeyBoard`, pull photos/files, confirm-before-send WhatsApp/SMS — with **`FLAG_SECURE` banking screen guard & kill switch**!
- **Webcam Hand Gestures:** `MediaPipe Hands + OpenCV` virtual mouse pointer control
- **Wake Replies (`config.yaml`):** `"Yes boss"`, `"Sollunga boss"`, `"At your service"`, `"Eppadi help pannanum boss?"`

---

## Subsystem Architecture (`jarvis/`)

| Layer | Key Files | Responsibility |
| :--- | :--- | :--- |
| **`jarvis/core/`** | `app.py`, `config.py`, `db.py`, `actionlog.py`, `permissions.py`, `os_permissions.py`, `secrets.py`, `scheduler.py`, `macros.py`, `events.py`, `process.py` | Runtime wiring, SQLite memory, 3-tier risk permissions, Windows Credential Manager (`keyring`), quiet hours, `/undo` & power kill-switch (`power_commands_enabled`) |
| **`jarvis/brain/`** | `llm.py`, `agent.py`, `router.py`, `planner.py`, `connectivity.py`, `memory.py`, `prompts.py` | Hybrid Cloud/Ollama provider, streaming tool loop (smart `tool_retrieval` caps tools per call), `4B`/`8B`/web router, multi-step planner & hybrid cosine+keyword memory |
| **`jarvis/audio/`** | `wake.py`, `vad.py`, `stt.py`, `tts.py`, `pipeline.py`, `devices.py` | `openWakeWord` (`hey_jarvis`), `webrtcvad` / energy VAD, `faster-whisper` (`small` int8 CPU + Tanglish normalizer), `Piper` → `SAPI` offline + `edge-tts` online Tamil, **barge-in interrupt** |
| **`jarvis/tools/`** | `app_tools.py`, `file_tools.py`, `desktop_tools.py`, `comms_tools.py`, `daily_tools.py`, `info_tools.py`, `macro_tools.py`, `media_tools.py`, `memory_tools.py`, `monitor_tools.py`, `planner_tools.py`, `gesture_controller.py`, `system_tools.py`, `web_tools.py`, `registry.py` | Typed tool ecosystem (`pywinauto`, `pycaw`, `pyautogui`, OCR, IMAP/SMTP email, Telegram Bot, MediaPipe gestures, reminders/briefing) |
| **`jarvis/tools/android/`** | `adb_client.py`, `android_tools.py` | Wireless ADB client, `uiautomator` XML parser, notification reader, `FLAG_SECURE` banking guard & kill switch |
| **`jarvis/ui/`** | `orb.py`, `hologram.py`, `wizard.py`, `tray.py`, `theme.py` | Draggable edge-snapping Floating Orb, 8-tab translucent Hologram HUD with telemetry & `GuiConfirmer`, Setup Wizard, tray hotkeys, 4 themes + Performance Mode |
| **`plugins/`** | `example_plugin.py` | Drop-in `.py` plugin auto-loader using `@tool` decorators |
| **`packaging/`** | `build.ps1`, `jarvis.spec`, `jarvis_setup.iss`, `hooks/hook-webrtcvad.py` | PyInstaller one-folder `.exe` build + Inno Setup Windows installer |

---

## Configuration Highlights (`config.yaml`)

- **Persona Modes:** `friend` | `professional` | `silent` · Languages: `en` | `ta` | `mixed`
- **Hybrid Brain:** Set `brain.provider: hybrid` with `gemini-2.5-flash` (or `groq`/`openrouter`/`openai`) and local Ollama fallback (`qwen2.5:1.5b` / `qwen3:8b`).
- **Safety Kill Switch:** `tools.power_commands_enabled: false` blocks all shutdown/restart/sleep calls globally, with a `30s` abort window (`power_grace_seconds`).
- **Low-Confidence STT Guard:** `voice.stt.confidence_threshold: 0.55` prompts `"did you mean ...?"` before acting on ambiguous speech.

---

## Verification & Package Download

```powershell
# Run the full 15-file pytest suite (UI smoke, permissions, voice, Android, planner)
pytest
```

> **Where is `main.jarvis.zip`?** GitHub restricts files inside Git branches to **≤100 MB**. The full **`main.jarvis.zip` (`1,350.95 MB` / `1.35 GB`)** package is published under **Releases (`v1.0-release`)** of this repository, right alongside the **87 clean runnable source files** above (heavy `build/`, `dist/`, `.pytest_cache/`, `__pycache__/` stay excluded from Git).

- **Download:** [JARVIS- `v1.0-release` (`main.jarvis.zip` · 1.35 GB)](https://github.com/mxcro-exe/JARVIS-/releases/tag/v1.0-release)
- **Secrets Hygiene:** Store personal API tokens inside Windows Credential Manager (`keyring`) or local environment variables — never commit keys.

---

## License & Author

**Built & Maintained by [mxcro (`mxcro-exe`)](https://github.com/mxcro-exe)**  
**Copyright © 2026–2027 mxcro (mxcro-exe). All Rights Reserved.**

This project (*JARVIS — Offline-First Desktop & Android AI Assistant*) is distributed under a **Proprietary Software License — All Rights Reserved**. See [`LICENSE`](./LICENSE) for full terms, third-party exclusions, and authorization contact details.

<div align="center">
<br/>
<img src="./assets/footer-wave.svg" alt="JARVIS Equalizer Footer" width="100%"/>
</div>

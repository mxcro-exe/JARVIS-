<div align="center">

<img src="assets/banner.svg" alt="J.A.R.V.I.S. — Offline-First Desktop & Android AI Assistant HUD" width="100%">

<br>

**10-Phase Offline-First Windows Desktop & Wireless ADB Android Command Core**  
`Ollama + Qwen3` · `openWakeWord + faster-whisper + Piper` · `PySide6 Orb & 8-Tab Hologram` · `MediaPipe Hand Gestures` · `FLAG_SECURE Guard`

[![Local LLM](https://img.shields.io/badge/Brain-Ollama_Qwen3_4B_%2F_8B-050814?style=for-the-badge&logo=ollama&logoColor=22D3EE)](#-command--tool-architecture)
[![Voice](https://img.shields.io/badge/Voice-openWakeWord_%2B_Whisper_%2B_Piper-050814?style=for-the-badge&logoColor=A78BFA)](#-command--tool-architecture)
[![GUI](https://img.shields.io/badge/HUD-PySide6_Orb_%2B_8_Tabs-050814?style=for-the-badge&logo=qt&logoColor=41CD52)](#-10-phase-engineering-blueprint)
[![Android](https://img.shields.io/badge/Android-Wireless_ADB_%2B_scrcpy-050814?style=for-the-badge&logo=android&logoColor=3DDC84)](#-3-tier-safety--permission-matrix)

</div>

> [!NOTE]
> **Blueprint Repository:** This repository holds the 10-phase architecture specification and command reference (`README.md` and `assets/banner.svg`). The target Python runtime modules (`jarvis/`, `plugins/`, `packaging/`, `jarvis_app.py`, `jarvis_cli.py`) are documented below and pending commit.

---

## Command & Tool Architecture

```mermaid
flowchart TD
    IN_V["Voice Pipeline<br/>openWakeWord -> webrtcvad -> faster-whisper"] --> NORM["Tanglish & Tamil Normalizer"]
    IN_G["Vision Pipeline<br/>MediaPipe + OpenCV Hand Gestures"] --> CORE["Core App & Router<br/>Ollama Qwen3 4B / 8B / Web"]
    IN_T["PySide6 Floating Orb<br/>8-Tab Hologram HUD & CLI"] --> CORE
    NORM --> CORE

    CORE --> MEM["Hybrid SQLite Memory<br/>Cosine + Keyword Recall"]
    CORE --> GATE{"3-Tier Risk Gate"}

    GATE -->|"Read-Only"| SAFE["Instant Execution<br/>System, OCR, Weather, Info"]
    GATE -->|"Write / System"| CONF["HUD / Voice Confirmation<br/>Files + Undo, Macros, pywinauto"]
    GATE -->|"Android Sensitive"| ADB["Wireless ADB + scrcpy<br/>FLAG_SECURE & UPI Blocker"]

    SAFE --> OUT["Piper / SAPI / edge-tts + ActionLog"]
    CONF --> OUT
    ADB --> OUT

    style IN_V fill:#0f172a,stroke:#38bdf8,color:#e0f2fe
    style IN_G fill:#0f172a,stroke:#2dd4bf,color:#ccfbf1
    style IN_T fill:#0f172a,stroke:#818cf8,color:#e0e7ff
    style CORE fill:#312e81,stroke:#a78bfa,color:#f5f3ff
    style GATE fill:#78350f,stroke:#fbbf24,color:#fef3c7
    style SAFE fill:#064e3b,stroke:#34d399,color:#ecfdf5
    style CONF fill:#1e3a8a,stroke:#60a5fa,color:#eff6ff
    style ADB fill:#7f1d1d,stroke:#f87171,color:#fef2f2
    style OUT fill:#1e293b,stroke:#94a3b8,color:#f8fafc
```

---

## 3-Tier Safety & Permission Matrix

| Tier | Policy Behavior | Protected Scope |
| --- | --- | --- |
| **Tier 1 — Read-Only** | Executes immediately without prompts | System telemetry, OCR read, weather, web search, memory recall |
| **Tier 2 — Guarded Actions** | Requires explicit **HUD / Voice Confirmation** + reversible **ActionLog** | File edits/deletes (with Undo), app automation (`pywinauto`), macros, shell tools |
| **Tier 3 — Mobile & Kill Switch** | Enforces **`FLAG_SECURE`** & UPI/banking block; never reads private WhatsApp DB | Wireless ADB / `scrcpy`; instant **`android_kill_switch`** cuts mic, camera & ADB |

*Credentials (`keyring`):** Passwords, Telegram tokens, and optional Android PINs stay in Windows Credential Manager rather than plaintext config files.

---

## 10-Phase Engineering Blueprint

<details open>
<summary><b>Target Module Map (`jarvis/`, `plugins/`, `packaging/`)</b></summary>

| Layer | Target Modules | Capabilities |
| --- | --- | --- |
| **Core & Security** | `jarvis/core/` (`app.py`, `permissions.py`, `secrets.py`, `actionlog.py`, `scheduler.py`, `macros.py`) | 3-tier risk gating, Windows `keyring` vault, SQLite action logs, scheduled triggers |
| **Brain & Memory** | `jarvis/brain/` (`llm.py`, `agent.py`, `router.py`, `planner.py`, `memory.py`) | `OllamaLLM` + `MockLLM`, `4B`/`8B` routing, multi-step planner, cosine + keyword recall |
| **CPU Voice Stack** | `jarvis/audio/` (`wake.py`, `vad.py`, `stt.py`, `tts.py`, `pipeline.py`) | `openWakeWord` (`hey_jarvis`), `webrtcvad`, `faster-whisper`, `Piper` / `SAPI` / `edge-tts` |
| **Tools & Gestures** | `jarvis/tools/` & `plugins/` (`example_plugin.py`) | Desktop control, Files + Undo, OCR, Comms, MediaPipe webcam mouse, `@tool` plugins |
| **Wireless Android** | `jarvis/tools/android/` (`adb_client.py`, `android_tools.py`) | Wireless ADB control, `scrcpy` mirroring, `FLAG_SECURE` & UPI/banking protection |
| **Hologram HUD & Packaging** | `jarvis/ui/` (`orb.py`, `hologram.py`, `wizard.py`, `tray.py`) & `packaging/build.ps1` | PySide6 Floating Orb + 8-tab HUD, Setup Wizard, PyInstaller `.exe` & Inno installer |

</details>

<details>
<summary><b>Target Launch Commands (Once Source Tree Is Committed)</b></summary>

```powershell
# 1. Install dependencies, Ollama (qwen3:4b) & CPU voice models
pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File install_ollama.ps1
powershell -ExecutionPolicy Bypass -File setup_voice.ps1

# 2. Launch GUI, Mock mode, or Voice CLI
python jarvis_app.py                  # Hologram GUI + Floating Orb + Setup Wizard
python jarvis_app.py --mock           # Full GUI without Ollama
python jarvis_cli.py --mock --voice wake

# 3. Package & Evaluate
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
python -m pytest tests -v
python eval_commands.py --backend ollama --lang ta
```

</details>
